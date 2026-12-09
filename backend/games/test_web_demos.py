import hashlib
import http.client
import io
import stat
import warnings
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .demo_archive import WASM_HEADER, export_directory, inspect_upload
from .demo_origin import approved_demo_origin, demo_url, launch_path
from .demo_server import DemoHTTPServer
from .demos import change_demo_state
from .media_storage import MediaError, PendingFiles, asset_path
from .models import ChannelStatus, ChannelType, DemoStatus, DistributionChannel, Game, GameDemo, Platform


LOCAL_ORIGIN = "http://127.0.0.2:8001"
FIXTURE_HTML = b"<!doctype html><title>Material de prueba inerte</title><p>Verificacion de almacenamiento.</p>"
BASE_FILES = [
    ("bundle/boot.html", FIXTURE_HTML),
    ("bundle/engine.js", b"// fixture-js: sin implementacion de juego"),
    ("bundle/engine.wasm", WASM_HEADER),
    ("bundle/content.pck", b"fixture pck"),
]


def zip_fixture(files=None, *, compression=zipfile.ZIP_STORED):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression) as package, warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
        for name, data in BASE_FILES if files is None else files:
            package.writestr(name, data)
    return stream.getvalue()


def upload_fixture(data=None):
    return SimpleUploadedFile("exportacion-de-prueba.zip", zip_fixture() if data is None else data)


class DemoArchiveTests(SimpleTestCase):
    def test_different_names_nested_index_and_additional_files_are_supported(self):
        package = zip_fixture([
            ("web/", b""), ("web/index.html", FIXTURE_HTML), ("web/offline.html", FIXTURE_HTML),
            ("web/load.mjs", b"// fixture"), ("web/core.wasm", WASM_HEADER), ("web/settings.json", b"{}"),
        ])
        inspect_upload(upload_fixture(package))

    def test_rejects_malformed_zip_and_wrong_extension(self):
        for upload in (upload_fixture(b"texto"), SimpleUploadedFile("demo.apk", zip_fixture())):
            with self.subTest(upload=upload.name), self.assertRaises(MediaError):
                inspect_upload(upload)

    def test_rejects_unsafe_paths_windows_names_and_aliases(self):
        dangerous = [
            "../private.txt", "/windows.txt", "c:/windows.txt", "bundle/CON.txt",
            "bundle/trailing. ", "bundle//nested.txt", "bundle/../nested.txt", "bundle/engine.js",
            "BUNDLE/extra.png", "bundle/ENGINE.js", "bundle/boot.html/file.txt",
        ]
        for name in dangerous:
            with self.subTest(name=name), self.assertRaises(MediaError):
                inspect_upload(upload_fixture(zip_fixture(BASE_FILES + [(name, b"data")])))
        # The Windows ZIP writer normalizes separators, so exercise the original bytes.
        raw = zip_fixture(BASE_FILES + [("bundle/raw.js", b"test")])
        with self.assertRaises(MediaError):
            inspect_upload(upload_fixture(raw.replace(b"bundle/raw.js", b"bundle\\raw.js")))

    def test_rejects_symbolic_links_and_nonregular_files(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO):
            member = zipfile.ZipInfo("bundle/entry")
            member.create_system = 3
            member.external_attr = (mode | 0o644) << 16
            with self.subTest(mode=mode), self.assertRaises(MediaError):
                inspect_upload(upload_fixture(zip_fixture(BASE_FILES + [(member, b"boot.html")])))

    def test_rejects_missing_or_ambiguous_browser_entry(self):
        for files in (BASE_FILES[:2], BASE_FILES[1:], BASE_FILES + [("otro.html", FIXTURE_HTML)]):
            with self.subTest(files=len(files)), self.assertRaises(MediaError):
                inspect_upload(upload_fixture(zip_fixture(files)))

    def test_zip_limits_apply_before_extraction(self):
        checks = [
            ("GAMING_DEMO_MAX_ZIP_BYTES", 128, zip_fixture()),
            ("GAMING_DEMO_MAX_EXPANDED_BYTES", 20, zip_fixture()),
            ("GAMING_DEMO_MAX_ENTRY_BYTES", 20, zip_fixture()),
            ("GAMING_DEMO_MAX_FILES", 2, zip_fixture()),
            ("GAMING_DEMO_MAX_DEPTH", 1, zip_fixture()),
            ("GAMING_DEMO_MAX_RATIO", 20, zip_fixture(BASE_FILES + [("repeat.bin", b"a" * 16384)], compression=zipfile.ZIP_DEFLATED)),
        ]
        for setting, limit, content in checks:
            with self.subTest(setting=setting), override_settings(**{setting: limit}), self.assertRaises(MediaError):
                inspect_upload(upload_fixture(content))

    def test_only_configured_isolated_origins_are_approved(self):
        for bad_origin in (
            "javascript:demo", "file:///demo", "http://127.0.0.1:8001", "http://localhost:8001",
            "https://demo.novasoftsl.com", "https://demos.example.net/otra", "http://other.example.net",
            "https://a:password@demos.example.net", "https://demos.example.net?foo=bar",
        ):
            with self.subTest(origin=bad_origin), override_settings(
                GAMING_DEMO_ORIGIN=bad_origin, GAMING_DEMO_ALLOWED_ORIGINS=(bad_origin,),
            ):
                self.assertIsNone(approved_demo_origin())
        with override_settings(GAMING_DEMO_ORIGIN="https://demos.example.net"):
            self.assertIsNone(approved_demo_origin())
        with override_settings(
            GAMING_DEMO_ORIGIN="https://demos.example.net", GAMING_DEMO_ALLOWED_ORIGINS=("https://demos.example.net",),
        ):
            self.assertEqual(approved_demo_origin(), "https://demos.example.net")


@override_settings(GAMING_DEMO_ORIGIN=LOCAL_ORIGIN, GAMING_DEMO_ALLOWED_ORIGINS=(LOCAL_ORIGIN,))
class DemoAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(name="Juego de verificación", slug="verificacion", status="published", published_at=timezone.now())
        cls.admin = get_user_model().objects.create_superuser(username="demo-admin-test")

    def setUp(self):
        temporary = TemporaryDirectory(prefix="gaming-demos-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        config = override_settings(GAMING_STORAGE_ROOT=self.root)
        config.enable()
        self.addCleanup(config.disable)
        self.client.force_login(self.admin)

    def add_demo(self, revision="qa-01", file=None, identifier="primera-prueba"):
        fields = {} if file is None else {"demo_upload": file}
        return self.client.post(reverse("admin:games_gamedemo_add"), {
            "game": self.game.pk, "name": "Material de prueba", "identifier": identifier,
            "revision": revision, "godot_version": "", "_save": "1", **fields,
        })

    def action(self, demo, action):
        return self.client.post(reverse("admin:games_gamedemo_changelist"), {
            "action": action, "_selected_action": [demo.pk], "index": "0",
        })

    def detail(self):
        return self.client.get(reverse("games:detail", args=[self.game.slug]))

    def test_creation_association_and_revision_constraints(self):
        self.assertEqual(self.add_demo().status_code, 302)
        demo = GameDemo.objects.get()
        self.assertEqual(demo.game, self.game)
        self.assertEqual(demo.status, DemoStatus.PENDING)
        self.assertIsNone(demo.package_key)
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameDemo.objects.create(game=self.game, identifier=demo.identifier, revision=demo.revision, name="Duplicado")
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameDemo.objects.filter(pk=demo.pk).update(status="incorrecto")
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameDemo.objects.filter(pk=demo.pk).update(status=DemoStatus.PUBLISHED)
        other = Game.objects.create(name="Otro", slug="otro")
        GameDemo.objects.create(game=other, identifier=demo.identifier, revision=demo.revision, name="Otro")
        self.assertContains(self.detail(), "Próximamente")
        self.assertNotContains(self.detail(), "Jugar demo")

    def test_upload_stays_pending_and_cannot_publish_without_validation(self):
        blob = zip_fixture()
        self.assertEqual(self.add_demo(file=upload_fixture(blob)).status_code, 302)
        demo = GameDemo.objects.get()
        self.assertEqual(demo.package_size, len(blob))
        self.assertEqual(demo.package_sha256, hashlib.sha256(blob).hexdigest())
        self.assertTrue(asset_path(demo.package_key, "zip").is_file())
        self.assertFalse(export_directory(demo.package_key).exists())
        self.action(demo, "publish_demo")
        demo.refresh_from_db()
        self.assertEqual(demo.status, DemoStatus.PENDING)
        self.assertNotContains(self.detail(), "Jugar demo")
        self.assertEqual(self.client.get(launch_path(demo.package_key)).status_code, 404)

    def test_validate_publish_retire_and_restore_preserve_distinct_revisions(self):
        for revision in ("qa-01", "qa-02"):
            self.assertEqual(self.add_demo(revision, upload_fixture()).status_code, 302)
            demo = GameDemo.objects.get(revision=revision)
            self.action(demo, "validate_demo")
            demo.refresh_from_db()
            self.assertEqual(demo.status, DemoStatus.VALIDATED)
            self.assertEqual(demo.entrypoint, "bundle/boot.html")
            self.assertEqual(demo.file_count, len(BASE_FILES))
            self.assertNotContains(self.detail(), demo_url(demo.package_key))
            self.action(demo, "publish_demo")
            self.assertContains(self.detail(), demo_url(demo.package_key))
        first = GameDemo.objects.get(revision="qa-01")
        self.assertEqual(first.status, DemoStatus.RETIRED)
        self.assertEqual(GameDemo.objects.filter(status=DemoStatus.PUBLISHED).count(), 1)
        self.assertNotContains(self.detail(), demo_url(first.package_key))
        self.assertTrue(asset_path(first.package_key, "zip").is_file())
        self.assertTrue(export_directory(first.package_key).is_dir())
        self.action(demo, "retire_demo")
        self.assertNotContains(self.detail(), "Jugar demo")
        self.action(first, "publish_demo")
        self.assertContains(self.detail(), demo_url(first.package_key))
        Game.objects.filter(pk=self.game.pk).update(status="archived")
        self.assertEqual(self.detail().status_code, 404)

    def test_validation_rejects_bad_crc_and_wasm_after_safe_upload(self):
        corrupted_zip = zip_fixture().replace(b"fixture-js", b"fixture-jx", 1)
        wrong_wasm = zip_fixture([(name, b"no wasm" if name.endswith(".wasm") else data) for name, data in BASE_FILES])
        for index, blob in enumerate((corrupted_zip, wrong_wasm)):
            self.assertEqual(self.add_demo(f"bad-{index}", upload_fixture(blob)).status_code, 302)
            demo = GameDemo.objects.get(revision=f"bad-{index}")
            self.action(demo, "validate_demo")
            demo.refresh_from_db()
            self.assertEqual(demo.status, DemoStatus.PENDING)
            self.assertFalse(export_directory(demo.package_key).exists())
        staging = self.root / "private" / "demo-validated"
        self.assertEqual(list(staging.iterdir()), [])

    def test_failed_publication_keeps_previous_public_revision(self):
        self.add_demo("first", upload_fixture())
        first = GameDemo.objects.get(revision="first")
        self.action(first, "validate_demo")
        self.action(first, "publish_demo")
        self.add_demo("replacement", upload_fixture())
        replacement = GameDemo.objects.get(revision="replacement")
        self.action(replacement, "validate_demo")
        (export_directory(replacement.package_key) / "files" / "bundle" / "engine.js").unlink()
        self.action(replacement, "publish_demo")
        replacement.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual(replacement.status, DemoStatus.VALIDATED)
        self.assertEqual(first.status, DemoStatus.PUBLISHED)
        self.assertContains(self.detail(), demo_url(first.package_key))

    def test_permissions_separate_upload_validation_publication_and_retirement(self):
        staff = get_user_model().objects.create_user(username="demo-staff", is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="games", codename__in=["add_gamedemo", "change_gamedemo", "view_gamedemo"],
        ))
        self.client.force_login(staff)
        self.assertContains(self.add_demo(file=upload_fixture()), "Tu cuenta no puede subir archivos")
        self.assertFalse(GameDemo.objects.exists())
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="games", codename="upload_demo"))
        self.assertEqual(self.add_demo(file=upload_fixture()).status_code, 302)
        demo = GameDemo.objects.get()
        self.action(demo, "validate_demo")
        demo.refresh_from_db()
        self.assertEqual(demo.status, DemoStatus.PENDING)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="games", codename="validate_demo"))
        self.action(demo, "validate_demo")
        self.action(demo, "publish_demo")
        demo.refresh_from_db()
        self.assertEqual(demo.status, DemoStatus.VALIDATED)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="games", codename="publish_demo"))
        self.action(demo, "publish_demo")
        self.action(demo, "retire_demo")
        demo.refresh_from_db()
        self.assertEqual(demo.status, DemoStatus.PUBLISHED)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="games", codename="retire_demo"))
        self.action(demo, "retire_demo")
        demo.refresh_from_db()
        self.assertEqual(demo.status, DemoStatus.RETIRED)

    def test_unapproved_origin_and_legacy_demo_link_are_never_offered(self):
        web = Platform.objects.create(name="Web", code="web")
        legacy = DistributionChannel.objects.create(
            game=self.game, platform=web, kind=ChannelType.DEMO,
            status=ChannelStatus.AVAILABLE, external_url="https://unapproved.example.net/demo",
        )
        with self.assertRaises(ValidationError):
            legacy.full_clean()
        self.assertNotContains(self.detail(), legacy.external_url)
        self.assertContains(self.detail(), "Próximamente")
        self.add_demo(file=upload_fixture())
        demo = GameDemo.objects.get()
        self.action(demo, "validate_demo")
        with override_settings(GAMING_DEMO_ORIGIN="javascript:invalid"):
            self.action(demo, "publish_demo")
            demo.refresh_from_db()
            self.assertEqual(demo.status, DemoStatus.VALIDATED)
        self.action(demo, "publish_demo")
        self.assertContains(self.detail(), "Jugar demo")
        with override_settings(GAMING_DEMO_ALLOWED_ORIGINS=()):
            self.assertNotContains(self.detail(), "Jugar demo")


@override_settings(GAMING_DEMO_ORIGIN=LOCAL_ORIGIN, GAMING_DEMO_ALLOWED_ORIGINS=(LOCAL_ORIGIN,))
class DemoServerTests(TransactionTestCase):
    def test_isolated_http_origin_exposes_only_published_files(self):
        with TemporaryDirectory(prefix="gaming-demo-http-") as directory, override_settings(GAMING_STORAGE_ROOT=Path(directory)):
            from uuid import uuid4

            game = Game.objects.create(name="Prueba", slug="prueba", status="published", published_at=timezone.now())
            key = uuid4()
            size, digest = PendingFiles().save_upload(upload_fixture(), key, "zip", 100000)
            demo = GameDemo.objects.create(
                game=game, name="Paquete inerte", identifier="prueba", revision="qa",
                package_key=key, package_size=size, package_sha256=digest,
            )
            with DemoHTTPServer("http://127.0.0.2:0") as server:
                host, port = server.server_address
                server.expected_host = f"{host}:{port}"
                worker = Thread(target=server.serve_forever)
                worker.start()

                def request(path, headers=None):
                    connection = http.client.HTTPConnection(host, port, timeout=5)
                    try:
                        connection.request("GET", path, headers=headers or {})
                        response = connection.getresponse()
                        return response.status, dict(response.getheaders()), response.read()
                    finally:
                        connection.close()

                root = launch_path(key)
                resource = root + "files/bundle/engine.wasm"
                try:
                    self.assertEqual(request(root)[0], 404)
                    change_demo_state(demo, "validate", lambda *args: None)
                    self.assertEqual(request(resource)[0], 404)
                    change_demo_state(demo, "publish", lambda *args: None)
                    code, headers, body = request(resource)
                    self.assertEqual(code, 200)
                    self.assertEqual(body, WASM_HEADER)
                    self.assertEqual(headers["Content-Type"], "application/wasm")
                    self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin")
                    self.assertEqual(headers["Cross-Origin-Embedder-Policy"], "require-corp")
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    self.assertNotIn("Set-Cookie", headers)
                    self.assertEqual(request(root + "files/bundle/content.pck")[1]["Content-Type"], "application/octet-stream")
                    self.assertEqual(request("/admin/")[0], 404)
                    self.assertEqual(request(root, {"Host": "127.0.0.1:8000"})[0], 400)
                    self.assertEqual(request(resource, {"Service-Worker": "script"})[0], 403)
                    self.assertEqual(request(root + "files/%2e%2e/manifest.json")[0], 404)
                    change_demo_state(demo, "retire", lambda *args: None)
                    self.assertEqual(request(resource)[0], 404)
                finally:
                    server.shutdown()
                    worker.join(timeout=5)
