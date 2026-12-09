from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pyotp
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import mfa
from .mfa_models import AdminMFA, AdminRecoveryCode, AdminSecurityEvent


TEST_KEY = Fernet.generate_key().decode("ascii")
TEST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(
    GAMING_MFA_KEYS=TEST_KEY, GAMING_MFA_ENROLLMENT=True, GAMING_MFA_IP_LIMIT=100,
    GAMING_MFA_USER_LIMIT=100, PASSWORD_HASHERS=TEST_HASHERS,
)
class AdminMFATests(TestCase):
    password = "test-only-Gaming-Admin-42"

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.admin = users.create_superuser(username="mfa-pilot", password=cls.password)
        cls.member = users.create_user(username="member", password=cls.password)

    def setUp(self):
        self.panel = reverse("admin:index")
        self.setup_url = reverse("admin:mfa_setup")
        self.challenge_url = reverse("admin:mfa_challenge")
        self.recovery_url = self.challenge_url + "?modo=recuperacion"
        self.login_url = reverse("admin:login")
        self.logout_url = reverse("admin:logout")
        self.renew_url = reverse("admin:mfa_regenerate")
        self.games_url = reverse("admin:games_game_changelist")
        self.now = timezone.now().replace(second=0, microsecond=0) - timedelta(minutes=2)

    def password_login(self, client):
        return client.post(self.login_url, {"username": self.admin.username, "password": self.password, "next": self.panel})

    def enrollment(self, client):
        start = client.post(self.setup_url, {"password": self.password})
        self.assertRedirects(start, self.setup_url)
        pending = client.session[mfa.PENDING_SESSION]
        seed = mfa.unseal(pending["ciphertext"], self.admin.pk, pending["id"])
        return seed

    def confirm(self, client, seed, time=None):
        now = time or self.now
        otp = pyotp.TOTP(seed)
        with patch("games.mfa.security_now", return_value=now):
            response = client.post(self.setup_url, {"action": "confirm", "code": otp.at(now)})
        self.assertEqual(response.status_code, 200)
        return response

    def provision(self):
        self.client.force_login(self.admin)
        seed = self.enrollment(self.client)
        response = self.confirm(self.client, seed)
        return seed, response.context["codes"]

    def assert_gate(self, client, path):
        redirect = client.get(path)
        self.assertEqual(redirect.status_code, 302)
        self.assertIn(self.login_url, redirect.url)
        response = client.get(redirect.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(self.challenge_url, response.url)

    def test_registration_is_private_pending_and_clears_password_only_sessions(self):
        before = Client()
        before.force_login(self.admin)
        self.client.force_login(self.admin)
        seed = self.enrollment(self.client)
        self.assertFalse(AdminMFA.objects.exists())
        self.assertNotContains(Client().get(self.setup_url), "data:image", status_code=302)
        qr = self.client.get(self.setup_url)
        self.assertContains(qr, "data:image/png;base64,")
        self.assertIn("no-store", qr.headers["Cache-Control"])
        self.assertEqual(qr.headers["Referrer-Policy"], "same-origin")
        self.assertNotContains(qr, seed)
        self.assertNotIn(seed, str(self.client.session.items()))
        old_session = self.client.session.session_key
        response = self.confirm(self.client, seed)
        self.assertNotEqual(self.client.session.session_key, old_session)
        device = AdminMFA.objects.get(user=self.admin)
        self.assertNotIn(seed, device.encrypted_seed)
        self.assertEqual(mfa.unseal(device.encrypted_seed, self.admin.pk, device.generation), seed)
        with self.assertRaises(mfa.MFAKeyError):
            mfa.unseal(device.encrypted_seed, self.member.pk, device.generation)
        self.assertEqual(len(response.context["codes"]), 8)
        self.assertNotIn(mfa.PENDING_SESSION, self.client.session)
        self.assert_gate(before, self.games_url)

    def test_wrong_confirmation_does_not_enable_device_or_reflect_code(self):
        self.client.force_login(self.admin)
        seed = self.enrollment(self.client)
        good = pyotp.TOTP(seed).at(self.now)
        wrong = str((int(good) + 1) % 10**6).zfill(6)
        with patch("games.mfa.security_now", return_value=self.now):
            result = self.client.post(self.setup_url, {"action": "confirm", "code": wrong})
        self.assertContains(result, "El código no es válido")
        self.assertNotContains(result, f'value="{wrong}"')
        self.assertFalse(AdminMFA.objects.exists())

    def test_totp_fresh_only_and_replay_denied_in_other_browser(self):
        seed, _ = self.provision()
        otp = pyotp.TOTP(seed)
        another = Client()
        login = self.password_login(another)
        self.assertIn(self.challenge_url, login.url)
        session_before = another.session.session_key
        now = self.now + timedelta(seconds=60)
        expired = otp.at(now - timedelta(seconds=30))
        with patch("games.mfa.security_now", return_value=now):
            self.assertContains(another.post(self.challenge_url, {"code": expired}), "caducó")
            self.assertEqual(another.post(self.challenge_url, {"code": otp.at(now)}).status_code, 302)
            self.assertEqual(another.get(self.games_url).status_code, 200)
            third = Client()
            self.password_login(third)
            self.assertContains(third.post(self.challenge_url, {"code": otp.at(now)}), "ya se utilizó")
        self.assertNotEqual(another.session.session_key, session_before)

    def test_recovery_codes_hash_once_and_regeneration_retires_old_set(self):
        _, codes = self.provision()
        entries = list(AdminRecoveryCode.objects.values_list("digest", flat=True))
        self.assertTrue(all(code not in entries for code in codes))
        first, other = Client(), Client()
        self.password_login(first)
        self.password_login(other)
        used = first.post(self.recovery_url, {"code": codes[0]})
        self.assertEqual(used.url, self.panel)
        self.assertContains(other.post(self.recovery_url, {"code": codes[0]}), "ya se utilizó")
        self.assertEqual(AdminRecoveryCode.objects.count(), 7)
        self.assertEqual(AdminSecurityEvent.objects.filter(event="mfa.recovery_used").count(), 1)
        self.assertContains(first.post(self.renew_url, {"password": "incorrecta"}), "Verifica")
        renewed = first.post(self.renew_url, {"password": self.password})
        self.assertEqual(len(renewed.context["codes"]), 8)
        self.assertContains(other.post(self.recovery_url, {"code": codes[1]}), "ya se utilizó")

    def test_replacement_requires_recent_factor_and_revokes_other_sessions(self):
        _, codes = self.provision()
        peer = Client()
        self.password_login(peer)
        self.assertEqual(peer.post(self.recovery_url, {"code": codes[0]}).status_code, 302)
        secret = self.enrollment(peer)
        now = timezone.now()
        self.confirm(peer, secret, now)
        self.assert_gate(self.client, self.games_url)
        self.assertNotEqual(AdminMFA.objects.get().last_step, -1)
        self.assertTrue(AdminSecurityEvent.objects.filter(event="mfa.device_replaced").exists())
        with patch("games.mfa.security_now", return_value=now + timedelta(seconds=301)):
            self.assertIn(self.challenge_url, peer.get(self.setup_url).url)

    def test_non_staff_and_csrf(self):
        self.provision()
        member = Client()
        member.force_login(self.member)
        self.assertEqual(member.get(self.setup_url).status_code, 403)
        self.assertEqual(member.get(self.challenge_url).status_code, 403)
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        self.assertEqual(browser.post(self.challenge_url, {"code": "123456"}).status_code, 403)
        self.assertEqual(browser.post(self.setup_url, {"password": self.password}).status_code, 403)
        self.assertEqual(browser.get(self.logout_url).status_code, 405)
        self.assertEqual(browser.post(self.logout_url).status_code, 403)
        browser.get(self.challenge_url)
        csrf = browser.cookies["csrftoken"].value
        self.assertEqual(browser.post(self.logout_url, HTTP_X_CSRFTOKEN=csrf).status_code, 200)
        self.assertNotIn("_auth_user_id", browser.session)

    @override_settings(GAMING_MFA_USER_LIMIT=2)
    def test_rate_limit_spans_totp_recovery_and_different_addresses(self):
        seed, _ = self.provision()
        browser = Client()
        self.password_login(browser)
        now = self.now + timedelta(seconds=30)
        invalid = str((int(pyotp.TOTP(seed).at(now)) + 1) % 10**6).zfill(6)
        later = timezone.now() + timedelta(seconds=301)
        with patch("games.mfa.security_now", return_value=later):
            self.assertEqual(browser.post(self.challenge_url, {"code": invalid}, REMOTE_ADDR="192.0.2.3").status_code, 200)
            self.assertEqual(browser.post(self.recovery_url, {"code": "invalid"}, REMOTE_ADDR="192.0.2.4").status_code, 200)
            blocked = browser.post(self.challenge_url, {"code": invalid}, REMOTE_ADDR="192.0.2.5")
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)
        with patch("games.mfa.security_now", return_value=later + timedelta(seconds=300)):
            self.assertEqual(browser.post(self.challenge_url, {"code": invalid}).status_code, 200)

    def test_assisted_recovery_restricts_access_until_new_device_confirmed(self):
        _, original = self.provision()
        from secrets import token_hex, token_urlsafe
        provisional = f"{token_hex(6)}-{token_urlsafe(18)}"
        output = StringIO()
        with patch("games.management.commands.admin_mfa_recover.getpass", side_effect=[provisional, provisional]):
            call_command(
                "admin_mfa_recover", user=self.admin.username, reference="TEST-42", identity_verified=True, stdout=output,
            )
        self.assertNotIn(provisional, output.getvalue())
        self.assert_gate(self.client, self.games_url)
        browser = Client()
        self.password_login(browser)
        self.assertContains(browser.post(self.recovery_url, {"code": original[0]}), "ya se utilizó")
        self.assertEqual(browser.post(self.recovery_url, {"code": provisional}).url, self.setup_url)
        self.assert_gate_after_recovery(browser)
        secret = self.enrollment(browser)
        now = timezone.now()
        self.confirm(browser, secret, now)
        self.assertEqual(browser.get(self.panel).status_code, 200)
        self.assertTrue(AdminSecurityEvent.objects.filter(event="mfa.assisted_recovery", reference="TEST-42").exists())
        audit_text = str(list(AdminSecurityEvent.objects.values_list("event", "reference")))
        self.assertNotIn(provisional, audit_text)

    def assert_gate_after_recovery(self, client):
        redirect = client.get(self.games_url)
        self.assertEqual(redirect.status_code, 302)
        self.assertEqual(client.get(redirect.url).url, self.setup_url)

    @override_settings(GAMING_MFA_ENROLLMENT=False)
    def test_disabled_enrollment_leaves_the_unenrolled_account_usable(self):
        self.assertEqual(self.password_login(self.client).url, self.panel)
        self.assertEqual(self.client.get(self.panel).status_code, 200)
        self.assertEqual(self.client.get(self.setup_url).status_code, 403)

    @override_settings(GAMING_ADMIN_LOGIN_IP_LIMIT=2)
    def test_password_only_session_cannot_bypass_password_limit(self):
        self.provision()
        browser = Client()
        self.password_login(browser)
        for username in ("otra-cuenta-1", "otra-cuenta-2"):
            self.assertEqual(browser.post(self.login_url, {"username": username, "password": "invalid"}).status_code, 200)
        blocked = browser.post(self.login_url, {"username": "otra-cuenta-3", "password": "invalid"})
        self.assertEqual(blocked.status_code, 429)

    @override_settings(GAMING_MFA_SESSION_SECONDS=60)
    def test_stale_verified_session_requires_factor_for_get_and_post(self):
        self.provision()
        with patch("games.mfa.security_now", return_value=self.now + timedelta(seconds=61)):
            self.assert_gate(self.client, self.games_url)
            result = self.client.post(reverse("admin:games_game_add"), {"name": "Intento de prueba"})
            self.assertEqual(result.status_code, 302)
            self.assertIn(self.login_url, result.url)

    def test_totp_known_vector_with_six_digits(self):
        from base64 import b32encode
        from datetime import UTC, datetime

        seed = b32encode(b"12345678901234567890").decode("ascii")
        with patch("games.mfa.security_now", return_value=datetime.fromtimestamp(59, UTC)):
            self.assertEqual(mfa.matching_step(seed, "287082"), 1)
            self.assertIsNone(mfa.matching_step(seed, "287082", last_step=1))

    @override_settings(DEBUG=True)
    def test_debug_error_does_not_include_provisioning_material(self):
        self.client.force_login(self.admin)
        seed = self.enrollment(self.client)
        self.client.raise_request_exception = False
        with patch("games.mfa_views.qrcode.make", side_effect=RuntimeError("QR unavailable")):
            response = self.client.get(self.setup_url)
        self.assertEqual(response.status_code, 500)
        self.assertNotContains(response, seed, status_code=500)

    def test_catalog_header_offers_login_until_mfa_is_verified(self):
        _, codes = self.provision()
        browser = Client()
        password_response = self.password_login(browser)
        self.assertIn(self.challenge_url, password_response.url)
        catalog = reverse("games:catalog")
        login_link = f'<a class="header-admin-link" href="{self.login_url}">Iniciar sesión</a>'
        panel_link = f'<a class="header-admin-link" href="{self.panel}">Panel de administración</a>'

        response = browser.get(catalog)
        self.assertContains(response, login_link, count=1, html=True)
        self.assertNotContains(response, panel_link, html=True)
        self.assertIn(self.challenge_url, browser.get(self.login_url).url)
        self.assert_gate(browser, self.games_url)

        self.assertRedirects(browser.post(self.recovery_url, {"code": codes[0]}), self.panel)
        response = browser.get(catalog)
        self.assertContains(response, panel_link, count=1, html=True)
        self.assertNotContains(response, login_link, html=True)
        self.assertIn("Cookie", response.headers["Vary"])

    def test_existing_device_never_falls_back_when_key_unavailable(self):
        seed, _ = self.provision()
        another = Client()
        self.password_login(another)
        now = self.now + timedelta(seconds=30)
        with override_settings(GAMING_MFA_KEYS="", GAMING_MFA_KEY_FILE=""), patch("games.mfa.security_now", return_value=now):
            self.assertContains(another.post(self.challenge_url, {"code": pyotp.TOTP(seed).at(now)}), "No se pudo")
            self.assert_gate(another, self.games_url)


@override_settings(GAMING_MFA_KEYS=TEST_KEY, PASSWORD_HASHERS=TEST_HASHERS)
class RecoveryConcurrencyTests(TransactionTestCase):
    def test_recovery_code_is_consumed_once_by_concurrent_transactions(self):
        user = get_user_model().objects.create_user(username="race-pilot", is_staff=True)
        device = AdminMFA(user=user)
        device.encrypted_seed = mfa.seal(pyotp.random_base32(), user.pk, device.generation)
        device.save()
        with transaction.atomic():
            code = mfa.replace_codes(device)[0]

        def consume():
            close_old_connections()
            try:
                with transaction.atomic():
                    fresh = AdminMFA.objects.select_for_update().get(pk=device.pk)
                    return mfa.accept_factor(fresh, code, True)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: consume(), range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(AdminSecurityEvent.objects.filter(event="mfa.recovery_used").count(), 1)
