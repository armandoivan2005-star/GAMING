"""Run via manage.py shell in the restored Gaming V2 environment."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse

from games.media_storage import verified_installer
from games.mfa import MFAKeyError, unseal
from games.mfa_models import AdminMFA
from games.models import ChannelStatus, ChannelType, DistributionChannel, PublicationStatus
from games.releases import public_installers
from games.views import catalog_games, game_context


EXE_SHA = "499fac964063421824cd095e1dbf4d837bd3960bda852055e3fe1c29849ea0ab"
PLAY = "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(*, check_mfa):
    require(not settings.DEBUG and not settings.GAMING_ENABLE_INDEXING
            and not settings.GAMING_DEMO_ORIGIN and not settings.GAMING_MFA_ENROLLMENT
            and settings.GAMING_ACCEL_MEDIA and not settings.GAMING_LOCAL_DOWNLOADS,
            "Configuración de lanzamiento inesperada.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, inet_server_port(), current_setting('server_version_num')")
        database, role, port, version = cursor.fetchone()
    require((database, role, port) == ("gaming_db", "gaming_app", 5433) and 180000 <= int(version) < 190000,
            "La conexión no corresponde a Gaming en PostgreSQL 18/5433.")
    migrations = MigrationExecutor(connection)
    require(not migrations.migration_plan(migrations.loader.graph.leaf_nodes()), "Hay migraciones pendientes.")

    entries = {game.slug: game_context(game) for game in catalog_games()}
    require(set(entries) == {"mishiro", "don-julio"}, "Catálogo distinto del respaldado.")
    require(all(entry["has_cover"] for entry in entries.values()), "Falta alguna portada.")
    require(entries["don-julio"]["in_development"], "Cambió la disponibilidad de Don Julio.")
    require(not any(action["label"] == "Jugar demo" for entry in entries.values()
                    for action in entry["actions"]), "Hay una demo pública inesperada.")
    store = DistributionChannel.objects.filter(game__slug="mishiro", game__status=PublicationStatus.PUBLISHED,
        platform__code="android", platform__is_active=True, kind=ChannelType.STORE,
        status=ChannelStatus.AVAILABLE, external_url=PLAY).first()
    require(store is not None and store.valid_destination()
            and any(action["url"] == PLAY for action in entries["mishiro"]["actions"]),
            "Google Play no coincide con el canal autorizado.")
    version = public_installers().filter(game__slug="mishiro").first()
    require(version is not None and version.version == "1.0.0"
            and version.installer_name == "MISHIRO_Demo.exe"
            and version.file_size == 117976432 and version.sha256.lower() == EXE_SHA,
            "La versión pública difiere de la autorizada.")
    require(verified_installer(version.installer_key, version.file_size, version.sha256, fresh=True),
            "No se verificó el instalador privado.")
    uri = reverse("games:installer", args=["mishiro", version.pk])
    require(any(action["url"] == uri for action in entries["mishiro"]["actions"]),
            "La ficha no ofrece la descarga válida.")

    if check_mfa:
        admins = get_user_model().objects.filter(is_active=True, is_staff=True)
        require(admins.exists(), "Ninguna cuenta administrativa activa.")
        for admin_id in admins.values_list("pk", flat=True):
            device = AdminMFA.objects.filter(user_id=admin_id).first()
            require(device and device.encrypted_seed and device.assistance_until is None,
                    "Hay una cuenta sin MFA completa. Mantén el entorno aislado.")
            try:
                unseal(device.encrypted_seed, admin_id, device.generation)
            except MFAKeyError:
                raise SystemExit("No fue posible abrir un dispositivo MFA. Mantén el entorno aislado.") from None
    print(uri)
