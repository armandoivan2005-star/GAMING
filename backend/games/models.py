import re
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from .mfa_models import AdminMFA, AdminRecoveryCode, AdminSecurityEvent  # noqa: F401

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator, URLValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .catalog_assets import COVER_CHOICES


class PublicationStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    PUBLISHED = "published", "Publicado"
    ARCHIVED = "archived", "Archivado"


class ChannelType(models.TextChoices):
    DIRECT = "direct", "Descarga directa"
    STORE = "store", "Tienda externa"
    DEMO = "demo", "Demo web"


class ChannelStatus(models.TextChoices):
    UPCOMING = "upcoming", "Próximamente"
    AVAILABLE = "available", "Disponible"
    DISABLED = "disabled", "Deshabilitado"


class CatalogTheme(models.TextChoices):
    DEFAULT = "default", "NovaSoft"
    BLUE = "blue", "Azul"
    WARM = "warm", "Cálido"


slug_format = RegexValidator(
    r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z",
    "Usa minúsculas, números y guiones entre palabras.",
)
sha256_format = RegexValidator(
    r"\A[0-9a-fA-F]{64}\Z",
    "Introduce un SHA-256 de 64 caracteres hexadecimales.",
)
https_url = URLValidator(schemes=["https"])


def validate_url_without_credentials(value):
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ValidationError("Introduce una URL válida.") from None
    if parsed.username is not None or parsed.password is not None:
        raise ValidationError("La URL no puede contener credenciales.")


class Publication(models.Model):
    status = models.CharField(
        "estado", max_length=16, choices=PublicationStatus.choices, default=PublicationStatus.DRAFT
    )
    created_at = models.DateTimeField("fecha de creación", auto_now_add=True)
    published_at = models.DateTimeField("fecha de publicación", blank=True, null=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if self.status == PublicationStatus.PUBLISHED and self.published_at is None:
            raise ValidationError({"published_at": "Indica la fecha antes de publicar."})


def publication_constraints(prefix):
    return [
        models.CheckConstraint(
            condition=Q(status__in=PublicationStatus.values),
            name=f"{prefix}_status_valid",
        ),
        models.CheckConstraint(
            condition=~Q(status=PublicationStatus.PUBLISHED) | Q(published_at__isnull=False),
            name=f"{prefix}_published_at_required",
        ),
    ]


class Game(Publication):
    name = models.CharField("nombre", max_length=200)
    slug = models.SlugField("slug", max_length=100, unique=True, validators=[slug_format])
    subtitle = models.CharField("subtítulo", max_length=160, blank=True)
    short_description = models.CharField("descripción corta", max_length=300, blank=True)
    description = models.TextField("descripción completa", blank=True)
    genre = models.CharField("género", max_length=120, blank=True)
    display_name = models.CharField("nombre corto de cartelera", max_length=80, blank=True)
    cover = models.CharField("portada local", max_length=32, choices=COVER_CHOICES, blank=True)
    cover_alt = models.CharField("texto alternativo de portada", max_length=180, blank=True)
    current_cover = models.ForeignKey(
        "GameCover", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        verbose_name="portada administrada activa",
    )
    theme = models.CharField(
        "tema visual", max_length=12, choices=CatalogTheme.choices, default=CatalogTheme.DEFAULT, blank=True,
    )
    updated_at = models.DateTimeField("fecha de actualización", auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "videojuego"
        verbose_name_plural = "videojuegos"
        constraints = publication_constraints("game")

    def __str__(self):
        return self.name

    @property
    def headline(self):
        return self.display_name or self.name


class AdminLoginBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    expires_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveIntegerField(default=0)


class GameCover(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="cover_history")
    suffix = models.CharField(max_length=4, choices=[("png", "PNG"), ("jpg", "JPEG"), ("webp", "WebP")])
    file_size = models.PositiveBigIntegerField("tamaño en bytes")
    uploaded_at = models.DateTimeField("fecha de subida", auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "portada administrada"
        verbose_name_plural = "portadas administradas"
        permissions = [
            ("upload_gamecover", "Puede subir portadas administradas"),
            ("publish_gamecover", "Puede activar portadas administradas"),
        ]

    def __str__(self):
        stamp = timezone.localtime(self.uploaded_at).strftime("%Y-%m-%d %H:%M:%S")
        return f"{self.get_suffix_display()} · {stamp} · {self.id.hex[:8]}"


class Platform(models.Model):
    name = models.CharField("nombre", max_length=80)
    code = models.SlugField("código", max_length=32, unique=True, validators=[slug_format])
    is_active = models.BooleanField("activa", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "plataforma"
        verbose_name_plural = "plataformas"

    def __str__(self):
        return self.name


class DistributionChannel(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="channels", verbose_name="videojuego")
    platform = models.ForeignKey(
        Platform, on_delete=models.PROTECT, related_name="channels", verbose_name="plataforma"
    )
    kind = models.CharField("tipo de distribución", max_length=16, choices=ChannelType.choices)
    status = models.CharField(
        "estado", max_length=16, choices=ChannelStatus.choices, default=ChannelStatus.UPCOMING
    )
    external_url = models.URLField(
        "URL externa",
        max_length=500,
        blank=True,
        validators=[https_url, validate_url_without_credentials],
        help_text="Usa HTTPS. Los canales disponibles necesitan una URL. Android se distribuye mediante Google Play.",
    )
    updated_at = models.DateTimeField("fecha de actualización", auto_now=True)

    class Meta:
        ordering = ["game__name", "platform__name", "kind"]
        verbose_name = "canal de distribución"
        verbose_name_plural = "canales de distribución"
        constraints = [
            models.UniqueConstraint(fields=["game", "platform", "kind"], name="channel_game_platform_kind_uniq"),
            models.CheckConstraint(condition=Q(kind__in=ChannelType.values), name="channel_kind_valid"),
            models.CheckConstraint(condition=Q(status__in=ChannelStatus.values), name="channel_status_valid"),
            models.CheckConstraint(
                condition=~Q(kind=ChannelType.STORE, status=ChannelStatus.AVAILABLE) | ~Q(external_url=""),
                name="channel_available_store_url_required",
            ),
        ]

    def clean(self):
        super().clean()
        if self.kind == ChannelType.DEMO:
            if self.external_url:
                raise ValidationError({"external_url": "Publica el paquete desde Demostraciones Web."})
            return
        if self.status != ChannelStatus.AVAILABLE or not self.platform_id:
            return
        try:
            windows_managed = self.kind == ChannelType.DIRECT and self.platform.code == "windows" and not self.external_url
            if windows_managed:
                from .releases import has_verified_windows_installer

                if has_verified_windows_installer(self.game_id, self.platform_id):
                    return
                raise ValidationError({
                    "status": "Para dejar la URL externa vacía, publica una versión Windows con un instalador "
                              "administrado cuyo tamaño y SHA-256 coincidan.",
                })
            valid = self.valid_destination()
        except Platform.DoesNotExist:
            return  # The foreign key field reports the invalid platform.
        if not valid:
            raise ValidationError({
                "external_url": "Indica un destino HTTPS válido para este canal. En Android, usa Google Play.",
            })

    @property
    def is_android_store(self):
        return self.platform.code == "android" and self.kind == ChannelType.STORE

    def valid_destination(self):
        if self.kind == ChannelType.DEMO or not self.external_url or (self.platform.code == "android" and not self.is_android_store):
            return False
        try:
            https_url(self.external_url)
            validate_url_without_credentials(self.external_url)
            url = urlsplit(self.external_url)
        except (ValidationError, ValueError):
            return False
        if re.search(r"\.apk(?:$|[/;])", unquote(url.path), re.IGNORECASE):
            return False
        if self.is_android_store:
            package_ids = parse_qs(url.query).get("id", [])
            return (
                url.netloc.lower() == "play.google.com"
                and url.path == "/store/apps/details"
                and len(package_ids) == 1
                and bool(re.fullmatch(r"[a-zA-Z][\w]*(?:\.[a-zA-Z][\w]*)+", package_ids[0], flags=re.ASCII))
            )
        return True

    def __str__(self):
        return f"{self.game} · {self.platform} · {self.get_kind_display()}"


class GameVersion(Publication):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="versions", verbose_name="videojuego")
    platform = models.ForeignKey(
        Platform, on_delete=models.PROTECT, related_name="versions", verbose_name="plataforma"
    )
    version = models.CharField("número de versión", max_length=64)
    release_notes = models.TextField("notas de versión", blank=True)
    file_size = models.PositiveBigIntegerField(
        "tamaño en bytes", blank=True, null=True, validators=[MinValueValidator(1)]
    )
    sha256 = models.CharField("SHA-256", max_length=64, blank=True, validators=[sha256_format])
    installer_key = models.UUIDField("archivo interno", null=True, blank=True, unique=True, editable=False)
    installer_name = models.CharField("nombre del archivo", max_length=120, blank=True, editable=False)
    uploaded_at = models.DateTimeField("fecha de subida", null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "versión"
        verbose_name_plural = "versiones"
        permissions = [
            ("upload_installer", "Puede subir instaladores Windows"),
            ("publish_installer", "Puede publicar o retirar instaladores Windows"),
        ]
        constraints = [
            *publication_constraints("version"),
            models.UniqueConstraint(fields=["game", "platform", "version"], name="version_game_platform_number_uniq"),
            models.CheckConstraint(
                condition=Q(file_size__isnull=True) | Q(file_size__gt=0),
                name="version_file_size_positive",
            ),
            models.CheckConstraint(
                condition=Q(installer_key__isnull=True) | (
                    Q(file_size__isnull=False, file_size__gt=0, uploaded_at__isnull=False, sha256__regex=r"^[0-9a-f]{64}$")
                    & ~Q(installer_name="")
                ),
                name="version_installer_metadata_complete",
            ),
            models.UniqueConstraint(
                fields=["game", "sha256"], condition=Q(installer_key__isnull=False),
                name="version_installer_hash_per_game",
            ),
            models.UniqueConstraint(
                fields=["game", "platform"],
                condition=Q(installer_key__isnull=False, status=PublicationStatus.PUBLISHED),
                name="version_current_installer_per_platform",
            ),
        ]

    def __str__(self):
        return f"{self.game} · {self.platform} · {self.version}"


class DemoStatus(models.TextChoices):
    PENDING = "pending", "Pendiente"
    VALIDATED = "validated", "Validada"
    PUBLISHED = "published", "Publicada"
    RETIRED = "retired", "Retirada"


class GameDemo(models.Model):
    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="demos", verbose_name="videojuego")
    name = models.CharField("nombre", max_length=160)
    identifier = models.SlugField("identificador de la demo", max_length=100, validators=[slug_format])
    revision = models.CharField("revisión interna", max_length=64)
    description = models.TextField("descripción", blank=True)
    controls = models.CharField("controles", max_length=300, blank=True)
    godot_version = models.CharField("versión de Godot", max_length=40, blank=True)
    notes = models.TextField("notas técnicas", blank=True)
    status = models.CharField(
        "estado", max_length=16, choices=DemoStatus.choices, default=DemoStatus.PENDING, editable=False,
    )
    created_at = models.DateTimeField("fecha de creación", auto_now_add=True)
    validated_at = models.DateTimeField("fecha de validación", null=True, editable=False)
    published_at = models.DateTimeField("fecha de publicación", null=True, editable=False)
    package_key = models.UUIDField("identificador del paquete", null=True, unique=True, editable=False)
    package_size = models.PositiveBigIntegerField("tamaño del ZIP", null=True, editable=False)
    package_sha256 = models.CharField("SHA-256 del ZIP", max_length=64, blank=True, editable=False)
    entrypoint = models.CharField("HTML de entrada", max_length=220, blank=True, editable=False)
    expanded_size = models.PositiveBigIntegerField("tamaño descomprimido", null=True, editable=False)
    file_count = models.PositiveIntegerField("número de archivos", null=True, editable=False)

    class Meta:
        ordering = ["game_id", "identifier", "-created_at"]
        verbose_name = "demostración Web"
        verbose_name_plural = "demostraciones Web"
        permissions = [
            ("upload_demo", "Puede subir paquetes de demostraciones"),
            ("validate_demo", "Puede validar paquetes de demostraciones"),
            ("publish_demo", "Puede publicar y restaurar demostraciones"),
            ("retire_demo", "Puede retirar demostraciones"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=DemoStatus.values), name="demo_status_valid"),
            models.CheckConstraint(
                condition=Q(package_key__isnull=True) | Q(
                    package_size__isnull=False, package_size__gt=0, package_sha256__regex=r"^[0-9a-f]{64}$",
                ),
                name="demo_package_metadata_complete",
            ),
            models.CheckConstraint(
                condition=Q(status=DemoStatus.PENDING) | (
                    Q(package_key__isnull=False, validated_at__isnull=False, expanded_size__isnull=False,
                      expanded_size__gt=0, file_count__isnull=False, file_count__gt=0) & ~Q(entrypoint="")
                ),
                name="demo_validation_metadata_complete",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[DemoStatus.PUBLISHED, DemoStatus.RETIRED]) | Q(published_at__isnull=False),
                name="demo_publication_date_required",
            ),
            models.UniqueConstraint(fields=["game", "identifier", "revision"], name="demo_revision_per_game"),
            models.UniqueConstraint(
                fields=["game", "identifier"], condition=Q(status=DemoStatus.PUBLISHED),
                name="demo_current_revision_per_game",
            ),
        ]

    def __str__(self):
        return f"{self.name} · {self.revision}"
