from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from .media_storage import MediaError, verified_installer
from .models import ChannelStatus, ChannelType, DistributionChannel, Game, GameVersion, PublicationStatus


def published_windows_installers():
    return GameVersion.objects.filter(
        installer_key__isnull=False, status=PublicationStatus.PUBLISHED,
        platform__code="windows", platform__is_active=True,
    )


def has_verified_windows_installer(game_id, platform_id):
    version = published_windows_installers().filter(game_id=game_id, platform_id=platform_id).first()
    return bool(version and verified_installer(version.installer_key, version.file_size, version.sha256, fresh=True))


def public_installers():
    disabled_channel = DistributionChannel.objects.filter(
        game_id=OuterRef("game_id"), platform_id=OuterRef("platform_id"),
        kind=ChannelType.DIRECT, status=ChannelStatus.DISABLED,
    )
    return published_windows_installers().filter(
        game__status=PublicationStatus.PUBLISHED,
    ).exclude(Exists(disabled_channel))


@transaction.atomic
def change_installer_publication(selection, publish, audit):
    # Serialize publication, retirement, restoration and installer assignment per game.
    Game.objects.select_for_update().get(pk=selection.game_id)
    version = GameVersion.objects.select_for_update(of=("self",)).select_related("platform").get(pk=selection.pk)
    if version.game_id != selection.game_id or not version.installer_key:
        raise MediaError("Selecciona una versión con instalador administrado.")
    if publish:
        if version.platform.code != "windows" or not version.platform.is_active:
            raise MediaError("La plataforma Windows debe estar activa para publicar.")
        if not verified_installer(version.installer_key, version.file_size, version.sha256, fresh=True):
            raise MediaError("El instalador no está completo o su SHA-256 cambió. Se conservó la versión vigente.")
        previous = GameVersion.objects.filter(
            game_id=version.game_id, platform_id=version.platform_id,
            installer_key__isnull=False, status=PublicationStatus.PUBLISHED,
        ).exclude(pk=version.pk)
        for entry in previous:
            entry.status = PublicationStatus.ARCHIVED
            entry.save(update_fields=["status"])
            audit(entry, f"Instalador retirado al publicar la versión {version.version}.")
        if version.status != PublicationStatus.PUBLISHED:
            version.published_at = version.published_at or timezone.now()
            version.status = PublicationStatus.PUBLISHED
            version.save(update_fields=["status", "published_at"])
            audit(version, "Instalador publicado después de verificar el tamaño y el SHA-256.")
    elif version.status != PublicationStatus.ARCHIVED:
        version.status = PublicationStatus.ARCHIVED
        version.save(update_fields=["status"])
        audit(version, "Instalador retirado. Se conservaron el archivo y sus metadatos.")
