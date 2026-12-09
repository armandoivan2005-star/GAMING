"""Authorize demo delivery on the independent production host, before sessions."""

from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotAllowed, HttpResponseNotFound

from .demo_archive import export_file
from .demo_origin import approved_demo_origin
from .demo_server import DEMO_HEADERS, ROUTE, demo_content_type, demo_with_manifest, launch_page
from .file_delivery import accelerated_file


class DemoHostMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = approved_demo_origin()
        if not origin or request.get_host().lower() != urlsplit(origin).netloc:
            return self.get_response(request)

        response = self.serve_demo(request)
        for name, value in DEMO_HEADERS.items():
            response[name] = value
        return response

    @staticmethod
    def serve_demo(request):
        if request.method not in ("GET", "HEAD"):
            return HttpResponseNotAllowed(("GET", "HEAD"))
        if request.headers.get("Service-Worker", "").lower() == "script":
            return HttpResponseForbidden()
        route = ROUTE.fullmatch(request.path_info)
        if not route:
            return HttpResponseNotFound()
        key = UUID(route[1])
        demo, manifest = demo_with_manifest(key)
        if not manifest:
            return HttpResponseNotFound()
        filename = route[2]
        if filename is None:
            return HttpResponse(launch_page(demo, settings.GAMING_PORTAL_ORIGIN))
        target = export_file(key, filename, manifest)
        if target is None:
            return HttpResponseNotFound()
        return accelerated_file("demos", f"{key.hex}/files/{filename}", demo_content_type(target))
