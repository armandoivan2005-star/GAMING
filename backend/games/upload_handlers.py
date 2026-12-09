import os
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.core.files.uploadhandler import FileUploadHandler, SkipFile

from .media_storage import BLOCK_SIZE, MediaError, media_directory


class BoundedDiskUploadHandler(FileUploadHandler):
    chunk_size = BLOCK_SIZE

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        if hasattr(self, "file"):
            del self.file
        rules = {
            "cover_upload": ("game", "upload_gamecover", settings.GAMING_COVER_MAX_BYTES),
            "installer_upload": ("gameversion", "upload_installer", settings.GAMING_INSTALLER_MAX_BYTES),
            "demo_upload": ("gamedemo", "upload_demo", settings.GAMING_DEMO_MAX_ZIP_BYTES),
        }
        rule = rules.get(self.field_name)
        if rule is None:
            self.reject("El campo no admite archivos.")
        model, permission, self.limit = rule
        match = getattr(self.request, "resolver_match", None)
        user = getattr(self.request, "user", None)
        routes = {f"games_{model}_add": "add", f"games_{model}_change": "change"}
        action = routes.get(match.url_name) if match and match.namespace == "admin" else None
        if not (
            action and user and user.is_active and user.is_staff
            and user.has_perms((f"games.{permission}", f"games.{action}_{model}"))
        ):
            self.reject("Tu cuenta no puede subir archivos desde este formulario.")
        if self.content_length is not None and self.content_length > self.limit:
            self.reject("El archivo supera el límite de subida.")
        try:
            self.file = NamedTemporaryFile(dir=media_directory("uploads", create=True), suffix=".upload")
        except (MediaError, OSError) as error:
            self.reject(str(error) if isinstance(error, MediaError) else "No se pudo iniciar la subida al disco.")

    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > self.limit:
            self.reject("El archivo supera el límite de subida.")
        try:
            self.file.write(raw_data)
        except OSError:
            self.reject("No se pudo completar la subida al disco. Revisa el espacio disponible.")

    def file_complete(self, file_size):
        try:
            self.file.seek(0, os.SEEK_SET)
        except OSError:
            self.record_error("No se pudo recuperar la transferencia. Revisa el espacio disponible.")
            self.file.close()
            return None
        return UploadedFile(self.file, self.file_name, self.content_type, file_size, self.charset, self.content_type_extra)

    def upload_interrupted(self):
        if getattr(self, "file", None) is not None and not self.file.closed:
            self.record_error("La transferencia del archivo fue interrumpida.")
            self.file.close()

    def record_error(self, message):
        self.request.media_upload_error = message

    def reject(self, message):
        self.record_error(message)
        if hasattr(self, "file"):
            self.file.close()
        raise SkipFile()
