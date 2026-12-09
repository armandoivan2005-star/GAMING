from django.db import transaction
from django.utils import timezone

from .demo_archive import export_file, load_manifest, validate_package, verify_export
from .demo_origin import approved_demo_origin
from .media_storage import MediaError
from .models import DemoStatus, Game, GameDemo, PublicationStatus


def published_demos():
    return GameDemo.objects.filter(
        status=DemoStatus.PUBLISHED, game__status=PublicationStatus.PUBLISHED,
    )


def public_manifest(key, entrypoint, package_hash):
    manifest = load_manifest(key)
    if (
        manifest and manifest.get("archive_sha256") == package_hash
        and manifest.get("entrypoint") == entrypoint and export_file(key, entrypoint, manifest)
    ):
        return manifest
    return None


@transaction.atomic
def change_demo_state(selection, action, audit):
    Game.objects.select_for_update().get(pk=selection.game_id)
    demo = GameDemo.objects.select_for_update().get(pk=selection.pk)
    if demo.game_id != selection.game_id:
        raise MediaError("La demostración cambió de videojuego. Vuelve a seleccionarla.")

    if action == "validate":
        if demo.status != DemoStatus.PENDING or not demo.package_key:
            raise MediaError("Selecciona una demostración pendiente con un ZIP adjunto.")
        manifest = validate_package(demo)
        demo.entrypoint = manifest["entrypoint"]
        demo.expanded_size = manifest["expanded_size"]
        demo.file_count = len(manifest["files"])
        demo.validated_at = timezone.now()
        demo.status = DemoStatus.VALIDATED
        demo.save(update_fields=["entrypoint", "expanded_size", "file_count", "validated_at", "status"])
        audit(demo, "ZIP validado y almacenado en privado.")
    elif action == "publish":
        if demo.status not in (DemoStatus.VALIDATED, DemoStatus.RETIRED):
            raise MediaError("Selecciona una revisión validada o retirada.")
        if not approved_demo_origin():
            raise MediaError("Configura un origen independiente y autorizado para demos.")
        verify_export(demo.package_key, demo.package_sha256, demo.entrypoint, demo.file_count, demo.expanded_size)
        current = GameDemo.objects.filter(
            game_id=demo.game_id, identifier=demo.identifier, status=DemoStatus.PUBLISHED,
        )
        for previous in current:
            previous.status = DemoStatus.RETIRED
            previous.save(update_fields=["status"])
            audit(previous, f"Retirada al publicar la revisión {demo.revision}.")
        demo.published_at = demo.published_at or timezone.now()
        demo.status = DemoStatus.PUBLISHED
        demo.save(update_fields=["published_at", "status"])
        audit(demo, "Revisión publicada después de verificar sus recursos.")
    elif action == "retire":
        if demo.status != DemoStatus.PUBLISHED:
            raise MediaError("Selecciona una revisión publicada.")
        demo.status = DemoStatus.RETIRED
        demo.save(update_fields=["status"])
        audit(demo, "Demostración retirada. Se conservó su paquete y su revisión.")
