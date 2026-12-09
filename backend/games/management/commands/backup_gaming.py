import json
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from games.demo_archive import export_directory, verify_export
from games.media_storage import MediaError, asset_path, digest_file
from games.models import GameCover, GameDemo, GameVersion


def private_directory(path):
    if os.name == "nt":
        import csv

        identity = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], text=True)
        sid = next(csv.reader([identity.strip()]))[1]
        path.mkdir()
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
            check=True, capture_output=True,
        )
    else:
        path.mkdir(mode=0o700)


def backup_files(backup):
    root = Path(settings.GAMING_STORAGE_ROOT).resolve()
    files = []

    def copy(source, size=None, sha256=None):
        if not source.is_file() or (size is not None and source.stat().st_size != size):
            raise MediaError(f"Archivo privado ausente o tamaño incorrecto: {source.name}")
        checksum = digest_file(source)
        if sha256 is not None and checksum != sha256:
            raise MediaError(f"SHA-256 incorrecto: {source.name}")
        relative = source.relative_to(root)
        target = backup / "storage" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if digest_file(target) != checksum:
            raise MediaError(f"La copia no coincide: {source.name}")
        files.append({"path": target.relative_to(backup).as_posix(), "bytes": target.stat().st_size, "sha256": checksum})

    for cover in GameCover.objects.iterator():
        copy(asset_path(cover.pk, cover.suffix), cover.file_size)
    for version in GameVersion.objects.filter(installer_key__isnull=False).iterator():
        copy(asset_path(version.installer_key, "exe"), version.file_size, version.sha256)
    for demo in GameDemo.objects.filter(package_key__isnull=False).iterator():
        copy(asset_path(demo.package_key, "zip"), demo.package_size, demo.package_sha256)
        if demo.validated_at:
            manifest = verify_export(
                demo.package_key, demo.package_sha256, demo.entrypoint, demo.file_count, demo.expanded_size,
            )
            directory = export_directory(demo.package_key)
            copy(directory / "manifest.json")
            for name, metadata in manifest["files"].items():
                copy(directory / "files" / PurePosixPath(name), metadata["size"], metadata["sha256"])
    return files


def pg_dump(backup, pg_bin, database, snapshot):
    archive = backup / "gaming_dev.dump"
    executable = ".exe" if os.name == "nt" else ""
    environment = os.environ.copy()
    for key in ("PGPASSWORD", "PGSERVICE", "PGOPTIONS"):
        environment.pop(key, None)

    def escape(value):
        return str(value).replace("\\", "\\\\").replace(":", "\\:")

    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=backup, delete=False) as password_file:
        pgpass = Path(password_file.name)
        values = (database["HOST"], database["PORT"], database["NAME"], database["USER"], database["PASSWORD"])
        password_file.write(":".join(map(escape, values)) + "\n")
    try:
        environment["PGPASSFILE"] = str(pgpass)
        subprocess.run(
            [
                str(pg_bin / f"pg_dump{executable}"), "--no-password", "--format=custom",
                "--no-owner", "--no-privileges", "--host", database["HOST"], "--port", str(database["PORT"]),
                "--username", database["USER"], "--snapshot", snapshot, "--file", str(archive), database["NAME"],
            ],
            env=environment, check=True, capture_output=True,
        )
    finally:
        pgpass.unlink(missing_ok=True)
    if not archive.is_file() or not archive.stat().st_size:
        raise CommandError("pg_dump no generó un archivo válido.")
    subprocess.run(
        [str(pg_bin / f"pg_restore{executable}"), "--list", str(archive)], check=True, capture_output=True,
    )
    return {"path": archive.name, "bytes": archive.stat().st_size, "sha256": digest_file(archive)}


class Command(BaseCommand):
    help = "Respalda gaming_dev y los archivos privados referenciados. Pausa antes las escrituras de Gaming."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--pg-bin", type=Path, required=True)
        parser.add_argument("--output-root", type=Path, required=True)

    def handle(self, *args, **options):
        root = options["output_root"].resolve()
        storage = Path(settings.GAMING_STORAGE_ROOT).resolve()
        if root.is_relative_to(settings.BASE_DIR.parent.resolve()) or (
            root.is_relative_to(storage) or storage.is_relative_to(root)
        ):
            raise CommandError("Usa una carpeta separada del código y del almacenamiento activo.")
        database = connection.settings_dict
        if (database["NAME"], database["HOST"], str(database["PORT"])) != ("gaming_dev", "127.0.0.1", "55432"):
            raise CommandError("El comando solo admite gaming_dev en 127.0.0.1:55432.")
        stamp = datetime.now(UTC)
        backup = root / f"{stamp.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
        root.mkdir(parents=True, exist_ok=True)
        try:
            private_directory(backup)
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    cursor.execute("SELECT pg_export_snapshot(), current_database(), inet_server_port()")
                    snapshot, name, port = cursor.fetchone()
                    if (name, port) != ("gaming_dev", 55432):
                        raise CommandError("La instancia conectada no corresponde al entorno de Gaming.")
                archive = pg_dump(backup, options["pg_bin"].resolve(), database, snapshot)
                files = backup_files(backup)
            manifest = {"started_utc": stamp.isoformat(), "database": name, "port": port, "archive": archive, "files": files}
            (backup / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        except subprocess.CalledProcessError as error:
            raise CommandError(f"Falló una herramienta de respaldo ({error.returncode}). Revisa la copia incompleta.") from None
        except (MediaError, OSError) as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"{backup}\n{json.dumps(manifest)}")
