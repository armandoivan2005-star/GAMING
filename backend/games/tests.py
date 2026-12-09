from io import StringIO
from secrets import token_urlsafe
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ChannelStatus, ChannelType, DistributionChannel, Game, GameVersion, Platform, PublicationStatus


class CatalogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(name="MISHIRO", slug="mishiro")
        cls.windows = Platform.objects.create(name="Windows", code="windows")
        cls.android = Platform.objects.create(name="Android", code="android")

    def test_game_starts_as_draft_and_can_be_published(self):
        self.assertEqual(self.game.status, PublicationStatus.DRAFT)
        self.assertIsNone(self.game.published_at)
        self.game.status = PublicationStatus.PUBLISHED
        with self.assertRaises(ValidationError) as error:
            self.game.full_clean()
        self.assertIn("published_at", error.exception.message_dict)
        self.game.published_at = timezone.now()
        self.game.full_clean()
        self.game.save()
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, PublicationStatus.PUBLISHED)

    def test_slug_has_database_uniqueness_and_format_validation(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Game.objects.create(name="Duplicado", slug=self.game.slug)
        with self.assertRaises(ValidationError) as error:
            Game(name="Slug inválido", slug="Mishiro_Game").full_clean()
        self.assertIn("slug", error.exception.message_dict)

    def test_invalid_status_cannot_be_saved(self):
        with self.assertRaises(ValidationError) as error:
            Game(name="Invalido", slug="invalido", status="unknown").full_clean()
        self.assertIn("status", error.exception.message_dict)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Game.objects.create(name="Invalido", slug="invalido", status="unknown")

    def test_platform_code_is_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Platform.objects.create(name="Otro Windows", code="windows")

    def test_game_has_independent_distribution_channels(self):
        direct = DistributionChannel.objects.create(
            game=self.game, platform=self.windows, kind=ChannelType.DIRECT
        )
        store = DistributionChannel(
            game=self.game,
            platform=self.android,
            kind=ChannelType.STORE,
            status=ChannelStatus.AVAILABLE,
            external_url="https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego",
        )
        store.full_clean()
        store.save()
        self.assertCountEqual(self.game.channels.all(), [direct, store])
        self.assertEqual(self.game.status, PublicationStatus.DRAFT)
        self.assertEqual(direct.status, ChannelStatus.UPCOMING)
        with self.assertRaises(ProtectedError):
            self.windows.delete()

    def test_same_platform_can_have_different_channel_types(self):
        DistributionChannel.objects.create(game=self.game, platform=self.windows, kind=ChannelType.DIRECT)
        DistributionChannel.objects.create(game=self.game, platform=self.windows, kind=ChannelType.STORE)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DistributionChannel.objects.create(game=self.game, platform=self.windows, kind=ChannelType.DIRECT)

    def test_invalid_channel_choices_are_rejected_by_database(self):
        for kind, status in [("unknown", ChannelStatus.UPCOMING), (ChannelType.STORE, "unknown")]:
            with self.subTest(kind=kind, status=status), self.assertRaises(IntegrityError), transaction.atomic():
                DistributionChannel.objects.create(
                    game=self.game, platform=self.windows, kind=kind, status=status
                )

    def test_available_store_requires_an_https_url_without_credentials(self):
        store = DistributionChannel(
            game=self.game, platform=self.android, kind=ChannelType.STORE, status=ChannelStatus.AVAILABLE
        )
        for value in ("", "http://example.org", "https://username:password@example.org", "https://["):
            with self.subTest(value=value), self.assertRaises(ValidationError) as error:
                store.external_url = value
                store.full_clean()
            self.assertIn("external_url", error.exception.message_dict)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DistributionChannel.objects.create(
                game=self.game, platform=self.android, kind=ChannelType.STORE, status=ChannelStatus.AVAILABLE
            )

    def test_can_save_multiple_versions_and_reuse_numbers_on_another_platform(self):
        GameVersion.objects.create(game=self.game, platform=self.windows, version="1.0")
        GameVersion.objects.create(game=self.game, platform=self.windows, version="1.1")
        GameVersion.objects.create(game=self.game, platform=self.android, version="1.0")
        self.assertEqual(self.game.versions.count(), 3)
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameVersion.objects.create(game=self.game, platform=self.windows, version="1.0")

    def test_version_validates_optional_hash_and_size(self):
        version = GameVersion(game=self.game, platform=self.windows, version="test", file_size=0, sha256="short")
        with self.assertRaises(ValidationError) as error:
            version.full_clean()
        self.assertIn("file_size", error.exception.message_dict)
        self.assertIn("sha256", error.exception.message_dict)
        version.file_size = 1024
        version.sha256 = "a" * 64
        version.full_clean()
        version.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameVersion.objects.create(game=self.game, platform=self.windows, version="bad-date", status="published")

    def test_seed_is_explicit_idempotent_and_preserves_edits(self):
        self.assertFalse(Game.objects.filter(slug="don-julio").exists())
        call_command("seed_games", stdout=StringIO())
        call_command("seed_games", stdout=StringIO())
        self.assertEqual(Game.objects.count(), 2)
        self.assertEqual(Platform.objects.count(), 3)
        self.assertEqual(DistributionChannel.objects.count(), 4)
        self.assertTrue(Game.objects.filter(slug="mishiro", name="MISHIRO").exists())
        self.assertFalse(Game.objects.exclude(status=PublicationStatus.DRAFT).exists())
        self.assertFalse(GameVersion.objects.exists())
        self.assertEqual(
            DistributionChannel.objects.get(game__slug="don-julio").status, ChannelStatus.UPCOMING
        )


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = token_urlsafe(32)
        User = get_user_model()
        cls.admin_user = User.objects.create_superuser(username="admin-test", password=cls.password)
        cls.visitor = User.objects.create_user(username="visitor-test", password=cls.password)
        cls.staff = User.objects.create_user(username="staff-test", password=cls.password, is_staff=True)
        cls.game = Game.objects.create(name="MISHIRO", slug="mishiro")

    def test_catalog_header_hides_admin_links_without_staff_access(self):
        login = reverse("admin:login")
        panel = reverse("admin:index")
        catalog = reverse("games:catalog")
        response = self.client.get(catalog)
        self.assertContains(response, f'href="{catalog}" aria-label="Inicio de NovaSoft Gaming"')
        self.assertNotContains(response, "<nav")
        self.assertNotContains(response, f'href="{login}"')
        self.assertNotContains(response, f'href="{panel}"')
        self.assertEqual(self.client.get(login).status_code, 200)

        self.client.force_login(self.visitor)
        response = self.client.get(catalog)
        self.assertNotContains(response, f'href="{login}"')
        self.assertNotContains(response, f'href="{panel}"')
        self.assertRedirects(self.client.get(panel), f"{login}?next={panel}")

    def test_catalog_header_links_to_panel_for_authenticated_staff(self):
        self.client.force_login(self.admin_user)
        panel = reverse("admin:index")
        response = self.client.get(reverse("games:catalog"))
        self.assertContains(
            response, f'<a class="header-admin-link" href="{panel}">Panel de administración</a>', html=True,
        )
        self.assertEqual(self.client.get(panel).status_code, 200)

    def test_anonymous_and_nonstaff_are_redirected(self):
        models_page = reverse("admin:games_game_changelist")
        login_page = reverse("admin:login") + "?next=" + models_page
        self.assertRedirects(self.client.get(models_page), login_page)
        self.client.force_login(self.visitor)
        self.assertRedirects(self.client.get(models_page), login_page)

    def test_admin_login_requires_csrf_and_can_log_out(self):
        client = Client(enforce_csrf_checks=True)
        login = reverse("admin:login")
        credentials = {"username": self.admin_user.username, "password": self.password}
        self.assertEqual(client.get(login).status_code, 200)
        self.assertEqual(client.post(login, credentials).status_code, 403)
        csrf = client.cookies["csrftoken"].value
        self.assertEqual(client.post(login, {**credentials, "csrfmiddlewaretoken": csrf}).status_code, 302)
        self.assertEqual(client.get(reverse("admin:index")).status_code, 200)
        csrf = client.cookies["csrftoken"].value
        client.post(reverse("admin:logout"), {"csrfmiddlewaretoken": csrf})
        self.assertEqual(client.get(reverse("admin:index")).status_code, 302)

    def test_permissions_limit_staff_to_authorized_models_and_actions(self):
        self.client.force_login(self.staff)
        listing = reverse("admin:games_game_changelist")
        self.assertEqual(self.client.get(listing).status_code, 403)
        self.staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="games", codename="view_game")
        )
        self.assertEqual(self.client.get(listing).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:games_game_add")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("admin:games_game_change", args=[self.game.pk]), {}).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("admin:games_game_delete", args=[self.game.pk])).status_code, 403
        )

    def test_superuser_can_create_edit_and_list_models(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse("admin:games_game_add"),
            {"name": "Tercer juego", "slug": "tercer-juego", "status": PublicationStatus.DRAFT, "_save": "1"},
        )
        self.assertEqual(response.status_code, 302)
        game = Game.objects.get(slug="tercer-juego")
        response = self.client.post(
            reverse("admin:games_game_change", args=[game.pk]),
            {"name": "Título editado", "slug": game.slug, "status": PublicationStatus.ARCHIVED, "_save": "1"},
        )
        self.assertEqual(response.status_code, 302)
        game.refresh_from_db()
        self.assertEqual(game.name, "Título editado")
        self.assertEqual(game.status, PublicationStatus.ARCHIVED)
        for name in ("game", "platform", "distributionchannel", "gameversion"):
            self.assertEqual(self.client.get(reverse(f"admin:games_{name}_changelist")).status_code, 200)

    def test_development_server_rejects_non_loopback_binding(self):
        self.assertEqual(get_commands()["runserver"], "games")
        with patch("games.management.commands.runserver.StaticRunserver.run") as server:
            with self.assertRaisesMessage(CommandError, "solo puede escuchar en localhost"):
                call_command("runserver", "0.0.0.0:8000", use_reloader=False)
            server.assert_not_called()
            call_command("runserver", "127.0.0.1:8000", use_reloader=False)
            server.assert_called_once()

    def test_admin_search_and_status_filter(self):
        archived = Game.objects.create(
            name="MISHIRO archivado", slug="mishiro-archivado", status=PublicationStatus.ARCHIVED
        )
        Game.objects.create(name="Otro videojuego", slug="otro")
        self.client.force_login(self.admin_user)
        listing = reverse("admin:games_game_changelist")
        search = self.client.get(listing, {"q": "mishiro"})
        self.assertCountEqual(search.context["cl"].result_list, [self.game, archived])
        filtered = self.client.get(listing, {"q": "mishiro", "status__exact": PublicationStatus.ARCHIVED})
        self.assertEqual(list(filtered.context["cl"].result_list), [archived])

    def test_admin_manages_platform_channels_and_versions(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse("admin:games_platform_add"), {"name": "Web", "code": "web", "is_active": "on"}
        )
        self.assertEqual(response.status_code, 302)
        web = Platform.objects.get(code="web")
        self.assertTrue(web.is_active)
        response = self.client.post(reverse("admin:games_platform_change", args=[web.pk]), {
            "name": "Web", "code": "web"
        })
        self.assertEqual(response.status_code, 302)
        web.refresh_from_db()
        self.assertFalse(web.is_active)

        android = Platform.objects.create(name="Android", code="android")
        channel_add = reverse("admin:games_distributionchannel_add")
        channel_data = {
            "game": self.game.pk,
            "platform": android.pk,
            "kind": ChannelType.STORE,
            "status": ChannelStatus.AVAILABLE,
        }
        invalid = self.client.post(channel_add, channel_data)
        self.assertIn("external_url", invalid.context["adminform"].form.errors)
        self.assertFalse(self.game.channels.exists())
        response = self.client.post(channel_add, {
            **channel_data, "external_url": "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego"
        })
        self.assertEqual(response.status_code, 302)
        store = self.game.channels.get()
        self.assertEqual(store.status, ChannelStatus.AVAILABLE)
        response = self.client.post(reverse("admin:games_distributionchannel_change", args=[store.pk]), {
            **channel_data, "status": ChannelStatus.DISABLED, "external_url": store.external_url
        })
        self.assertEqual(response.status_code, 302)
        store.refresh_from_db()
        self.assertEqual(store.status, ChannelStatus.DISABLED)

        version_add = reverse("admin:games_gameversion_add")
        version_data = {
            "game": self.game.pk,
            "platform": android.pk,
            "version": "qa-1",
            "status": PublicationStatus.DRAFT,
            "file_size": 1024,
        }
        invalid = self.client.post(version_add, {**version_data, "sha256": "incorrecto"})
        self.assertIn("sha256", invalid.context["adminform"].form.errors)
        self.assertFalse(self.game.versions.exists())
        response = self.client.post(version_add, {**version_data, "sha256": "a" * 64})
        self.assertEqual(response.status_code, 302)
        version = self.game.versions.get()
        self.assertEqual(version.file_size, 1024)
        response = self.client.post(reverse("admin:games_gameversion_change", args=[version.pk]), {
            **version_data, "sha256": "a" * 64, "release_notes": "Notas editadas"
        })
        self.assertEqual(response.status_code, 302)
        version.refresh_from_db()
        self.assertEqual(version.release_notes, "Notas editadas")
