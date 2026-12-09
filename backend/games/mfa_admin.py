from urllib.parse import urlencode

from django.contrib.admin import AdminSite
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from . import mfa, mfa_views


def next_page(request, value):
    if value and url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return value
    return reverse("admin:index")


def challenge_url(request, target=None):
    url = reverse("admin:mfa_challenge")
    return f"{url}?{urlencode({'next': next_page(request, target)})}"


class GamingAdminSite(AdminSite):
    index_template = "admin/gaming_index.html"

    def has_permission(self, request):
        if not super().has_permission(request):
            return False
        device = mfa.device_for(request)
        return not device or (bool(device.encrypted_seed) and mfa.has_factor(request, device))

    def each_context(self, request):
        context = super().each_context(request)
        if context["has_permission"]:
            context["gaming_mfa_link"] = bool(mfa.device_for(request)) or mfa_views.enrollment_enabled()
        return context

    def get_urls(self):
        return [
            path("seguridad/verificar/", mfa_views.challenge, name="mfa_challenge"),
            path("seguridad/dispositivo/", mfa_views.setup, name="mfa_setup"),
            path("seguridad/recuperacion/", mfa_views.regenerate, name="mfa_regenerate"),
        ] + super().get_urls()

    def admin_view(self, view, cacheable=False):
        if view == self.logout:
            # End even a password-only session. LogoutView still requires POST and CSRF.
            return never_cache(csrf_protect(view))
        return super().admin_view(view, cacheable)

    def login(self, request, extra_context=None):
        if request.method == "GET" and super().has_permission(request):
            device = mfa.device_for(request)
            if device and not self.has_permission(request):
                if not device.encrypted_seed and mfa.has_factor(request, device):
                    return redirect("admin:mfa_setup")
                return redirect(challenge_url(request, request.GET.get("next")))

        response = super().login(request, extra_context)
        if request.method == "POST":
            if response.status_code == 302 and super().has_permission(request):
                mfa.LOGGER.info("admin.password_accepted actor_id=%s", request.user.pk)
                # Discard any request cache left by the unauthenticated login form.
                request.__dict__.pop("_gaming_mfa_device", None)
                device = mfa.device_for(request)
                if device and not self.has_permission(request):
                    return redirect(challenge_url(request, response.url))
            elif response.status_code == 200:
                mfa.LOGGER.info("admin.password_rejected")
        return response
