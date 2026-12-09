from django.conf import settings
from django.urls import reverse
from django.utils.text import Truncator


CATALOG_DESCRIPTION = "Explora los videojuegos independientes de NovaSoft Gaming y encuentra dónde jugar."


def public_origin():
    if getattr(settings, "GAMING_ENABLE_INDEXING", False):
        return getattr(settings, "GAMING_PORTAL_ORIGIN", "")
    return ""


def page_metadata(game=None, cover=None):
    description = (game.short_description or game.description or game.name) if game else CATALOG_DESCRIPTION
    metadata = {
        "title": f"{game.name} · NovaSoft Gaming" if game else "Catálogo de videojuegos · NovaSoft Gaming",
        "description": Truncator(" ".join(description.split())).chars(160),
    }
    origin = public_origin()
    if origin:
        metadata["canonical"] = origin + (
            reverse("games:detail", args=[game.slug]) if game else reverse("games:catalog")
        )
        if cover and cover["has_cover"]:
            illustrated = cover["game"]
            metadata["image"] = origin + reverse("games:cover", args=[illustrated.slug])
            metadata["image_alt"] = illustrated.cover_alt or illustrated.name
    return metadata
