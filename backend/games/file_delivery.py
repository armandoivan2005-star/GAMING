from urllib.parse import quote

from django.http import HttpResponse
from django.utils.http import content_disposition_header


def accelerated_file(directory, filename, mime_type=None, *, attachment=None):
    response = HttpResponse(content_type=mime_type or "application/octet-stream")
    response["X-Accel-Redirect"] = f"/_gaming_internal/{directory}/{quote(filename, safe='/')}"
    if attachment:
        response["Content-Disposition"] = content_disposition_header(True, attachment)
    response["Cache-Control"] = "private, no-store"
    return response
