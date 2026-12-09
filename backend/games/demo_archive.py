"""Inspect and materialize ZIP exports without interpreting their executable contents."""

import hashlib
import json
import ntpath
import stat
import struct
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import UUID

from django.conf import settings

from .media_storage import BLOCK_SIZE, MediaError, digest_file, media_directory, readable_asset


MAX_DIRECTORY_BYTES = 4 * 1024 * 1024
WASM_HEADER = b"\0asm\x01\0\0\0"
ZIP_ERRORS = (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error)


def member_name(name):
    parts = name.split("/")
    if (
        not name or len(name) > 220 or len(parts) > settings.GAMING_DEMO_MAX_DEPTH
        or any(not part or part.endswith((" ", ".")) or ntpath.isreserved(part) for part in parts)
        or any(ord(char) < 32 or ord(char) == 127 or char in '\\:*?"<>|' for char in name)
    ):
        raise MediaError("El ZIP contiene una ruta absoluta, reservada o inválida.")
    return PurePosixPath(*parts)


def directory_count(stream, size):
    # Bound central-directory metadata before Python parses it. The supported format is ZIP32.
    tail_size = min(size, 65535 + 22)
    stream.seek(size - tail_size)
    tail = stream.read(tail_size)
    offset = tail.rfind(b"PK\x05\x06")
    if offset < 0 or len(tail) - offset < 22:
        raise MediaError("El archivo no contiene un directorio ZIP válido.")
    _, disk, first_disk, local_count, count, length, start, comment = struct.unpack_from("<4s4H2IH", tail, offset)
    if (
        disk or first_disk or local_count != count or count in (0, 65535)
        or length > MAX_DIRECTORY_BYTES or start + length != size - tail_size + offset
        or offset + 22 + comment != len(tail)
    ):
        raise MediaError("El ZIP es incompleto, multiparte, ZIP64 o usa metadatos no admitidos.")
    if count > settings.GAMING_DEMO_MAX_FILES:
        raise MediaError("El ZIP supera el límite de entradas.")
    stream.seek(start)
    for _ in range(count):
        header = stream.read(46)
        if len(header) != 46 or header[:4] != b"PK\x01\x02":
            raise MediaError("El directorio del ZIP contiene entradas incompletas.")
        name_len, extra_len, comment_len = struct.unpack_from("<3H", header, 28)
        next_entry = stream.tell() + name_len + extra_len + comment_len
        if next_entry > start + length:
            raise MediaError("Los metadatos de una entrada exceden el directorio ZIP.")
        raw_name = stream.read(name_len)
        if not raw_name or b"\\" in raw_name or b"\0" in raw_name:
            raise MediaError("El ZIP contiene un separador o carácter no permitido en un nombre.")
        stream.seek(next_entry)
    if stream.tell() != start + length:
        raise MediaError("El directorio ZIP no coincide con su número de entradas.")
    return count


def inspect_members(archive, expected_count):
    registered_paths = {}
    files = []
    total = 0
    members = archive.infolist()
    if len(members) != expected_count:
        raise MediaError("El directorio del ZIP no coincide con su número de entradas.")
    for info in members:
        if info.orig_filename != info.filename:
            raise MediaError("El ZIP contiene un nombre de archivo inválido.")
        raw = info.filename.removesuffix("/") if info.is_dir() else info.filename
        path = member_name(raw)
        mode = stat.S_IFMT(info.external_attr >> 16)
        expected_mode = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
        if mode not in (0, expected_mode) or info.flag_bits & 1:
            raise MediaError("El ZIP contiene enlaces, archivos especiales o entradas cifradas.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise MediaError("Usa compresión ZIP estándar: almacén o Deflate.")
        for index in range(1, len(path.parts) + 1):
            actual = path.parts[:index]
            key = tuple(unicodedata.normalize("NFC", part).casefold() for part in actual)
            leaf = index == len(path.parts)
            is_directory = not leaf or info.is_dir()
            known = registered_paths.get(key)
            if known and (known[0] != actual or known[1] != is_directory or (leaf and known[2])):
                raise MediaError("El ZIP contiene entradas duplicadas o rutas en conflicto.")
            registered_paths[key] = (actual, is_directory, leaf or bool(known and known[2]))
        if info.is_dir():
            if info.file_size:
                raise MediaError("El ZIP contiene una entrada de directorio no válida.")
            continue
        if (
            info.file_size > settings.GAMING_DEMO_MAX_ENTRY_BYTES
            or info.file_size > max(1, info.compress_size) * settings.GAMING_DEMO_MAX_RATIO
        ):
            raise MediaError("Un archivo supera el límite de tamaño o de compresión.")
        total += info.file_size
        if total > settings.GAMING_DEMO_MAX_EXPANDED_BYTES:
            raise MediaError("El ZIP supera el límite descomprimido.")
        files.append((path, info))

    html = [path for path, info in files if info.file_size and path.suffix.lower() == ".html"]
    preferred = [path for path in html if path.name.lower() == "index.html"]
    roots = [path for path in preferred if len(path.parts) == 1]
    candidates = roots or preferred or html
    suffixes = {path.suffix.lower() for path, info in files if info.file_size}
    if len(candidates) != 1 or not suffixes.intersection({".js", ".mjs"}) or ".wasm" not in suffixes:
        raise MediaError("Incluye un HTML de entrada inequívoco, JavaScript y WebAssembly en la exportación.")
    return candidates[0].as_posix(), files


def inspect_upload(upload):
    if Path(upload.name).suffix.lower() != ".zip" or not 0 < upload.size <= settings.GAMING_DEMO_MAX_ZIP_BYTES:
        raise MediaError("Selecciona un ZIP no vacío dentro del límite de subida.")
    try:
        count = directory_count(upload, upload.size)
        with zipfile.ZipFile(upload) as archive:
            inspect_members(archive, count)
    except ZIP_ERRORS as error:
        raise MediaError("No se pudo leer el directorio del ZIP.") from error
    upload.seek(0)


def export_directory(key):
    if not isinstance(key, UUID):
        raise MediaError("Identificador de exportación inválido.")
    path = media_directory("demo-validated") / key.hex
    if path.resolve() != path:
        raise MediaError("La ruta de exportación no es válida.")
    return path


def load_manifest(key):
    try:
        path = export_directory(key) / "manifest.json"
        if path.resolve() != path or not path.is_file() or path.stat().st_size > MAX_DIRECTORY_BYTES:
            return None
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(manifest, dict) and isinstance(manifest.get("files"), dict):
            return manifest
    except (MediaError, OSError, ValueError, RuntimeError):
        pass
    return None


def export_file(key, filename, manifest):
    try:
        path = export_directory(key) / "files" / member_name(filename)
        entry = manifest["files"].get(filename)
        if (
            isinstance(entry, dict) and path.resolve() == path and path.is_file()
            and path.stat().st_size == entry.get("size")
        ):
            return path
    except (MediaError, OSError, RuntimeError):
        pass
    return None


def extract_file(archive, info, path, total):
    digest = hashlib.sha256()
    length = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(info) as source, path.open("xb") as destination:
        for block in iter(lambda: source.read(BLOCK_SIZE), b""):
            if not length and path.suffix.lower() == ".wasm" and not block.startswith(WASM_HEADER):
                raise MediaError("La exportación contiene un WebAssembly inválido.")
            length += len(block)
            if length > info.file_size or total + length > settings.GAMING_DEMO_MAX_EXPANDED_BYTES:
                raise MediaError("El contenido descomprimido excede los límites declarados.")
            digest.update(block)
            destination.write(block)
    if length != info.file_size or (path.suffix.lower() == ".wasm" and length < len(WASM_HEADER)):
        raise MediaError("Falta contenido dentro de la exportación.")
    return {"size": length, "sha256": digest.hexdigest()}


def verify_export(key, archive_hash, entrypoint=None, expected_files=None, expected_size=None):
    manifest = load_manifest(key)
    if (
        not manifest or manifest.get("archive_sha256") != archive_hash or not manifest.get("entrypoint")
        or (entrypoint is not None and manifest["entrypoint"] != entrypoint)
        or (expected_files is not None and len(manifest["files"]) != expected_files)
        or (expected_size is not None and manifest.get("expanded_size") != expected_size)
        or manifest["entrypoint"] not in manifest["files"]
    ):
        raise MediaError("No se pudo comprobar el manifiesto de la revisión.")
    total = 0
    try:
        for filename, metadata in manifest["files"].items():
            path = export_file(key, filename, manifest)
            if path is None or digest_file(path) != metadata.get("sha256"):
                raise MediaError("Faltan recursos de la revisión o cambió su SHA-256.")
            total += metadata["size"]
    except OSError as error:
        raise MediaError("No se pudieron leer los recursos validados.") from error
    if total != manifest.get("expanded_size"):
        raise MediaError("El tamaño real no coincide con el manifiesto de la revisión.")
    return manifest


def validate_package(demo):
    path = readable_asset(demo.package_key, "zip", demo.package_size)
    if not path:
        raise MediaError("Sube un paquete ZIP completo antes de validar.")
    try:
        if digest_file(path) != demo.package_sha256:
            raise MediaError("El SHA-256 del ZIP ya no coincide.")
        target = export_directory(demo.package_key)
        if target.exists():
            return verify_export(demo.package_key, demo.package_sha256)
        parent = media_directory("demo-validated", create=True)
        with TemporaryDirectory(prefix=".validating-", dir=parent) as staging:
            root = Path(staging)
            files = root / "files"
            files.mkdir()
            with path.open("rb") as stream:
                count = directory_count(stream, demo.package_size)
                with zipfile.ZipFile(stream) as archive:
                    entrypoint, members = inspect_members(archive, count)
                    manifest = {"archive_sha256": demo.package_sha256, "entrypoint": entrypoint, "files": {}}
                    total = 0
                    for filename, info in members:
                        metadata = extract_file(archive, info, files / filename, total)
                        manifest["files"][filename.as_posix()] = metadata
                        total += metadata["size"]
            manifest["expanded_size"] = total
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            if settings.GAMING_ACCEL_MEDIA:
                manifest_path.chmod(0o600)
                for item in files.rglob("*"):
                    item.chmod(0o750 if item.is_dir() else 0o640)
                files.chmod(0o750)
                root.chmod(0o750)
            # Validation holds the database row lock. Only complete, immutable trees are renamed.
            if target.exists():
                raise MediaError("La revisión ya tiene un directorio validado.")
            root.rename(target)
            return manifest
    except ZIP_ERRORS as error:
        raise MediaError("Falló la validación del ZIP. Revisa el formato, la integridad y el espacio disponible.") from error
