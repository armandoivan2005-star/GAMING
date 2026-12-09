from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import AdminLoginBucket


@override_settings(
    GAMING_ADMIN_LOGIN_WINDOW=300,
    GAMING_ADMIN_LOGIN_IP_LIMIT=2,
    GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT=3,
    GAMING_ADMIN_TRUST_PROXY=False,
)
class AdminLoginLimitTests(TestCase):
    password = "testing-Django-Admin-5.2-only"

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.admin = users.create_superuser(username="admin-local", password=cls.password)
        cls.member = users.create_user(username="member-local", password=cls.password)
        cls.staff = users.create_user(username="staff-local", password=cls.password, is_staff=True)

    def setUp(self):
        self.login = reverse("admin:login")
        self.panel = reverse("admin:index")

    def attempt(self, name="admin-local", address="192.0.2.9", password="incorrecta", client=None, **headers):
        return (client or Client()).post(
            self.login, {"username": name, "password": password, "next": self.panel},
            REMOTE_ADDR=address, **headers,
        )

    def test_ip_limits_different_accounts_and_ignores_untrusted_headers(self):
        for username in ("first", "second"):
            self.assertEqual(self.attempt(username).status_code, 200)
        blocked = self.attempt("third", HTTP_X_GAMING_CLIENT_IP="192.0.2.99", HTTP_X_FORWARDED_FOR="192.0.2.8")
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)
        self.assertEqual(blocked.headers["Cache-Control"], "no-store")
        self.assertEqual(self.attempt("third", address="192.0.2.99").status_code, 200)

    def test_distributed_attempts_share_the_account_bucket(self):
        for index, username in enumerate(("Admin-Local", "admin-local", "Ａdmin-local"), 1):
            self.assertEqual(self.attempt(username, address=f"192.0.2.{index}").status_code, 200)
        self.assertEqual(self.attempt(address="192.0.2.20", password=self.password).status_code, 429)
        self.assertEqual(self.attempt("another", address="192.0.2.20").status_code, 200)

    def test_window_expires_even_if_requests_continue_and_get_stays_available(self):
        now = datetime(2026, 1, 1, tzinfo=UTC)
        with patch("games.admin_login.timezone.now", return_value=now):
            for _ in range(2):
                self.assertEqual(self.attempt().status_code, 200)
        with patch("games.admin_login.timezone.now", return_value=now + timedelta(seconds=299)):
            response = self.attempt()
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["Retry-After"], "1")
            self.assertEqual(self.client.get(self.login).status_code, 200)
        with patch("games.admin_login.timezone.now", return_value=now + timedelta(seconds=300)):
            self.assertEqual(self.attempt(password=self.password).status_code, 302)

    def test_success_does_not_spend_limit_and_existing_sessions_keep_access(self):
        client = Client()
        for _ in range(3):
            self.assertEqual(self.attempt(password=self.password, client=client).status_code, 302)
            self.assertEqual(client.get(self.panel).status_code, 200)
            client.logout()
        self.assertFalse(AdminLoginBucket.objects.filter(attempts__gt=0).exists())
        client.force_login(self.admin)
        self.attempt()
        self.attempt()
        self.assertEqual(self.attempt().status_code, 429)
        self.assertEqual(client.get(self.panel).status_code, 200)

    def test_csrf_and_permission_checks(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertEqual(self.attempt(password=self.password, client=browser).status_code, 403)
        self.assertFalse(AdminLoginBucket.objects.exists())
        login = browser.get(self.login)
        self.assertEqual(login.status_code, 200)
        token = browser.cookies["csrftoken"].value
        self.assertEqual(self.attempt(password=self.password, client=browser, HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.assertEqual(browser.get(reverse("admin:logout")).status_code, 405)
        self.assertEqual(browser.post(reverse("admin:logout")).status_code, 403)
        token = browser.cookies["csrftoken"].value
        self.assertEqual(browser.post(reverse("admin:logout"), HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertEqual(self.attempt(self.member.username, password=self.password).status_code, 200)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("admin:games_game_changelist")).status_code, 403)

    def test_console_clears_only_selected_counter_and_can_prune_expired(self):
        for index in range(1, 4):
            self.attempt(address=f"192.0.2.{index}")
        self.assertEqual(self.attempt(address="192.0.2.19").status_code, 429)
        call_command("admin_login_limits", clear_user="admin-local", stdout=StringIO())
        self.assertEqual(AdminLoginBucket.objects.count(), 4)
        self.assertEqual(self.attempt(address="192.0.2.19", password=self.password).status_code, 302)
        AdminLoginBucket.objects.update(expires_at=datetime(2026, 1, 1, tzinfo=UTC))
        call_command("admin_login_limits", prune=True, stdout=StringIO())
        self.assertFalse(AdminLoginBucket.objects.exists())

    @override_settings(GAMING_ADMIN_TRUST_PROXY=True)
    def test_proxy_addresses_group_ipv6_by_prefix(self):
        for address in ("2001:db8:1::1", "2001:db8:1::2"):
            self.assertEqual(self.attempt(HTTP_X_GAMING_CLIENT_IP=address).status_code, 200)
        self.assertEqual(self.attempt(HTTP_X_GAMING_CLIENT_IP="2001:db8:1::3").status_code, 429)
        self.assertEqual(self.attempt(HTTP_X_GAMING_CLIENT_IP="2001:db8:2::1").status_code, 200)
