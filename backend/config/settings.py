import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
if os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings_production":
    load_dotenv(BASE_DIR / ".env", override=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("Configura DJANGO_SECRET_KEY en backend/.env o en el entorno.")

debug = os.getenv("DJANGO_DEBUG", "false").strip().lower()
if debug not in {"true", "false"}:
    raise ImproperlyConfigured("DJANGO_DEBUG debe ser true o false.")
DEBUG = debug == "true"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",")
    if host.strip()
]
if not ALLOWED_HOSTS or not set(ALLOWED_HOSTS) <= {"127.0.0.1", "localhost", "[::1]"}:
    raise ImproperlyConfigured("Esta configuración solo permite hosts de bucle local.")

db_host = os.getenv("GAMING_DB_HOST", "127.0.0.1").strip()
db_user = os.getenv("GAMING_DB_USER", "gaming_dev_user").strip()
db_name = os.getenv("GAMING_DB_NAME", "gaming_dev").strip()
try:
    db_port = int(os.getenv("GAMING_DB_PORT", "5432"))
except ValueError:
    raise ImproperlyConfigured("GAMING_DB_PORT debe ser un número de puerto.") from None

if db_host not in {"127.0.0.1", "::1"}:
    raise ImproperlyConfigured("GAMING_DB_HOST debe ser 127.0.0.1 o ::1 en esta fase.")
if not db_user or db_user.casefold() == "postgres":
    raise ImproperlyConfigured("Configura un usuario PostgreSQL dedicado a la aplicación.")
if not db_name or not 1 <= db_port <= 65535:
    raise ImproperlyConfigured("Configura un nombre de base y un puerto PostgreSQL válidos.")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": db_name,
        "USER": db_user,
        "PASSWORD": os.getenv("GAMING_DB_PASSWORD", ""),
        "HOST": db_host,
        "PORT": db_port,
        "OPTIONS": {"connect_timeout": 5},
    }
}

INSTALLED_APPS = [
    "games.apps.GamesConfig",
    "games.mfa_apps.GamingAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "games.admin_login.AdminLoginThrottle",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
    "games.staticfiles.OriginalPortalFinder",
]


def upload_limit(key, default):
    try:
        value = int(os.getenv(key, str(default)))
    except ValueError:
        value = 0
    if value <= 0:
        raise ImproperlyConfigured(f"{key} debe ser un entero positivo.")
    return value


GAMING_STORAGE_ROOT = Path(os.getenv(
    "GAMING_STORAGE_ROOT", str(Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "GamingNovaSoft" / "storage"),
))
GAMING_COVER_MAX_BYTES = upload_limit("GAMING_COVER_MAX_BYTES", 8 * 1024 * 1024)
GAMING_COVER_MAX_PIXELS = upload_limit("GAMING_COVER_MAX_PIXELS", 16_000_000)
GAMING_INSTALLER_MAX_BYTES = upload_limit("GAMING_INSTALLER_MAX_BYTES", 512 * 1024 * 1024)
GAMING_DEMO_ORIGIN = os.getenv("GAMING_DEMO_ORIGIN", "http://127.0.0.2:8001").strip()
GAMING_DEMO_ALLOWED_ORIGINS = tuple(
    origin.strip() for origin in os.getenv("GAMING_DEMO_ALLOWED_ORIGINS", "http://127.0.0.2:8001").split(",")
    if origin.strip()
)
GAMING_DEMO_MAX_ZIP_BYTES = upload_limit("GAMING_DEMO_MAX_ZIP_BYTES", 256 * 1024 * 1024)
GAMING_DEMO_MAX_EXPANDED_BYTES = upload_limit("GAMING_DEMO_MAX_EXPANDED_BYTES", 768 * 1024 * 1024)
GAMING_DEMO_MAX_ENTRY_BYTES = upload_limit("GAMING_DEMO_MAX_ENTRY_BYTES", 512 * 1024 * 1024)
GAMING_DEMO_MAX_FILES = upload_limit("GAMING_DEMO_MAX_FILES", 2000)
GAMING_DEMO_MAX_DEPTH = upload_limit("GAMING_DEMO_MAX_DEPTH", 12)
GAMING_DEMO_MAX_RATIO = upload_limit("GAMING_DEMO_MAX_RATIO", 200)
GAMING_ADMIN_LOGIN_WINDOW = upload_limit("GAMING_ADMIN_LOGIN_WINDOW", 300)
GAMING_ADMIN_LOGIN_IP_LIMIT = upload_limit("GAMING_ADMIN_LOGIN_IP_LIMIT", 12)
GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT = upload_limit("GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT", 24)
GAMING_ADMIN_TRUST_PROXY = False
GAMING_MFA_ENROLLMENT = os.getenv("GAMING_MFA_ENROLLMENT", "true").strip().lower() == "true"
GAMING_MFA_KEYS = os.getenv("GAMING_MFA_KEYS", "")
GAMING_MFA_KEY_FILE = os.getenv(
    "GAMING_MFA_KEY_FILE",
    str(Path(os.environ["LOCALAPPDATA"]) / "GamingNovaSoft" / "mfa" / "keyring")
    if os.name == "nt" and "LOCALAPPDATA" in os.environ else "",
)
GAMING_MFA_IP_LIMIT = upload_limit("GAMING_MFA_IP_LIMIT", 20)
GAMING_MFA_USER_LIMIT = upload_limit("GAMING_MFA_USER_LIMIT", 8)
GAMING_MFA_SESSION_SECONDS = upload_limit("GAMING_MFA_SESSION_SECONDS", 8 * 60 * 60)
DEFAULT_EXCEPTION_REPORTER_FILTER = "games.mfa.SecurityExceptionFilter"
GAMING_LOCAL_DOWNLOADS = DEBUG
GAMING_ACCEL_MEDIA = False
FILE_UPLOAD_HANDLERS = ["games.upload_handlers.BoundedDiskUploadHandler"]
DATA_UPLOAD_MAX_NUMBER_FILES = 1
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "gaming.security": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
