from django.core.management.base import BaseCommand
from django.db import transaction

from games.models import CatalogTheme, ChannelStatus, ChannelType, DistributionChannel, Game, Platform


class Command(BaseCommand):
    help = "Registra MISHIRO y Don Julio como borradores y conserva las ediciones existentes."

    @transaction.atomic
    def handle(self, *args, **options):
        windows, _ = Platform.objects.get_or_create(code="windows", defaults={"name": "Windows"})
        android, _ = Platform.objects.get_or_create(code="android", defaults={"name": "Android"})
        web, _ = Platform.objects.get_or_create(code="web", defaults={"name": "Web"})

        mishiro, _ = Game.objects.get_or_create(
            slug="mishiro",
            defaults={
                "name": "MISHIRO y los Pecesitos Matemáticos",
                "display_name": "MISHIRO",
                "subtitle": "y los Pecesitos Matemáticos",
                "theme": CatalogTheme.BLUE,
                "cover": "mishiro",
                "cover_alt": "Mishiro, un gato aventurero, en un mundo pixel art.",
                "genre": "Aventura educativa 2D",
                "short_description": "Aventura de plataformas y aprendizaje matemático.",
                "description": (
                    "Un gato aventurero recorre escenarios y mazmorras para recuperar diez peces dorados. "
                    "Cada reto suma experiencia y convierte las matemáticas en poderes para continuar el viaje."
                ),
            },
        )
        julio, _ = Game.objects.get_or_create(
            slug="don-julio",
            defaults={
                "name": "Don Julio: El Último Machetazo",
                "display_name": "Don Julio",
                "subtitle": "El Último Machetazo",
                "theme": CatalogTheme.WARM,
                "cover": "don-julio",
                "cover_alt": "Don Julio empuña un machete frente a criaturas sobrenaturales.",
                "genre": "Acción, aventura y terror folclórico mexicano",
                "short_description": "Aventura de terror folclórico mexicano con estética low-poly.",
                "description": (
                    "Un abuelo malhumorado se interna en el cerro para enfrentar criaturas sobrenaturales, "
                    "leyendas mexicanas y al mismísimo Diablo."
                ),
            },
        )

        DistributionChannel.objects.get_or_create(
            game=mishiro, platform=windows, kind=ChannelType.DIRECT,
        )
        DistributionChannel.objects.get_or_create(
            game=mishiro, platform=android, kind=ChannelType.STORE,
            defaults={
                "status": ChannelStatus.AVAILABLE,
                "external_url": "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego",
            },
        )
        DistributionChannel.objects.get_or_create(game=mishiro, platform=web, kind=ChannelType.DEMO)
        DistributionChannel.objects.get_or_create(game=julio, platform=windows, kind=ChannelType.DIRECT)
        self.stdout.write(self.style.SUCCESS("Catálogo inicial registrado. Se conservaron los registros existentes."))
