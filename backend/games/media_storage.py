import hashlib
import logging
import ntpath
import os
import stat
import struct
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.text import get_valid_filename
from PIL import Image, ImageOps


BLOCK_SIZE = 128 * 1024
COVER_FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}
COVER_CONTENT_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
COVER_EXTENSIONS = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".webp": "webp"}
ASSET_DIRECTORIES = {**dict.fromkeys(COVER_FORMATS, "covers"), "exe": "installers", "zip": "demo-archives"}
DELEGATED_DIRECTORIES = {"covers", "installers", "demo-validated"}
logger = logging.getLogger(__name__)


class MediaError(Exception):
    """An operation on managed files failed."""


def media_directory(name, *, create=False):
    root = Path(settings.GAMING_STORAGE_ROOT)
    project = settings.BASE_DIR.parent.resolve()
    if not root.is_absolute():
        raise MediaError("Configura una raíz absoluta de almacenamiento fuera de la carpeta del proyecto.")
    root = root.resolve()
    if root.is_relative_to(project):
        raise MediaError("Configura una raíz absoluta de almacenamiento fuera de la carpeta del proyecto.")
    directory = root / "private" / name
    if directory.resolve() != directory:
        raise MediaError("El almacenamiento privado no admite rutas redirigidas.")
    if create:
        mode = 0o750 if settings.GAMING_ACCEL_MEDIA and name in DELEGATED_DIRECTORIES else 0o700
        directory.mkdir(mode=mode, parents=True, exist_ok=True)
    return directory


def asset_path(key, suffix):
    if not isinstance(key, UUID) or suffix not in ASSET_DIRECTORIES:
        raise MediaError("Identificador de archivo no válido.")
    directory = media_directory(ASSET_DIRECTORIES[suffix])
    path = directory / f"{key.hex}.{suffix}"
    if path.resolve() != path:
        raise MediaError("La ruta del archivo no es válida.")
    return path


def readable_asset(key, suffix, size):
    try:
        path = asset_path(key, suffix)
        if path.is_file() and path.stat().st_size == size:
            return path
    except (MediaError, OSError, RuntimeError):
        pass
    return None


def validate_installer(upload):
    invalid = ValidationError("Selecciona un EXE de Windows con cabecera PE válida.")
    if Path(upload.name).suffix.lower() != ".exe":
        raise invalid
    if not 0 < upload.size <= settings.GAMING_INSTALLER_MAX_BYTES:
        raise ValidationError("El instalador está vacío o supera el límite de subida.")
    try:
        upload.seek(0)
        stub = upload.read(64)
        if len(stub) != 64 or stub[:2] != b"MZ":
            raise invalid
        offset = struct.unpack_from("<I", stub, 60)[0]
        if not 64 <= offset <= upload.size - 24:
            raise invalid
        upload.seek(offset)
        header = upload.read(24)
        if len(header) != 24 or header[:4] != b"PE\0\0":
            raise invalid
        machine, sections = struct.unpack_from("<HH", header, 4)
        optional_size, flags = struct.unpack_from("<HH", header, 20)
        magic = {0x014C: 0x10B, 0x8664: 0x20B, 0xAA64: 0x20B}.get(machine)
        minimum_optional_size = 96 if magic == 0x10B else 112
        if (
            magic is None or not 1 <= sections <= 96 or not flags & 0x0002 or flags & 0x2000
            or optional_size < minimum_optional_size
            or offset + 24 + optional_size + 40 * sections > upload.size
            or upload.read(2) != struct.pack("<H", magic)
        ):
            raise invalid
        upload.seek(offset + 24 + optional_size)
        for _ in range(sections):
            section = upload.read(40)
            if len(section) != 40:
                raise invalid
            raw_size, raw_offset = struct.unpack_from("<II", section, 16)
            if raw_size and (not raw_offset or raw_offset + raw_size > upload.size):
                raise invalid
        upload.seek(0)
    except OSError as error:
        raise ValidationError("No se pudo leer la transferencia del instalador.") from error


def cover_format(upload):
    suffix = COVER_EXTENSIONS.get(Path(upload.name).suffix.lower())
    if suffix is None:
        raise ValidationError("Selecciona una portada PNG, JPG o WebP.")
    if not 0 < upload.size <= settings.GAMING_COVER_MAX_BYTES:
        raise ValidationError("La portada está vacía o supera el límite de subida.")
    return suffix


def original_installer_name(name):
    stem = PureWindowsPath(name).stem.strip(" .")
    cleaned = get_valid_filename(stem or "instalador").strip(".") or "instalador"
    filename = f"{cleaned[:110]}.exe"
    return "instalador.exe" if ntpath.isreserved(filename) else filename


def digest_file(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _installer_fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=128)
def _cached_installer_digest(path, fingerprint):
    # Installers have immutable UUID names. Changing the file invalidates its cached digest.
    return digest_file(path)


def verified_installer(key, size, sha256, *, fresh=False):
    try:
        path = asset_path(key, "exe")
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != size or not sha256:
            return None
        fingerprint = _installer_fingerprint(info)
        # On Windows st_ctime may be creation time, so stat alone cannot invalidate the cache.
        actual = digest_file(path) if fresh or os.name == "nt" else _cached_installer_digest(path, fingerprint)
        if actual == sha256 and fingerprint == _installer_fingerprint(path.stat()):
            return path
    except (MediaError, OSError, RuntimeError):
        pass
    return None


def remove_private_file(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.exception("No se pudo limpiar un archivo del almacenamiento privado.")


class PendingFiles:
    def __init__(self):
        self.written = []

    def persist(self, key, suffix, writer):
        temporary = None
        try:
            directory = media_directory("pending", create=True)
            target = asset_path(key, suffix)
            media_directory(target.parent.name, create=True)
            with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as output:
                temporary = Path(output.name)
                result = writer(output)
                output.flush()
                os.fsync(output.fileno())
            if settings.GAMING_ACCEL_MEDIA and target.parent.name in DELEGATED_DIRECTORIES:
                temporary.chmod(0o640)
            # A completed file becomes visible under its immutable name in one operation.
            os.link(temporary, target)
            self.written.append(target)
            return result
        except (OSError, RuntimeError) as error:
            raise MediaError("No se pudo guardar el archivo. Revisa el espacio y los permisos del almacenamiento.") from error
        finally:
            if temporary is not None:
                remove_private_file(temporary)

    def rollback(self, is_referenced):
        for path in self.written:
            if not is_referenced(path):
                remove_private_file(path)

    def save_cover(self, upload, key, suffix):
        def normalize(output):
            try:
                with Image.open(upload, formats=(COVER_FORMATS[suffix],)) as picture:
                    if picture.width * picture.height > settings.GAMING_COVER_MAX_PIXELS:
                        raise MediaError("Las dimensiones de la portada superan el límite permitido.")
                    if getattr(picture, "is_animated", False):
                        raise MediaError("Selecciona una portada estática.")
                    picture.verify()
                upload.seek(0)
                with Image.open(upload, formats=(COVER_FORMATS[suffix],)) as picture:
                    oriented = ImageOps.exif_transpose(picture)
                    mode = "RGBA" if suffix != "jpg" and ("A" in oriented.getbands() or "transparency" in oriented.info) else "RGB"
                    clean = oriented.convert(mode)
                    clean.info.clear()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                raise MediaError("La portada está corrupta o no coincide con su formato.") from error
            with clean:
                clean.save(output, format=COVER_FORMATS[suffix])
            size = output.tell()
            if not 0 < size <= settings.GAMING_COVER_MAX_BYTES:
                raise MediaError("La portada procesada supera el límite de tamaño.")
            return size

        return self.persist(key, suffix, normalize)

    def save_installer(self, upload, key):
        return self.save_upload(upload, key, "exe", settings.GAMING_INSTALLER_MAX_BYTES)

    def save_upload(self, upload, key, suffix, limit):
        def copy_and_hash(output):
            digest = hashlib.sha256()
            size = 0
            for block in upload.chunks(BLOCK_SIZE):
                size += len(block)
                if size > min(upload.size, limit):
                    raise MediaError("El archivo supera el tamaño permitido de la transferencia.")
                output.write(block)
                digest.update(block)
            if not size or size != upload.size:
                raise MediaError("La transferencia del archivo está incompleta.")
            return size, digest.hexdigest()

        return self.persist(key, suffix, copy_and_hash)
