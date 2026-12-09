"""Development-only HTTP server for published demo files, without Django sessions."""

import logging
import mimetypes
import re
import shutil
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from django.db import DatabaseError, close_old_connections, connections

from .demo_archive import export_file
from .demo_origin import launch_path
from .demos import public_manifest, published_demos


logger = logging.getLogger(__name__)
PORTAL_ORIGIN = "http://127.0.0.1:8000"
ROUTE = re.compile(r"/demos/([0-9a-f]{32})/(?:files/(.+))?\Z")
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".pck": "application/octet-stream",
}
CSP = (
    "default-src 'none'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
    "media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; "
    "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'"
)
DEMO_HEADERS = {
    "Content-Security-Policy": CSP,
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


def demo_content_type(target):
    return MIME_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"


def demo_with_manifest(key):
    demo = published_demos().select_related("game").filter(package_key=key).first()
    if demo is None:
        return None, None
    return demo, public_manifest(key, demo.entrypoint, demo.package_sha256)


def launch_page(demo, portal_origin=PORTAL_ORIGIN):
    entry = launch_path(demo.package_key) + "files/" + quote(demo.entrypoint)
    portal = portal_origin + "/juegos/" + quote(demo.game.slug) + "/"
    description = f"<p>{escape(demo.description)}</p>" if demo.description else ""
    controls = f"<p><strong>Controles</strong> {escape(demo.controls)}</p>" if demo.controls else ""
    return f"""<!doctype html>
<html lang="es-MX">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(demo.name)} · NovaSoft Gaming</title>
<style>
body{{max-width:42rem;margin:10vh auto;padding:1.25rem;color:#f8f5ec;background:#070913;font:1rem/1.6 system-ui}}
a{{color:#67d7ff}} a:focus-visible{{outline:.15rem solid #ffc84a;outline-offset:.2rem}}
.actions{{display:flex;gap:1.5rem;flex-wrap:wrap;margin-top:1.25rem}}
</style>
<main>
<h1>{escape(demo.name)}</h1>
{description}
{controls}
<p>La demo requiere un navegador con WebAssembly y WebGL. La exportación controla la carga inicial y las opciones del juego.</p>
<div class="actions"><a href="{escape(entry, quote=True)}">Abrir demo</a>
<a href="{escape(portal, quote=True)}">Volver a la ficha</a></div>
</main>
</html>""".encode()


class DemoHTTPServer(ThreadingHTTPServer):
    def __init__(self, origin):
        endpoint = urlsplit(origin)
        self.expected_host = endpoint.netloc
        super().__init__((endpoint.hostname, endpoint.port), DemoRequestHandler)


class DemoRequestHandler(BaseHTTPRequestHandler):
    def end_headers(self):
        for header, value in DEMO_HEADERS.items():
            self.send_header(header, value)
        super().end_headers()

    def do_GET(self):
        self.serve_demo()

    def do_HEAD(self):
        self.serve_demo()

    def serve_demo(self):
        if self.headers.get_all("Host", []) != [self.server.expected_host]:
            self.send_error(400)
            return
        if self.headers.get("Service-Worker", "").lower() == "script":
            self.send_error(403)
            return
        try:
            path = unquote(urlsplit(self.path).path, errors="strict")
        except ValueError:
            self.send_error(400)
            return
        route = ROUTE.fullmatch(path)
        if not route:
            self.send_error(404)
            return
        close_old_connections()
        try:
            key = UUID(route[1])
            demo, manifest = demo_with_manifest(key)
            if manifest is None:
                self.send_error(404)
                return
            if route[2] is None:
                page = launch_page(demo)
                self.send_content_headers("text/html; charset=utf-8", len(page))
                if self.command == "GET":
                    self.wfile.write(page)
            else:
                self.serve_resource(key, route[2], manifest)
        except DatabaseError:
            logger.exception("No se pudo verificar el estado de publicación.")
            self.send_error(503)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            connections.close_all()

    def serve_resource(self, key, filename, manifest):
        target = export_file(key, filename, manifest)
        try:
            source = target.open("rb") if target else None
        except OSError:
            source = None
        if source is None:
            self.send_error(404)
            return
        with source:
            self.send_content_headers(demo_content_type(target), manifest["files"][filename]["size"])
            if self.command == "GET":
                shutil.copyfileobj(source, self.wfile, length=128 * 1024)

    def send_content_headers(self, mime, size):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.end_headers()
