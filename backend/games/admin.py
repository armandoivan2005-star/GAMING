import logging
from uuid import UUID, uuid4

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.db import DatabaseError
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.html import format_html

from .demo_forms import DemoMediaForm
from .demo_origin import demo_url
from .demos import change_demo_state
from .media_forms import GameMediaForm, VersionMediaForm
from .media_storage import MediaError, PendingFiles, original_installer_name
from .models import (
    ChannelStatus, ChannelType, DemoStatus, DistributionChannel, Game, GameCover, GameDemo, GameVersion, Platform,
    PublicationStatus,
)
from .releases import change_installer_publication

logger = logging.getLogger(__name__)


def status_badge(status, label):
    return format_html('<span class="admin-status admin-status-{}">{}</span>', status, label)


class MediaAdminMixin:
    def get_form(self, request, obj=None, **kwargs):
        base = super().get_form(request, obj, **kwargs)

        class RequestForm(base):
            def __init__(self, *args, **params):
                super().__init__(*args, media_request=request, **params)

        return RequestForm

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        request.pending_files = PendingFiles()
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except Exception as error:
            # The admin's database transaction has already unwound here.
            # Preserve the blob if the database cannot confirm that it is unreferenced.
            try:
                request.pending_files.rollback(self.media_is_referenced)
            except DatabaseError:
                logger.exception("No se pudo comprobar si el archivo privado tiene una referencia.")
            if not isinstance(error, MediaError):
                raise
            self.message_user(request, str(error), messages.ERROR)
            return HttpResponseRedirect(request.path)

    @staticmethod
    def media_is_referenced(path):
        key = UUID(path.stem)
        if path.suffix == ".exe":
            return GameVersion.objects.filter(installer_key=key).exists()
        if path.suffix == ".zip":
            return GameDemo.objects.filter(package_key=key).exists()
        return GameCover.objects.filter(pk=key).exists()


@admin.register(Game)
class GameAdmin(MediaAdminMixin, admin.ModelAdmin):
    form = GameMediaForm
    list_display = ("name", "slug", "genre", "display_status", "published_at", "updated_at")
    list_filter = ("status",)
    search_fields = ("name", "slug", "subtitle")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        ("Ficha", {"fields": ("name", "slug", "subtitle", "genre", "short_description", "description")}),
        ("Presentación", {"fields": ("display_name", "cover", "cover_alt", "theme")}),
        ("Publicación", {"fields": ("status", "published_at", "created_at", "updated_at")}),
    )

    @admin.display(description="Estado", ordering="status")
    def display_status(self, obj):
        return status_badge(obj.status, obj.get_status_display())

    def get_fieldsets(self, request, obj=None):
        presentation = self.fieldsets[1][1]["fields"]
        may_upload = request.user.has_perm("games.upload_gamecover")
        may_activate = request.user.has_perm("games.publish_gamecover")
        if may_activate:
            presentation += ("current_cover",)
        if may_upload:
            presentation += ("cover_upload",)
        if may_upload and may_activate:
            presentation += ("activate_uploaded_cover",)
        return (self.fieldsets[0], ("Presentación", {"fields": presentation}), self.fieldsets[2])

    def save_model(self, request, obj, form, change):
        if change:
            current = Game.objects.select_for_update().only("current_cover").get(pk=obj.pk)
            if "current_cover" not in request.POST or not request.user.has_perm("games.publish_gamecover"):
                obj.current_cover_id = current.current_cover_id
        super().save_model(request, obj, form, change)
        upload = form.cleaned_data.get("cover_upload")
        if upload:
            cover = GameCover(game=obj, suffix=form.cover_suffix)
            cover.file_size = request.pending_files.save_cover(upload, cover.pk, cover.suffix)
            cover.save(force_insert=True)
            self.log_change(request, obj, f"Portada guardada en el historial ({cover.id.hex[:8]}).")
            if form.cleaned_data.get("activate_uploaded_cover") and request.user.has_perm("games.publish_gamecover"):
                obj.current_cover = cover
                obj.save(update_fields=["current_cover"])
                self.log_change(request, obj, "Portada administrada activada.")

    def has_delete_permission(self, request, obj=None):
        if obj and obj.versions.filter(installer_key__isnull=False).exists():
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Platform)
class PlatformAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")
    prepopulated_fields = {"code": ("name",)}


class DistributionChannelForm(forms.ModelForm):
    class Meta:
        model = DistributionChannel
        fields = "__all__"
        help_texts = {
            "status": "La ficha calcula la disponibilidad de Windows desde la versión publicada. "
                      "Deshabilitado bloquea la descarga del canal.",
            "external_url": "Usa HTTPS para destinos externos. Déjala vacía para una descarga Windows "
                            "con instalador administrado. En Android, usa Google Play.",
        }


@admin.register(DistributionChannel)
class DistributionChannelAdmin(admin.ModelAdmin):
    form = DistributionChannelForm
    list_display = ("game", "platform", "kind", "display_status", "external_url", "updated_at")
    list_filter = ("platform", "kind", "status")
    search_fields = ("game__name", "platform__name", "external_url")
    autocomplete_fields = ("game", "platform")
    list_select_related = ("game", "platform")
    readonly_fields = ("updated_at",)
    fields = ("game", "platform", "kind", "status", "external_url", "updated_at")

    @admin.display(description="Estado", ordering="status")
    def display_status(self, obj):
        badge = status_badge(obj.status, obj.get_status_display())
        if (
            obj.status == ChannelStatus.UPCOMING and obj.kind == ChannelType.DIRECT
            and obj.platform.code == "windows" and obj.game.slug == "don-julio"
        ):
            return format_html('{}<span class="admin-status-detail">En desarrollo</span>', badge)
        return badge


@admin.register(GameVersion)
class GameVersionAdmin(MediaAdminMixin, admin.ModelAdmin):
    form = VersionMediaForm
    list_display = ("game", "platform", "version", "publication_state", "uploaded_at", "published_at")
    list_filter = ("platform", "status")
    search_fields = ("game__name", "version")
    autocomplete_fields = ("game", "platform")
    list_select_related = ("game", "platform")
    readonly_fields = ("created_at", "installer_name", "uploaded_at")
    actions = ("publish_installer", "retire_installer")
    fieldsets = (
        ("Versión", {"fields": ("game", "platform", "version", "release_notes")}),
        ("Publicación", {"fields": ("status", "published_at", "created_at")}),
        ("Metadatos del archivo", {"fields": ("file_size", "sha256")}),
    )

    @admin.display(description="Estado", ordering="status")
    def publication_state(self, obj):
        label = obj.get_status_display()
        if obj.installer_key:
            label = {"draft": "Pendiente", "published": "Publicada", "archived": "Retirada"}[obj.status]
        badge = status_badge(obj.status, label)
        if obj.platform.code == "windows" and obj.status == PublicationStatus.PUBLISHED and not obj.installer_key:
            return format_html('{}<span class="admin-status-detail">Sin instalador administrado</span>', badge)
        return badge

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.installer_key:
            return self.readonly_fields + (
                "game", "platform", "version", "file_size", "sha256", "published_at", "publication_state",
            )
        return self.readonly_fields

    def get_fieldsets(self, request, obj=None):
        if obj and obj.installer_key:
            return (
                self.fieldsets[0],
                ("Publicación", {"fields": ("publication_state", "published_at", "created_at")}),
                ("Instalador", {"fields": ("installer_name", "uploaded_at", "file_size", "sha256")}),
            )
        file_fields = self.fieldsets[2][1]["fields"]
        if request.user.has_perm("games.upload_installer") and (obj is None or obj.status == PublicationStatus.DRAFT):
            file_fields = ("installer_upload",) + file_fields
        return (*self.fieldsets[:2], ("Archivo", {"fields": file_fields}))

    def save_model(self, request, obj, form, change):
        upload = form.cleaned_data.get("installer_upload")
        if upload:
            Game.objects.select_for_update().get(pk=obj.game_id)
        if change:
            current = GameVersion.objects.select_for_update().get(pk=obj.pk)
            if current.installer_key:
                if upload:
                    raise MediaError("Esta versión ya tiene un instalador. Crea otra versión para sustituirla.")
                current.release_notes = obj.release_notes
                current.save(update_fields=["release_notes"])
                obj.refresh_from_db()
                return
            if upload and current.status != PublicationStatus.DRAFT:
                raise MediaError("La versión cambió de estado. Abre de nuevo el formulario.")
        if upload:
            obj.installer_key = uuid4()
            obj.file_size, obj.sha256 = request.pending_files.save_installer(upload, obj.installer_key)
            if GameVersion.objects.filter(
                game_id=obj.game_id, installer_key__isnull=False, sha256=obj.sha256,
            ).exists():
                raise MediaError("Este juego ya tiene una versión con el mismo SHA-256. Reutiliza ese registro.")
            obj.installer_name = original_installer_name(upload.name)
            obj.uploaded_at = timezone.now()
        super().save_model(request, obj, form, change)
        if upload:
            self.log_change(request, obj, "Instalador Windows registrado como pendiente.")

    def has_delete_permission(self, request, obj=None):
        if obj and obj.installer_key:
            return False
        return super().has_delete_permission(request, obj)

    def has_publish_permission(self, request):
        return self.has_change_permission(request) and request.user.has_perm("games.publish_installer")

    def set_installation_state(self, request, queryset, publish):
        selected = list(queryset[:2])
        if len(selected) != 1:
            self.message_user(request, "Selecciona una sola versión.", messages.ERROR)
            return
        try:
            change_installer_publication(selected[0], publish, lambda version, note: self.log_change(request, version, note))
        except MediaError as error:
            self.message_user(request, str(error), messages.ERROR)
        except (Game.DoesNotExist, GameVersion.DoesNotExist):
            self.message_user(request, "La versión ya no existe.", messages.ERROR)
        else:
            self.message_user(request, "Estado del instalador actualizado.")

    @admin.action(permissions=["publish"], description="Publicar o restaurar el instalador seleccionado")
    def publish_installer(self, request, queryset):
        return self.set_installation_state(request, queryset, publish=True)

    @admin.action(permissions=["publish"], description="Retirar el instalador seleccionado")
    def retire_installer(self, request, queryset):
        return self.set_installation_state(request, queryset, publish=False)


@admin.register(GameDemo)
class GameDemoAdmin(MediaAdminMixin, admin.ModelAdmin):
    form = DemoMediaForm
    list_display = ("name", "game", "identifier", "revision", "display_status", "godot_version", "published_at")
    list_filter = ("status", "game")
    search_fields = ("name", "identifier", "revision", "game__name")
    list_select_related = ("game",)
    autocomplete_fields = ("game",)
    prepopulated_fields = {"identifier": ("name",)}
    readonly_fields = (
        "status", "created_at", "validated_at", "published_at", "package_key", "package_size",
        "package_sha256", "entrypoint", "expanded_size", "file_count", "approved_url",
    )
    actions = ("validate_demo", "publish_demo", "retire_demo")

    @admin.display(description="Estado", ordering="status")
    def display_status(self, obj):
        return status_badge(obj.status, obj.get_status_display())

    def get_prepopulated_fields(self, request, obj=None):
        return {} if obj and obj.package_key else super().get_prepopulated_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.package_key:
            return self.readonly_fields + ("game", "identifier", "revision")
        return self.readonly_fields

    def get_fieldsets(self, request, obj=None):
        package = ("package_key", "package_size", "package_sha256", "entrypoint", "expanded_size", "file_count")
        if request.user.has_perm("games.upload_demo") and (obj is None or not obj.package_key):
            package = ("demo_upload",) + package
        return (
            ("Demostración", {"fields": ("game", "name", "identifier", "revision", "description", "controls", "godot_version", "notes")}),
            ("Paquete Web", {"fields": package}),
            ("Publicación", {"fields": ("status", "created_at", "validated_at", "published_at", "approved_url")}),
        )

    @admin.display(description="URL pública aprobada")
    def approved_url(self, obj):
        if obj and obj.status == DemoStatus.PUBLISHED and obj.game.status == PublicationStatus.PUBLISHED:
            return demo_url(obj.package_key) or "—"
        return "—"

    def save_model(self, request, obj, form, change):
        upload = form.cleaned_data.get("demo_upload")
        if change:
            current = GameDemo.objects.select_for_update().get(pk=obj.pk)
            if current.package_key:
                if upload:
                    raise MediaError("Esta revisión ya tiene un ZIP. Agrega una nueva revisión.")
                editable = ("name", "description", "controls", "godot_version", "notes")
                for field in editable:
                    setattr(current, field, getattr(obj, field))
                current.save(update_fields=editable)
                obj.refresh_from_db()
                return
        if upload:
            obj.package_key = uuid4()
            obj.package_size, obj.package_sha256 = request.pending_files.save_upload(
                upload, obj.package_key, "zip", settings.GAMING_DEMO_MAX_ZIP_BYTES,
            )
        super().save_model(request, obj, form, change)
        if upload:
            self.log_change(request, obj, "Paquete ZIP agregado como pendiente.")

    def has_delete_permission(self, request, obj=None):
        if obj and obj.package_key:
            return False
        return super().has_delete_permission(request, obj)

    def has_validate_permission(self, request):
        return self.has_change_permission(request) and request.user.has_perm("games.validate_demo")

    def has_publish_permission(self, request):
        return self.has_change_permission(request) and request.user.has_perm("games.publish_demo")

    def has_retire_permission(self, request):
        return self.has_change_permission(request) and request.user.has_perm("games.retire_demo")

    def apply_demo_action(self, request, queryset, action):
        selected = list(queryset[:2])
        if len(selected) != 1:
            self.message_user(request, "Selecciona una sola revisión.", messages.ERROR)
            return
        try:
            change_demo_state(selected[0], action, lambda demo, note: self.log_change(request, demo, note))
        except MediaError as error:
            self.message_user(request, str(error), messages.ERROR)
        except (Game.DoesNotExist, GameDemo.DoesNotExist):
            self.message_user(request, "La demostración ya no existe.", messages.ERROR)
        else:
            self.message_user(request, "Estado de la demostración actualizado.")

    @admin.action(permissions=["validate"], description="Validar el ZIP de la revisión seleccionada")
    def validate_demo(self, request, queryset):
        self.apply_demo_action(request, queryset, "validate")

    @admin.action(permissions=["publish"], description="Publicar o restaurar la revisión seleccionada")
    def publish_demo(self, request, queryset):
        self.apply_demo_action(request, queryset, "publish")

    @admin.action(permissions=["retire"], description="Retirar la revisión seleccionada")
    def retire_demo(self, request, queryset):
        self.apply_demo_action(request, queryset, "retire")
