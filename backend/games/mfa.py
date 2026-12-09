import logging
import re
from datetime import timedelta
from math import ceil
from pathlib import Path
from secrets import token_hex, token_urlsafe

import pyotp
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.http import HttpResponse
from django.middleware.csrf import rotate_token
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from django.views.debug import SafeExceptionReporterFilter

from .admin_login import bucket_key, client_identity, reserve
from .mfa_models import AdminMFA, AdminRecoveryCode, AdminSecurityEvent


LOGGER = logging.getLogger("gaming.security")
VERIFIED_SESSION = "gaming_admin_mfa"
PENDING_SESSION = "gaming_admin_mfa_pending"
ENROLL_SECONDS = 600
STEP_UP_SECONDS = 300
RECOVERY_PATTERN = re.compile(r"([0-9a-f]{12})-[A-Za-z0-9_-]{24,64}", flags=re.ASCII)
TOTP_PATTERN = re.compile(r"[0-9]{6}", flags=re.ASCII)


class SecurityExceptionFilter(SafeExceptionReporterFilter):
    def is_active(self, request):
        return True

    def get_traceback_frame_variables(self, request, frame):
        resolver = getattr(request, "resolver_match", None)
        if resolver and resolver.view_name.startswith("admin:mfa_"):
            # Framework helpers can carry the rendered QR or codes in their context.
            return [(name, self.cleansed_substitute) for name in frame.f_locals]
        return super().get_traceback_frame_variables(request, frame)


class MFAKeyError(Exception):
    """The keyring or the encrypted seed is unavailable."""


@sensitive_variables()
def keyring():
    configured = settings.GAMING_MFA_KEYS
    path = settings.GAMING_MFA_KEY_FILE
    try:
        if not configured and path:
            location = Path(path)
            protected_roots = (settings.BASE_DIR.parent, settings.GAMING_STORAGE_ROOT, settings.STATIC_ROOT)
            if not location.is_absolute() or any(location.resolve().is_relative_to(root.resolve()) for root in protected_roots):
                raise ValueError("The keyring must be outside source, static files and media.")
            configured = location.read_text(encoding="ascii").strip()
        return MultiFernet([Fernet(value.strip().encode("ascii")) for value in configured.split(",") if value.strip()])
    except (OSError, ValueError) as error:
        raise MFAKeyError from error


@sensitive_variables()
def seal(seed, user_id, generation):
    payload = f"{user_id}:{generation}:{seed}".encode("ascii")
    return keyring().encrypt(payload).decode("ascii")


@sensitive_variables()
def unseal(ciphertext, user_id, generation, *, ttl=None):
    prefix = f"{user_id}:{generation}:"
    try:
        decoded = keyring().decrypt(ciphertext.encode("ascii"), ttl=ttl).decode("ascii")
    except (InvalidToken, ValueError) as error:
        raise MFAKeyError from error
    if not decoded.startswith(prefix):
        raise MFAKeyError
    return decoded[len(prefix):]


def security_now():
    return timezone.now()


@sensitive_variables()
def matching_step(seed, code, last_step=-1):
    if not TOTP_PATTERN.fullmatch(code):
        return None
    otp = pyotp.TOTP(seed, digits=6, interval=30)
    now = security_now()
    step = otp.timecode(now)
    # Accept the current step only and reject every previously accepted step.
    return step if step > last_step and otp.verify(code, for_time=now, valid_window=0) else None


def device_for(request):
    if not hasattr(request, "_gaming_mfa_device"):
        request._gaming_mfa_device = AdminMFA.objects.filter(user_id=request.user.pk).first()
    return request._gaming_mfa_device


def has_factor(request, device, seconds=None):
    mark = request.session.get(VERIFIED_SESSION)
    if not device or not mark or mark.get("generation") != str(device.generation):
        return False
    if not device.encrypted_seed and (
        not device.assistance_until or device.assistance_until <= security_now()
    ):
        return False
    age = int(security_now().timestamp()) - mark.get("at", 0)
    return 0 <= age <= (seconds or settings.GAMING_MFA_SESSION_SECONDS)


def mark_verified(request, device):
    request.session.cycle_key()
    rotate_token(request)
    request.session[VERIFIED_SESSION] = {
        "generation": str(device.generation),
        "at": int(security_now().timestamp()),
    }


def audit(event, user_id, reference=""):
    AdminSecurityEvent.objects.create(actor_id=user_id, event=event, reference=reference)


def throttle(request):
    now = security_now()
    window = timedelta(seconds=settings.GAMING_ADMIN_LOGIN_WINDOW)
    with transaction.atomic():
        for scope, identity, limit in (
            ("mfa_ip", client_identity(request), settings.GAMING_MFA_IP_LIMIT),
            ("mfa_user", str(request.user.pk), settings.GAMING_MFA_USER_LIMIT),
        ):
            _, expiry = reserve(bucket_key(scope, identity), limit, now, window)
            if expiry:
                LOGGER.info("mfa.rate_limited actor_id=%s scope=%s", request.user.pk, scope)
                retry = max(1, ceil((expiry - now).total_seconds()))
                return HttpResponse(
                    "Demasiados intentos. Espera antes de volver a intentarlo.",
                    status=429, content_type="text/plain; charset=utf-8",
                    headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
                )
    return None


@sensitive_variables()
def recovery_entry(device, code):
    match = RECOVERY_PATTERN.fullmatch(code)
    if not match:
        raise ValueError("Formato de recuperación inválido.")
    return AdminRecoveryCode(device=device, selector=match[1], digest=make_password(code))


@sensitive_variables()
def replace_codes(device):
    codes = [f"{token_hex(6)}-{token_urlsafe(18)}" for _ in range(8)]
    device.codes.all().delete()
    AdminRecoveryCode.objects.bulk_create([recovery_entry(device, code) for code in codes])
    return codes


@sensitive_variables()
def accept_factor(device, code, using_recovery):
    # Caller holds a row lock on the device through consumption and audit.
    if using_recovery:
        if not device.encrypted_seed and (
            not device.assistance_until or device.assistance_until <= security_now()
        ):
            return False
        match = RECOVERY_PATTERN.fullmatch(code)
        item = device.codes.filter(selector=match[1]).first() if match else None
        if not item or not check_password(code, item.digest):
            return False
        item.delete()
        audit("mfa.recovery_used", device.user_id)
        return True
    if not device.encrypted_seed:
        return False
    seed = unseal(device.encrypted_seed, device.user_id, device.generation)
    step = matching_step(seed, code, device.last_step)
    if step is None:
        return False
    device.last_step = step
    device.save(update_fields=["last_step"])
    audit("mfa.verified", device.user_id)
    return True
