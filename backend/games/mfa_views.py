from base64 import b64encode
from io import BytesIO
from uuid import uuid4

import pyotp
import qrcode
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from . import mfa
from .mfa_models import AdminMFA


class FactorForm(forms.Form):
    code = forms.CharField(
        label="Código", max_length=80,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "autocapitalize": "off", "spellcheck": "false"}),
    )


class PasswordForm(forms.Form):
    password = forms.CharField(
        label="Confirma tu contraseña",
        strip=False, max_length=4096,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


def enrollment_enabled():
    return settings.GAMING_MFA_ENROLLMENT


def require_staff(request):
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path(), reverse("admin:login"))
    if not request.user.is_active or not request.user.is_staff:
        raise PermissionDenied
    return None


def screen(request, title, **context):
    response = render(request, "admin/gaming_security.html", {"title": title, **context})
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def bad_code(request, form, event):
    mfa.LOGGER.info("%s actor_id=%s", event, request.user.pk)
    form.add_error("code", "El código no es válido, caducó o ya se utilizó.")


@sensitive_variables()
def qr_image(seed, username):
    uri = pyotp.TOTP(seed, digits=6, interval=30).provisioning_uri(name=username, issuer_name="Gaming NovaSoft")
    output = BytesIO()
    qrcode.make(uri).save(output, format="PNG")
    return b64encode(output.getvalue()).decode("ascii")


@never_cache
@csrf_protect
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def challenge(request):
    from .mfa_admin import next_page

    if denied := require_staff(request):
        return denied
    device = mfa.device_for(request)
    if not device:
        return redirect("admin:index")
    assisted = not device.encrypted_seed
    recovery = assisted or request.GET.get("modo") == "recuperacion"
    target = next_page(request, request.POST.get("next") if request.method == "POST" else request.GET.get("next"))
    form = FactorForm()
    notice = ""
    if request.method == "POST":
        if limited := mfa.throttle(request):
            return limited
        form = FactorForm(request.POST)
        if form.is_valid():
            accepted = False
            try:
                with transaction.atomic():
                    fresh = AdminMFA.objects.select_for_update().get(user=request.user)
                    if fresh.generation == device.generation:
                        accepted = mfa.accept_factor(fresh, form.cleaned_data["code"], recovery)
            except mfa.MFAKeyError:
                mfa.LOGGER.error("mfa.key_unavailable actor_id=%s", request.user.pk)
                notice = "No se pudo verificar el dispositivo. Contacta al operador autorizado."
            if accepted:
                mfa.mark_verified(request, fresh)
                return redirect("admin:mfa_setup" if assisted else target)
            if not notice:
                bad_code(request, form, "mfa.factor_rejected")
        form.fields["code"].widget = forms.PasswordInput(attrs={"autocomplete": "one-time-code"})
    return screen(
        request, "Verificación de seguridad", form=form, challenge=True, recovery=recovery,
        assisted=assisted, target=target, notice=notice, logout_allowed=True,
    )


@sensitive_variables()
def confirm_device(request, pending, seed, step):
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        device = AdminMFA.objects.select_for_update().filter(user=request.user).first()
        if pending["previous"] != (str(device.generation) if device else ""):
            return None
        if device and not mfa.has_factor(request, device, mfa.STEP_UP_SECONDS):
            return None
        replacing = device is not None
        device = device or AdminMFA(user=request.user)
        device.generation = uuid4()
        device.encrypted_seed = mfa.seal(seed, request.user.pk, device.generation)
        device.last_step = step
        device.assistance_until = None
        device.save()
        codes = mfa.replace_codes(device)
        mfa.audit("mfa.device_replaced" if replacing else "mfa.enabled", request.user.pk)
    mfa.mark_verified(request, device)
    request.session.pop(mfa.PENDING_SESSION, None)
    return codes


@never_cache
@csrf_protect
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def setup(request):
    from .mfa_admin import challenge_url

    if denied := require_staff(request):
        return denied
    device = mfa.device_for(request)
    if device and not mfa.has_factor(request, device, mfa.STEP_UP_SECONDS):
        # A pending enrollment is never a substitute for the old second factor.
        return redirect(challenge_url(request, reverse("admin:mfa_setup")))
    if not device and not enrollment_enabled():
        raise PermissionDenied

    title = "Sustituir dispositivo" if device else "Configurar autenticación multifactor"
    pending = request.session.get(mfa.PENDING_SESSION)
    previous = str(device.generation) if device else ""
    seed = None
    if pending and pending.get("previous") == previous:
        try:
            seed = mfa.unseal(pending["ciphertext"], request.user.pk, pending["id"], ttl=mfa.ENROLL_SECONDS)
        except mfa.MFAKeyError:
            request.session.pop(mfa.PENDING_SESSION, None)
    if request.method == "POST":
        if limited := mfa.throttle(request):
            return limited
        if request.POST.get("action") == "confirm":
            if not seed:
                return screen(request, title, form=PasswordForm(), setup_notice="La configuración venció. Iníciala nuevamente.")
            form = FactorForm(request.POST)
            if form.is_valid():
                step = mfa.matching_step(seed, form.cleaned_data["code"])
                if step is not None:
                    try:
                        codes = confirm_device(request, pending, seed, step)
                    except mfa.MFAKeyError:
                        return screen(request, title, setup_notice="No se pudo guardar el dispositivo. Contacta al operador.")
                    if codes:
                        return screen(request, "Guarda tus códigos de recuperación", codes=codes)
                    request.session.pop(mfa.PENDING_SESSION, None)
                    return redirect("admin:mfa_setup")
                bad_code(request, form, "mfa.confirmation_rejected")
            form.fields["code"].widget = forms.PasswordInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"})
            return screen(request, title, form=form, image=qr_image(seed, request.user.get_username()), confirmation=True)
        form = PasswordForm(request.POST)
        if form.is_valid() and check_password(form.cleaned_data["password"], request.user.password):
            pending_id = str(uuid4())
            try:
                ciphertext = mfa.seal(pyotp.random_base32(), request.user.pk, pending_id)
            except mfa.MFAKeyError:
                return screen(request, title, form=PasswordForm(), setup_notice="La configuración MFA no está disponible.")
            request.session[mfa.PENDING_SESSION] = {"id": pending_id, "ciphertext": ciphertext, "previous": previous}
            return redirect("admin:mfa_setup")
        if form.is_valid():
            mfa.LOGGER.info("mfa.password_rejected actor_id=%s", request.user.pk)
            form.add_error("password", "Verifica tu contraseña.")
        return screen(request, title, form=form)
    if seed:
        return screen(request, title, form=FactorForm(), image=qr_image(seed, request.user.get_username()), confirmation=True)
    return screen(request, title, form=PasswordForm(), can_regenerate=bool(device and device.encrypted_seed))


@never_cache
@csrf_protect
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def regenerate(request):
    from .mfa_admin import challenge_url

    if denied := require_staff(request):
        return denied
    device = mfa.device_for(request)
    if not device or not device.encrypted_seed:
        raise PermissionDenied
    if not mfa.has_factor(request, device, mfa.STEP_UP_SECONDS):
        return redirect(challenge_url(request, reverse("admin:mfa_regenerate")))

    title = "Renovar códigos de recuperación"
    form = PasswordForm()
    if request.method == "POST":
        if limited := mfa.throttle(request):
            return limited
        form = PasswordForm(request.POST)
        if form.is_valid() and check_password(form.cleaned_data["password"], request.user.password):
            with transaction.atomic():
                fresh = AdminMFA.objects.select_for_update().get(user=request.user)
                if not mfa.has_factor(request, fresh, mfa.STEP_UP_SECONDS):
                    return redirect(challenge_url(request, reverse("admin:mfa_regenerate")))
                codes = mfa.replace_codes(fresh)
                mfa.audit("mfa.codes_regenerated", request.user.pk)
            return screen(request, "Guarda tus códigos de recuperación", codes=codes)
        if form.is_valid():
            mfa.LOGGER.info("mfa.password_rejected actor_id=%s", request.user.pk)
            form.add_error("password", "Verifica tu contraseña.")
    return screen(request, title, form=form, renew=True)
