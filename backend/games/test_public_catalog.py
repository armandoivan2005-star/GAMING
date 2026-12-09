import os
from secrets import token_urlsafe

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ChannelStatus, ChannelType, DistributionChannel, Game, Platform, PublicationStatus


GOOGLE_PLAY = "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego"


class PublicCatalogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.public = Game.objects.create(
            name="MISHIRO y los Pecesitos Matemáticos", display_name="MISHIRO",
            subtitle="y los Pecesitos Matemáticos", genre="Aventura educativa",
            short_description="Aventura de plataformas.", description="Una aventura de aprendizaje.",
            slug="mishiro", cover="mishiro", cover_alt="Mishiro en un mundo pixel art.",
            status=PublicationStatus.PUBLISHED, published_at=timezone.now(),
        )
        cls.draft = Game.objects.create(name="Borrador interno", slug="draft", cover="don-julio")
        cls.archived = Game.objects.create(
            name="Juego archivado", slug="archived", status=PublicationStatus.ARCHIVED, cover="don-julio",
        )
        cls.windows = Platform.objects.create(name="Windows", code="windows")
        cls.android = Platform.objects.create(name="Android", code="android")
        cls.web = Platform.objects.create(name="Web", code="web")

    def test_only_published_games_are_listed(self):
        response = self.client.get(reverse("games:catalog"))
        self.assertNotContains(response, self.public.short_description)
        self.assertNotContains(response, self.public.description)
        self.assertContains(response, "Aventura educativa")
        self.assertContains(response, "y los Pecesitos Matemáticos")
        self.assertContains(response, reverse("games:detail", args=[self.public.slug]))
        self.assertNotContains(response, self.draft.name)
        self.assertNotContains(response, self.archived.name)
        self.assertNotContains(response, "juegos/draft/")

    def test_detail_and_cover_are_public_only_while_published(self):
        response = self.client.get(reverse("games:detail", args=[self.public.slug]))
        self.assertContains(response, self.public.description)
        self.assertContains(response, self.public.cover_alt)
        cover_url = reverse("games:cover", args=[self.public.slug])
        self.assertContains(response, cover_url)
        image = self.client.get(cover_url)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Content-Type"], "image/png")
        self.assertIn("no-store", image["Cache-Control"])
        self.assertTrue(b"".join(image.streaming_content).startswith(b"\x89PNG"))
        for slug in (self.draft.slug, self.archived.slug, "inexistente"):
            for route in ("games:detail", "games:cover"):
                with self.subTest(slug=slug, route=route):
                    self.assertEqual(self.client.get(reverse(route, args=[slug])).status_code, 404)

    def test_actions_depend_on_platform_status_and_valid_destination(self):
        windows_url = "https://downloads.example.org/mishiro.exe"
        DistributionChannel.objects.create(
            game=self.public, platform=self.windows, kind=ChannelType.DIRECT,
            status=ChannelStatus.AVAILABLE, external_url=windows_url,
        )
        DistributionChannel.objects.create(
            game=self.public, platform=self.android, kind=ChannelType.STORE,
            status=ChannelStatus.AVAILABLE, external_url=GOOGLE_PLAY,
        )
        DistributionChannel.objects.create(
            game=self.public, platform=self.web, kind=ChannelType.DEMO,
            status=ChannelStatus.UPCOMING, external_url="https://demo.example.org/preview",
        )
        DistributionChannel.objects.create(
            game=self.public, platform=self.web, kind=ChannelType.STORE,
            status=ChannelStatus.DISABLED, external_url="https://store.example.org/disabled",
        )
        DistributionChannel.objects.create(
            game=self.public, platform=self.windows, kind=ChannelType.DEMO,
            status=ChannelStatus.AVAILABLE,  # Legacy record without a destination.
        )
        inactive = Platform.objects.create(name="Plataforma inactiva", code="inactive", is_active=False)
        DistributionChannel.objects.create(
            game=self.public, platform=inactive, kind=ChannelType.DIRECT,
            status=ChannelStatus.AVAILABLE, external_url="https://downloads.example.org/inactive",
        )
        catalog = self.client.get(reverse("games:catalog"))
        for hidden in (GOOGLE_PLAY, windows_url, "Opciones de distribución"):
            self.assertNotContains(catalog, hidden)

        detail = self.client.get(reverse("games:detail", args=[self.public.slug]))
        self.assertContains(detail, f'href="{GOOGLE_PLAY}"')
        self.assertContains(detail, f'href="{windows_url}"')
        self.assertContains(detail, "Próximamente", count=2)
        for hidden in ("example.org/preview", "example.org/disabled", "Plataforma inactiva"):
            self.assertNotContains(detail, hidden)

    def test_old_or_invalid_channels_cannot_publish_apk_or_fake_play_links(self):
        records = (
            (self.android, ChannelType.DIRECT, "https://downloads.example.org/mishiro.apk"),
            (self.android, ChannelType.STORE, "https://store.example.org/android"),
            (self.windows, ChannelType.DIRECT, "https://downloads.example.org/mishiro%2eAPK?download=1"),
        )
        for platform, kind, url in records:
            channel = DistributionChannel(
                game=self.public, platform=platform, kind=kind, status=ChannelStatus.AVAILABLE, external_url=url,
            )
            with self.subTest(url=url), self.assertRaises(ValidationError):
                channel.full_clean()
            channel.save()
        response = self.client.get(reverse("games:detail", args=[self.public.slug]))
        self.assertNotContains(response, "downloads.example.org")
        self.assertNotContains(response, "store.example.org")
        self.assertNotContains(response, "Disponible")

    def test_catalog_scales_without_per_game_queries_or_duplicate_ids(self):
        for count in (1, 2, 3, 5, 10):
            with self.subTest(count=count):
                for index in range(Game.objects.filter(status=PublicationStatus.PUBLISHED).count(), count):
                    entry = Game.objects.create(
                        name=f"Juego de prueba {index}", slug=f"juego-{index}",
                        status=PublicationStatus.PUBLISHED, published_at=timezone.now(),
                    )
                    DistributionChannel.objects.create(game=entry, platform=self.windows, kind=ChannelType.DIRECT)
                with self.assertNumQueries(2):
                    response = self.client.get(reverse("games:catalog"))
                self.assertContains(response, '<article class="catalog-card ', count=count)
                for index in range(1, count):
                    self.assertContains(response, f'id="titulo-juego-{index}"', count=1)
                    self.assertContains(response, reverse("games:detail", args=[f"juego-{index}"]), count=1)

    def test_escapes_admin_text_and_only_serves_allowlisted_assets(self):
        Game.objects.filter(pk=self.public.pk).update(
            display_name="<b>Texto administrativo</b>", cover="../.env", theme="fake-class",
        )
        response = self.client.get(reverse("games:catalog"))
        self.assertContains(response, "&lt;b&gt;Texto administrativo&lt;/b&gt;")
        self.assertNotContains(response, "fake-class")
        self.assertNotContains(response, reverse("games:cover", args=[self.public.slug]))
        self.assertEqual(self.client.get(reverse("games:cover", args=[self.public.slug])).status_code, 404)
        for path in ("MISHIRO.exe", "MISHIRO.apk", "index.html", "backend/.env", "assets/mishiro-hero.png"):
            self.assertIsNone(finders.find(f"portal/{path}"))
        self.assertIsNotNone(finders.find("portal/styles.css"))
        self.assertIsNotNone(finders.find(os.path.join("portal", "assets", "Gaming-NovaSoft-logo.svg")))
        self.assertIsNotNone(finders.find("games/catalog.css"))

    def test_admin_can_create_publish_and_archive_a_third_game(self):
        Game.objects.create(
            name="Don Julio", slug="don-julio", status=PublicationStatus.PUBLISHED, published_at=timezone.now(),
        )
        admin = get_user_model().objects.create_superuser(username="catalog-test", password=token_urlsafe(32))
        self.client.force_login(admin)
        payload = {
            "name": "Tercer juego de prueba", "slug": "tercer-juego-de-prueba",
            "status": PublicationStatus.DRAFT, "theme": "blue", "cover": "mishiro", "_save": "1",
        }
        self.assertEqual(self.client.post(reverse("admin:games_game_add"), payload).status_code, 302)
        game = Game.objects.get(slug=payload["slug"])
        catalog = reverse("games:catalog")
        detail = reverse("games:detail", args=[game.slug])
        cover = reverse("games:cover", args=[game.slug])
        self.assertNotContains(self.client.get(catalog), game.name)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(cover).status_code, 404)
        channel = {
            "game": game.pk, "platform": self.windows.pk, "kind": ChannelType.DIRECT,
            "status": ChannelStatus.UPCOMING, "_save": "1",
        }
        self.assertEqual(self.client.post(reverse("admin:games_distributionchannel_add"), channel).status_code, 302)
        change = reverse("admin:games_game_change", args=[game.pk])
        payload.update(status=PublicationStatus.PUBLISHED, published_at_0="2026-12-04", published_at_1="12:00:00")
        self.assertEqual(self.client.post(change, payload).status_code, 302)
        self.assertContains(self.client.get(catalog), '<article class="catalog-card ', count=3)
        self.assertContains(self.client.get(detail), game.name)
        self.assertContains(self.client.get(detail), self.windows.name)
        payload.update(status=PublicationStatus.ARCHIVED)
        self.assertEqual(self.client.post(change, payload).status_code, 302)
        self.assertNotContains(self.client.get(catalog), game.name)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(cover).status_code, 404)
