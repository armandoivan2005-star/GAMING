from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError

from games.demo_origin import LOCAL_DEMO_HOST, approved_demo_origin
from games.demo_server import DemoHTTPServer


class Command(BaseCommand):
    help = "Sirve revisiones Web publicadas desde un origen loopback independiente para desarrollo."

    def handle(self, *args, **options):
        origin = approved_demo_origin()
        if not origin or urlsplit(origin).hostname != LOCAL_DEMO_HOST:
            raise CommandError("Configura un origen HTTP autorizado en 127.0.0.2 para el servidor local.")
        try:
            with DemoHTTPServer(origin) as server:
                self.stdout.write(f"Servidor local de demostraciones: {origin}")
                server.serve_forever()
        except KeyboardInterrupt:
            return
        except OSError as error:
            raise CommandError(f"No se pudo iniciar el servidor local de demostraciones: {error}") from error
