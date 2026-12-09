from pathlib import Path

from django.conf import settings


# Administrative values are identifiers for these bundled files, never paths.
COVERS = {
    "mishiro": ("Mishiro", "mishiro-hero.png", (1199, 1312)),
    "don-julio": ("Don Julio", "don-julio-poster.jpg", (1122, 1402)),
}
COVER_CHOICES = [(key, artwork[0]) for key, artwork in COVERS.items()]


def bundled_file(directory, filename):
    path = directory / filename
    if path.resolve() == path and path.is_file():
        return path
    return None


def cover_file(key):
    artwork = COVERS.get(key)
    if artwork:
        directory = Path(settings.BASE_DIR).parent / "assets"
        return bundled_file(directory, artwork[1])
    return None


def cover_variant(key, width):
    if key not in COVERS or width not in {"480", "960"}:
        return None
    return bundled_file(Path(__file__).resolve().parent / "cover_variants", f"{key}-{width}.webp")
