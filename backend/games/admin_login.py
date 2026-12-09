import logging
import unicodedata
from datetime import timedelta
from ipaddress import ip_address, ip_network
from math import ceil

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AdminLoginBucket


def account_identity(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def ip_identity(value):
    address = ip_address(value)
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(ip_network(f"{address}/64", strict=False)) if address.version == 6 else str(address)


def bucket_key(scope, identity):
    return salted_hmac(f"games.admin_login.{scope}", identity, algorithm="sha256").hexdigest()


def client_identity(request):
    address = request.META.get("REMOTE_ADDR")
    # In production Django is reached only through the protected Gunicorn socket.
    forwarded = request.META.get("HTTP_X_GAMING_CLIENT_IP") if settings.GAMING_ADMIN_TRUST_PROXY else None
    for candidate in (forwarded, address):
        if candidate:
            try:
                return ip_identity(candidate)
            except ValueError:
                continue
    return "unknown"


def reserve(key, limit, now, window):
    bucket, _ = AdminLoginBucket.objects.select_for_update().get_or_create(
        key=key, defaults={"expires_at": now + window},
    )
    if bucket.expires_at <= now:
        bucket.expires_at = now + window
        bucket.attempts = 0
    if bucket.attempts >= limit:
        return None, bucket.expires_at
    bucket.attempts += 1
    bucket.save(update_fields=["attempts", "expires_at"])
    return (key, bucket.expires_at), None


class AdminLoginThrottle:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        reservations = getattr(request, "_admin_login_reservations", ())
        if reservations and response.status_code == 302 and request.user.is_authenticated and request.user.is_staff:
            for key, expiry in reservations:
                AdminLoginBucket.objects.filter(key=key, expires_at=expiry, attempts__gt=0).update(
                    attempts=F("attempts") - 1,
                )
        return response

    def process_view(self, request, view, args, kwargs):
        if (
            request.method != "POST" or request.resolver_match.view_name != "admin:login"
        ):
            return None
        now = timezone.now()
        window = timedelta(seconds=settings.GAMING_ADMIN_LOGIN_WINDOW)
        username = account_identity(request.POST.get("username", "")[:150])
        keys = [("ip", client_identity(request), settings.GAMING_ADMIN_LOGIN_IP_LIMIT)]
        if username:
            keys.append(("account", username, settings.GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT))
        reservations = []
        with transaction.atomic():
            for scope, identity, limit in keys:
                reservation, expiry = reserve(bucket_key(scope, identity), limit, now, window)
                if expiry:
                    logging.getLogger("gaming.security").info("admin.password_rate_limited scope=%s", scope)
                    retry = max(1, ceil((expiry - now).total_seconds()))
                    return HttpResponse(
                        "Demasiados intentos. Intenta de nuevo en unos minutos.",
                        status=429, content_type="text/plain; charset=utf-8",
                        headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
                    )
                reservations.append(reservation)
        request._admin_login_reservations = reservations
        return None
