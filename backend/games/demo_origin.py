from ipaddress import ip_address
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator


LOCAL_DEMO_HOST = "127.0.0.2"
PRIMARY_PORTAL_DOMAIN = "novasoftsl.com"


def validate_demo_origin(origin, allowed_origins, portal_hosts):
    if not origin or origin not in allowed_origins:
        return None
    try:
        parsed = urlsplit(origin)
        port = parsed.port
        URLValidator(schemes=["http", "https"])(origin)
    except (ValueError, ValidationError):
        return None
    host = parsed.hostname
    if (
        not host or origin != f"{parsed.scheme}://{parsed.netloc}" or parsed.username is not None
        or host in {*portal_hosts, PRIMARY_PORTAL_DOMAIN} or host.endswith("." + PRIMARY_PORTAL_DOMAIN)
        or parsed.netloc != parsed.netloc.lower()
    ):
        return None
    if parsed.scheme == "http":
        return origin if host == LOCAL_DEMO_HOST and port else None
    try:
        ip_address(host)
    except ValueError:
        return origin if "." in host and not host.endswith((".localhost", ".")) else None
    return None


def approved_demo_origin():
    portal_host = getattr(settings, "GAMING_PORTAL_HOST", None)
    return validate_demo_origin(
        settings.GAMING_DEMO_ORIGIN,
        settings.GAMING_DEMO_ALLOWED_ORIGINS,
        [portal_host] if portal_host else settings.ALLOWED_HOSTS,
    )


def launch_path(key):
    return f"/demos/{key.hex}/"


def demo_url(key):
    origin = approved_demo_origin()
    return f"{origin}{launch_path(key)}" if origin and key else ""
