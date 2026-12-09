from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver
from django.core.management.base import CommandError


class Command(StaticRunserver):
    def run(self, **options):
        if self.addr not in {"127.0.0.1", "::1", "localhost"}:
            raise CommandError("El servidor de desarrollo solo puede escuchar en localhost.")
        super().run(**options)
