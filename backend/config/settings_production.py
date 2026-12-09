"""Opt-in configuration for a TLS-terminating Nginx and a local Gunicorn socket."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from games.demo_origin import validate_demo_origin


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Falta la variable de producción {name}.")
    return value


# Require explicit credentials and storage instead of falling back to development.
for name in ("DJANGO_SECRET_KEY", "GAMING_DB_NAME", "GAMING_DB_USER", "GAMING_DB_PASSWORD", "GAMING_DB_HOST", "GAMING_DB_PORT"):
    required(name)

from .settings import *  # noqa: E402,F401,F403


GAMING_PORTAL_HOST = required("GAMING_PORTAL_HOST")
if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+novasoftsl\.com", GAMING_PORTAL_HOST):
    raise ImproperlyConfigured("GAMING_PORTAL_HOST debe ser un nombre DNS autorizado de NovaSoft.")
GAMING_PORTAL_ORIGIN = f"https://{GAMING_PORTAL_HOST}"
GAMING_ENABLE_INDEXING = (
    GAMING_PORTAL_HOST == "gaming.novasoftsl.com"
    and os.environ.get("GAMING_ENABLE_INDEXING", "").strip().lower() == "true"
)

DEBUG = False
ALLOWED_HOSTS = [GAMING_PORTAL_HOST]
GAMING_DEMO_ORIGIN = os.environ.get("GAMING_DEMO_ORIGIN", "").strip()
if GAMING_DEMO_ORIGIN:
    origin = validate_demo_origin(GAMING_DEMO_ORIGIN, GAMING_DEMO_ALLOWED_ORIGINS, ALLOWED_HOSTS)
    if not origin or not origin.startswith("https://") or urlsplit(origin).port is not None:
        raise ImproperlyConfigured("Configura un origen HTTPS independiente para demos, sin puerto explícito.")
    ALLOWED_HOSTS.append(urlsplit(origin).hostname)

GAMING_STORAGE_ROOT = Path(required("GAMING_STORAGE_ROOT"))
STATIC_ROOT = Path(required("GAMING_STATIC_ROOT"))
for location in (GAMING_STORAGE_ROOT, STATIC_ROOT):
    if not location.is_absolute() or location.resolve().is_relative_to(BASE_DIR.parent):
        raise ImproperlyConfigured("Los recursos de producción necesitan rutas absolutas fuera del código.")
if (
    STATIC_ROOT.resolve().is_relative_to(GAMING_STORAGE_ROOT.resolve())
    or GAMING_STORAGE_ROOT.resolve().is_relative_to(STATIC_ROOT.resolve())
):
    raise ImproperlyConfigured("Separa los recursos estáticos de los archivos administrados.")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 300
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
GAMING_LOCAL_DOWNLOADS = False
GAMING_ACCEL_MEDIA = True
GAMING_ADMIN_TRUST_PROXY = True
GAMING_MFA_ENROLLMENT = os.getenv("GAMING_MFA_ENROLLMENT", "false").strip().lower() == "true"
GAMING_MFA_KEY_FILE = os.getenv("GAMING_MFA_KEY_FILE", "")
MIDDLEWARE = [MIDDLEWARE[0], "games.demo_delivery.DemoHostMiddleware", *MIDDLEWARE[1:]]
