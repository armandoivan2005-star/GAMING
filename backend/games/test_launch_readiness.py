from io import BytesIO
from unittest.mock import patch
from xml.etree import ElementTree

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import DistributionChannel, Game, Platform


ORIGIN = "https://gaming.novasoftsl.com"
PLAY_URL = "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego"


class LaunchReadinessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mishiro, cls.julio = [
            Game.objects.create(name=name, slug=slug, cover=slug, status="published", published_at=timezone.now())
            for slug, name in (("mishiro", "MISHIRO"), ("don-julio", "Don Julio"))
        ]
        windows = Platform.objects.create(code="windows", name="Windows")
        android = Platform.objects.create(code="android", name="Android")
        web = Platform.objects.create(code="web", name="Web")
        DistributionChannel.objects.bulk_create([
            DistributionChannel(game=cls.mishiro, platform=windows, kind="direct", status="available"),
            DistributionChannel(game=cls.mishiro, platform=android, kind="store", status="available", external_url=PLAY_URL),
            DistributionChannel(game=cls.mishiro, platform=web, kind="demo", status="upcoming"),
            DistributionChannel(game=cls.julio, platform=windows, kind="direct", status="upcoming"),
        ])

    def test_unready_platforms_are_text_not_download_links(self):
        mishiro = self.client.get(reverse("games:detail", args=[self.mishiro.slug]))
        self.assertContains(mishiro, f'href="{PLAY_URL}"')
        self.assertContains(mishiro, "Versión para Windows")
        self.assertContains(mishiro, "Próximamente", count=2)
        self.assertNotContains(mishiro, "Descargar para Windows")
        self.assertNotContains(mishiro, "Jugar demo")
        julio = self.client.get(reverse("games:detail", args=[self.julio.slug]))
        self.assertContains(julio, "En desarrollo")
        self.assertNotContains(self.client.get(reverse("games:catalog")), "En desarrollo")
        self.assertNotContains(julio, "Descargar para Windows")
        self.assertNotContains(julio, "Jugar demo")
        self.assertNotContains(julio, "Demo web")

    def test_bundled_webp_is_responsive_and_follows_game_visibility(self):
        catalog = self.client.get(reverse("games:catalog"))
        for game, mime, variants in (
            (self.mishiro, "image/png", ((480, 525, 100_000), (960, 1050, 250_000))),
            (self.julio, "image/jpeg", ((480, 600, 80_000), (960, 1200, 200_000))),
        ):
            cover = reverse("games:cover", args=[game.slug])
            with self.subTest(game=game.slug):
                self.assertContains(catalog, f'srcset="{cover}?w=480 480w, {cover}?w=960 960w"')
                for width, height, max_bytes in variants:
                    response = self.client.get(cover, {"w": width})
                    self.assertEqual(response["Content-Type"], "image/webp")
                    data = b"".join(response.streaming_content)
                    self.assertLess(len(data), max_bytes)
                    with Image.open(BytesIO(data)) as artwork:
                        self.assertEqual(artwork.format, "WEBP")
                        self.assertEqual(artwork.size, (width, height))
                        artwork.load()
                original = self.client.get(cover, {"w": "desconocido"})
                self.assertEqual(original["Content-Type"], mime)
                b"".join(original.streaming_content)
                Game.objects.filter(pk=game.pk).update(status="archived")
                self.assertEqual(self.client.get(cover, {"w": "480"}).status_code, 404)

    @override_settings(GAMING_PORTAL_ORIGIN=ORIGIN, GAMING_ENABLE_INDEXING=False)
    def test_local_or_candidate_site_keeps_search_indexing_disabled(self):
        page = self.client.get(reverse("games:catalog"))
        self.assertContains(page, '<meta name="robots" content="noindex, nofollow">', html=True)
        self.assertNotContains(page, 'rel="canonical"')
        self.assertNotContains(page, 'property="og:url"')
        self.assertContains(self.client.get(reverse("games:robots")), "Disallow: /\n")
        self.assertEqual(self.client.get(reverse("games:sitemap")).status_code, 404)

    @override_settings(GAMING_PORTAL_ORIGIN=ORIGIN, GAMING_ENABLE_INDEXING=True)
    def test_public_metadata_and_sitemap_use_only_canonical_published_pages(self):
        Game.objects.create(name="Borrador de prueba", slug="borrador")
        Game.objects.create(name="Archivado de prueba", slug="archivado", status="archived")
        detail = reverse("games:detail", args=[self.mishiro.slug])
        page = self.client.get(detail, {"utm_source": "test"})
        self.assertContains(page, '<title>MISHIRO · NovaSoft Gaming</title>')
        self.assertContains(page, f'<link rel="canonical" href="{ORIGIN}{detail}">', html=True)
        self.assertContains(page, f'<meta property="og:image" content="{ORIGIN}{detail}portada/">', html=True)
        self.assertNotContains(page, "utm_source")
        self.assertContains(self.client.get(reverse("games:robots")), f"Sitemap: {ORIGIN}/sitemap.xml")
        sitemap = self.client.get(reverse("games:sitemap"))
        locations = [item.text for item in ElementTree.fromstring(sitemap.content).iterfind(".//{*}loc")]
        self.assertCountEqual(locations, [ORIGIN + "/", ORIGIN + detail, ORIGIN + "/juegos/don-julio/"])

    @override_settings(DEBUG=False)
    def test_public_error_pages_keep_the_status_and_hide_internal_details(self):
        self.assertContains(self.client.get("/no-existe/"), "404 · Página no encontrada", status_code=404)
        client = Client(raise_request_exception=False)
        staff = get_user_model().objects.create_user(username="staff-qa", is_staff=True)
        client.force_login(staff)
        self.assertContains(
            client.get(reverse("admin:games_game_add")), "403 · Acceso denegado", status_code=403,
        )
        csrf = Client(enforce_csrf_checks=True).post(reverse("admin:login"), {})
        self.assertContains(csrf, "Vuelve a cargar el formulario", status_code=403)
        with patch("games.views.catalog_games", side_effect=RuntimeError("detalle interno de prueba")):
            with self.assertLogs("django.request", level="ERROR"):
                error = client.get(reverse("games:catalog"))
        self.assertContains(error, "500 · Error del servidor", status_code=500)
        self.assertNotContains(error, "detalle interno de prueba", status_code=500)
