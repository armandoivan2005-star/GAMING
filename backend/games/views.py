from uuid import UUID

from django.conf import settings
from django.contrib import admin
from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import Exists, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import JSONObject
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .catalog_assets import COVERS, cover_file, cover_variant
from .demo_origin import approved_demo_origin, demo_url
from .demos import public_manifest, published_demos
from .file_delivery import accelerated_file
from .media_storage import COVER_CONTENT_TYPES, readable_asset, verified_installer
from .models import CatalogTheme, ChannelStatus, ChannelType, DistributionChannel, Game, GameDemo, PublicationStatus
from .releases import public_installers
from .seo import page_metadata, public_origin


def published_games():
    return Game.objects.filter(status=PublicationStatus.PUBLISHED)


def catalog_games():
    channels = (
        DistributionChannel.objects.select_related("platform")
        .filter(platform__is_active=True)
        .exclude(status=ChannelStatus.DISABLED)
        .filter(~Q(platform__code="android") | Q(kind=ChannelType.STORE))
        .order_by("platform__name", "kind")
    )
    games = published_games().select_related("current_cover").prefetch_related(
        Prefetch("channels", queryset=channels, to_attr="catalog_channels"),
    )
    games = games.annotate(has_demos=Exists(GameDemo.objects.filter(game_id=OuterRef("pk"))))
    if approved_demo_origin():
        demos = published_demos().filter(game_id=OuterRef("pk")).order_by("identifier").annotate(
            card=JSONObject(package="package_key", entrypoint="entrypoint", sha="package_sha256", name="name"),
        ).values("card")
        games = games.annotate(published_web_demos=ArraySubquery(demos))
    if settings.GAMING_LOCAL_DOWNLOADS or settings.GAMING_ACCEL_MEDIA:
        installers = public_installers().filter(game_id=OuterRef("pk")).annotate(
            download=JSONObject(id="pk", key="installer_key", size="file_size", sha256="sha256"),
        ).values("download")
        games = games.annotate(local_installer=Subquery(installers[:1]))
    return games


def game_cover(game):
    selected = game.current_cover
    if selected and selected.game_id == game.pk and selected.suffix in COVER_CONTENT_TYPES:
        path = readable_asset(selected.pk, selected.suffix, selected.file_size)
        if path:
            return path, COVER_CONTENT_TYPES[selected.suffix]
    return cover_file(game.cover), None


def game_context(game):
    actions = []
    local = getattr(game, "local_installer", None)
    if local and verified_installer(UUID(local["key"]), local["size"], local["sha256"]):
        actions.append({
            "platform": {"name": "Windows"},
            "label": "Descargar para Windows",
            "url": reverse("games:installer", args=[game.slug, local["id"]]),
        })
    else:
        local = None
    active_demos = []
    for card in getattr(game, "published_web_demos", ()):
        key = UUID(card["package"])
        if public_manifest(key, card["entrypoint"], card["sha"]):
            active_demos.append({"platform": {"name": card["name"]}, "label": "Jugar demo", "url": demo_url(key), "external": True})
    actions.extend(active_demos)
    announced_on_web = False
    windows_pending = False
    for channel in game.catalog_channels:
        if local and channel.platform.code == "windows" and channel.kind == ChannelType.DIRECT:
            continue
        if channel.kind == ChannelType.DEMO and channel.platform.code == "web":
            announced_on_web = True
            if active_demos:
                continue
        available = channel.status == ChannelStatus.AVAILABLE and channel.valid_destination()
        if channel.is_android_store:
            label = "Google Play"
        elif channel.kind == ChannelType.DIRECT and channel.platform.code == "windows":
            label = "Descargar para Windows" if available else "Versión para Windows"
            windows_pending = not available
        else:
            label = channel.get_kind_display()
        actions.append({
            "platform": channel.platform,
            "label": label,
            "url": channel.external_url if available else "",
            "external": available,
        })
    if game.has_demos and not active_demos and not announced_on_web:
        actions.append({"platform": {"name": "Web"}, "label": "Demo", "url": ""})
    artwork, mime_type = game_cover(game)
    bundled_size = COVERS[game.cover][2] if artwork and mime_type is None else None
    return {
        "game": game,
        "theme": game.theme if game.theme in CatalogTheme.values else CatalogTheme.DEFAULT,
        "has_cover": bool(artwork),
        "bundled_size": bundled_size,
        "in_development": game.slug == "don-julio" and windows_pending and not any(action["url"] for action in actions),
        "actions": actions,
    }


@require_safe
def catalog(request):
    entries = [game_context(game) for game in catalog_games().order_by("pk")]
    featured = next((entry for entry in entries if entry["has_cover"]), None)
    return render(request, "games/index.html", {
        "entries": entries,
        "seo": page_metadata(cover=featured),
        "can_access_admin": admin.site.has_permission(request),
    })


@require_safe
def detail(request, slug):
    game = get_object_or_404(catalog_games(), slug=slug)
    entry = game_context(game)
    return render(request, "games/detail.html", {"entry": entry, "seo": page_metadata(game, entry)})


@require_safe
def robots(request):
    origin = public_origin()
    if not origin:
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    sitemap_url = origin + reverse("games:sitemap")
    return HttpResponse(f"User-agent: *\nDisallow: /admin/\nSitemap: {sitemap_url}\n", content_type="text/plain")


@require_safe
def sitemap(request):
    origin = public_origin()
    if not origin:
        raise Http404
    slugs = published_games().order_by("slug").values_list("slug", flat=True)
    urls = [origin + reverse("games:catalog"), *(origin + reverse("games:detail", args=[slug]) for slug in slugs)]
    return render(request, "games/sitemap.xml", {"urls": urls}, content_type="application/xml")


@require_safe
@never_cache
def cover(request, slug):
    game = get_object_or_404(published_games().select_related("current_cover"), slug=slug)
    artwork, mime_type = game_cover(game)
    if artwork is None:
        raise Http404
    if settings.GAMING_ACCEL_MEDIA and mime_type:
        return accelerated_file("covers", artwork.name, mime_type)
    if mime_type is None:
        variant = cover_variant(game.cover, request.GET.get("w"))
        if variant:
            artwork, mime_type = variant, "image/webp"
    try:
        return FileResponse(artwork.open("rb"), content_type=mime_type)
    except OSError:
        raise Http404 from None


@require_safe
@never_cache
def installer(request, slug, version_id):
    if not (settings.GAMING_LOCAL_DOWNLOADS or settings.GAMING_ACCEL_MEDIA):
        raise Http404
    version = get_object_or_404(public_installers(), game__slug=slug, pk=version_id)
    path = verified_installer(version.installer_key, version.file_size, version.sha256)
    if path is None:
        raise Http404
    if settings.GAMING_ACCEL_MEDIA:
        return accelerated_file("installers", path.name, attachment=version.installer_name)
    try:
        return FileResponse(
            path.open("rb"), as_attachment=True, filename=version.installer_name,
            content_type="application/octet-stream",
        )
    except OSError:
        raise Http404 from None
