from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .demos import change_demo_state
from .demo_origin import launch_path
from .media_storage import PendingFiles, asset_path, media_directory
from .models import Game, GameCover, GameDemo, GameVersion, Platform
from .test_web_demos import upload_fixture


PORTAL_HOST = "gaming.novasoftsl.com"
DEMO_HOST = "demo-gaming.example.org"
DEMO_ORIGIN = f"https://{DEMO_HOST}"


@override_settings(
    ALLOWED_HOSTS=[PORTAL_HOST, DEMO_HOST],
    GAMING_ACCEL_MEDIA=True,
    GAMING_LOCAL_DOWNLOADS=False,
    GAMING_PORTAL_HOST=PORTAL_HOST,
    GAMING_PORTAL_ORIGIN=f"https://{PORTAL_HOST}",
    GAMING_DEMO_ORIGIN=DEMO_ORIGIN,
    GAMING_DEMO_ALLOWED_ORIGINS=(DEMO_ORIGIN,),
    MIDDLEWARE=[settings.MIDDLEWARE[0], "games.demo_delivery.DemoHostMiddleware", *settings.MIDDLEWARE[1:]],
)
class ProductionDeliveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(
            name="Verificación de entregas", slug="verificacion", status="published", published_at=timezone.now(),
        )
        cls.platform = Platform.objects.create(name="Windows", code="windows")

    def setUp(self):
        temporary = TemporaryDirectory(prefix="gaming-delivery-test-")
        self.addCleanup(temporary.cleanup)
        config = override_settings(GAMING_STORAGE_ROOT=Path(temporary.name).resolve())
        config.enable()
        self.addCleanup(config.disable)

    def get(self, url, host=PORTAL_HOST, **headers):
        return self.client.get(url, secure=True, HTTP_HOST=host, **headers)

    def test_nginx_delegation_preserves_download_authorization(self):
        content = b"archivo inerte de comprobacion"
        key = uuid4()
        version = GameVersion.objects.create(
            game=self.game, platform=self.platform, version="qa", installer_key=key,
            installer_name="archivo de verificación.exe", uploaded_at=timezone.now(),
            sha256=sha256(content).hexdigest(), file_size=len(content),
        )
        media_directory("installers", create=True)
        asset_path(key, "exe").write_bytes(content)
        url = reverse("games:installer", args=[self.game.slug, version.pk])
        self.assertEqual(self.get(url).status_code, 404)
        GameVersion.objects.filter(pk=version.pk).update(status="published", published_at=timezone.now())
        self.assertNotContains(self.get(reverse("games:catalog")), url)
        self.assertContains(self.get(reverse("games:detail", args=[self.game.slug])), url)
        response = self.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")
        self.assertEqual(response.headers["X-Accel-Redirect"], f"/_gaming_internal/installers/{key.hex}.exe")
        self.assertIn("attachment;", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.get(response.headers["X-Accel-Redirect"]).status_code, 404)
        GameVersion.objects.filter(pk=version.pk).update(status="archived")
        self.assertEqual(self.get(url).status_code, 404)

    def test_only_selected_managed_cover_is_delegated(self):
        content = b"portada de comprobacion"
        cover = GameCover.objects.create(game=self.game, suffix="png", file_size=len(content))
        media_directory("covers", create=True)
        asset_path(cover.pk, "png").write_bytes(content)
        url = reverse("games:cover", args=[self.game.slug])
        self.assertEqual(self.get(url).status_code, 404)
        Game.objects.filter(pk=self.game.pk).update(current_cover=cover)
        response = self.get(url)
        self.assertEqual(response.headers["X-Accel-Redirect"], f"/_gaming_internal/covers/{cover.pk.hex}.png")
        self.assertEqual(response.headers["Content-Type"], "image/png")
        Game.objects.filter(pk=self.game.pk).update(status="archived")
        self.assertEqual(self.get(url).status_code, 404)

    def test_demo_files_require_the_independent_host_and_a_published_revision(self):
        key = uuid4()
        size, digest = PendingFiles().save_upload(upload_fixture(), key, "zip", 100000)
        demo = GameDemo.objects.create(
            game=self.game, name="Material inerte", identifier="prueba", revision="qa",
            package_key=key, package_size=size, package_sha256=digest,
        )
        root = launch_path(key)
        url = root + "files/bundle/engine.wasm"
        self.assertEqual(self.get(root, DEMO_HOST).status_code, 404)
        change_demo_state(demo, "validate", lambda *args: None)
        self.assertEqual(self.get(url, DEMO_HOST).status_code, 404)
        change_demo_state(demo, "publish", lambda *args: None)
        landing = self.get(root, DEMO_HOST)
        self.assertContains(landing, f"https://{PORTAL_HOST}/juegos/{self.game.slug}/")
        self.assertFalse(landing.cookies)
        self.assertEqual(self.get(root).status_code, 404)
        self.assertEqual(self.get("/admin/", DEMO_HOST).status_code, 404)
        self.assertEqual(self.get(url, DEMO_HOST, HTTP_SERVICE_WORKER="script").status_code, 403)
        response = self.get(url, DEMO_HOST)
        self.assertEqual(response.headers["X-Accel-Redirect"], f"/_gaming_internal/demos/{key.hex}/files/bundle/engine.wasm")
        self.assertEqual(response.headers["Content-Type"], "application/wasm")
        self.assertEqual(response.headers["Cross-Origin-Embedder-Policy"], "require-corp")
        self.assertEqual(response.content, b"")
        self.assertEqual(self.get(response.headers["X-Accel-Redirect"], DEMO_HOST).status_code, 404)
        change_demo_state(demo, "retire", lambda *args: None)
        self.assertEqual(self.get(url, DEMO_HOST).status_code, 404)
