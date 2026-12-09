import hashlib
import io
import os
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .media_storage import MediaError, asset_path
from .models import ChannelStatus, ChannelType, DistributionChannel, Game, GameCover, GameVersion, Platform


def pe_header_fixture(marker=b""):
    """Inert test data with PE headers, without executable code or an entry point."""
    stub = bytearray(64)
    stub[:2] = b"MZ"
    struct.pack_into("<I", stub, 60, len(stub))
    coff = struct.pack("<4sHHIIIHH", b"PE\0\0", 0x8664, 1, 0, 0, 0, 112, 2)
    optional = struct.pack("<H", 0x20B) + bytes(110)
    return bytes(stub) + coff + optional + bytes(40) + marker


def cover_upload(color="navy", name="portada.png", image_format="PNG", size=(12, 12)):
    content = io.BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(content, format=image_format)
    return SimpleUploadedFile(name, content.getvalue(), content_type="application/octet-stream")


@override_settings(GAMING_LOCAL_DOWNLOADS=True)
class ManagedMediaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(
            name="MISHIRO", slug="mishiro", status="published", published_at=timezone.now(),
        )
        cls.windows = Platform.objects.create(name="Windows", code="windows")
        cls.admin = get_user_model().objects.create_superuser(username="admin-media")

    def setUp(self):
        temp = TemporaryDirectory(prefix="gaming-media-tests-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        config = override_settings(GAMING_STORAGE_ROOT=self.root)
        config.enable()
        self.addCleanup(config.disable)
        self.client.force_login(self.admin)

    def game_change(self, game, **fields):
        return self.client.post(reverse("admin:games_game_change", args=[game.pk]), {
            "name": game.name, "slug": game.slug, "status": game.status,
            "published_at_0": "2026-12-04", "published_at_1": "12:00:00",
            "_save": "1", **fields,
        })

    def installer_post(self, version, data, name="mishiro-prueba.exe", **fields):
        return self.client.post(reverse("admin:games_gameversion_add"), {
            "game": self.game.pk, "platform": self.windows.pk, "version": version, "status": "draft",
            "installer_upload": SimpleUploadedFile(name, data), "_save": "1", **fields,
        })

    def release(self, version, action="publish_installer"):
        return self.client.post(reverse("admin:games_gameversion_changelist"), {
            "action": action, "_selected_action": [version.pk], "index": "0",
        })

    def url(self, version):
        return reverse("games:installer", args=[self.game.slug, version.pk])

    def files(self):
        return [entry for entry in self.root.rglob("*") if entry.is_file()]

    def test_image_upload_and_explicit_activation(self):
        self.assertEqual(self.game_change(self.game, cover_upload=cover_upload()).status_code, 302)
        cover = GameCover.objects.get()
        self.assertIsNone(Game.objects.get(pk=self.game.pk).current_cover_id)
        url = reverse("games:cover", args=[self.game.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.game_change(self.game, current_cover=cover.pk).status_code, 302)
        self.assertContains(self.client.get(reverse("games:catalog")), url)
        self.assertContains(self.client.get(reverse("games:detail", args=[self.game.slug])), url)
        response = self.client.get(url)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"\x89PNG"))

    def test_admin_creates_game_with_cover_private_until_game_is_published(self):
        response = self.client.post(reverse("admin:games_game_add"), {
            "name": "Juego de prueba", "slug": "juego-de-prueba", "status": "draft", "_save": "1",
            "cover_upload": cover_upload(name="arte.webp", image_format="WEBP"), "activate_uploaded_cover": "on",
        })
        self.assertEqual(response.status_code, 302)
        game = Game.objects.get(slug="juego-de-prueba")
        self.assertIsNotNone(game.current_cover_id)
        url = reverse("games:cover", args=[game.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.game_change(game, status="published", current_cover=game.current_cover_id).status_code, 302)
        response = self.client.get(url)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertGreater(len(b"".join(response.streaming_content)), 0)

    def test_invalid_image_rolls_back_new_game(self):
        self.assertEqual(self.client.post(reverse("admin:games_game_add"), {
            "name": "Juego inválido", "slug": "invalido", "status": "draft", "_save": "1",
            "cover_upload": SimpleUploadedFile("falsa.png", b"texto que no es una imagen"),
        }).status_code, 302)
        self.assertFalse(Game.objects.filter(slug="invalido").exists())
        self.assertFalse(GameCover.objects.exists())
        self.assertEqual(self.files(), [])

    @override_settings(GAMING_COVER_MAX_BYTES=32)
    def test_large_image_is_rejected_before_persistence(self):
        response = self.game_change(self.game, cover_upload=cover_upload())
        self.assertContains(response, "El archivo supera el límite de subida.")
        self.assertFalse(GameCover.objects.exists())
        self.assertEqual(self.files(), [])

    @override_settings(GAMING_COVER_MAX_PIXELS=100)
    def test_large_image_dimensions_are_rejected(self):
        response = self.game_change(self.game, cover_upload=cover_upload(), activate_uploaded_cover="on")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(GameCover.objects.exists())
        self.assertEqual(self.files(), [])

    def test_cover_replacement_can_be_reverted_and_cannot_attach_other_games(self):
        for color in ("navy", "orange"):
            self.assertEqual(self.game_change(
                self.game, cover_upload=cover_upload(color), activate_uploaded_cover="on",
            ).status_code, 302)
        latest, earlier = list(self.game.cover_history.all())
        self.assertEqual(Game.objects.get(pk=self.game.pk).current_cover, latest)
        second_game = Game.objects.create(name="Otra prueba", slug="segunda")
        invalid = self.game_change(second_game, current_cover=earlier.pk)
        self.assertIn("current_cover", invalid.context["adminform"].form.errors)
        self.assertEqual(self.game_change(self.game, current_cover=earlier.pk).status_code, 302)
        self.assertEqual(Game.objects.get(pk=self.game.pk).current_cover, earlier)
        self.assertEqual(len(self.files()), 2)

    def test_installer_receipt_has_verified_metadata_and_blocks_pending_download(self):
        blob = pe_header_fixture(b"metadata")
        with override_settings(GAMING_STORAGE_ROOT=self.root / "alias" / ".."):
            self.assertEqual(self.installer_post("qa1", blob, "..\\archivos\\instalador de prueba.exe").status_code, 302)
        version = GameVersion.objects.get()
        self.assertEqual(version.status, "draft")
        self.assertIsNotNone(version.uploaded_at)
        self.assertIsNone(version.published_at)
        self.assertEqual(version.file_size, len(blob))
        self.assertEqual(version.sha256, hashlib.sha256(blob).hexdigest())
        self.assertEqual(version.installer_name, "instalador_de_prueba.exe")
        self.assertEqual(asset_path(version.installer_key, "exe").read_bytes(), blob)
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)
        self.assertNotContains(self.client.get(reverse("games:catalog")), self.url(version))
        with self.assertRaises(MediaError):
            asset_path("../mishiro", "exe")
        self.assertEqual(self.client.get(f"/storage/private/installers/{version.installer_key.hex}.exe").status_code, 404)

    def test_invalid_empty_apk_and_wrong_platform_installers_are_rejected(self):
        records = [
            ("fake.exe", b"<html>archivo incorrecto</html>", self.windows),
            ("empty.exe", b"", self.windows),
            ("valid.apk", pe_header_fixture(), self.windows),
            ("game.exe", pe_header_fixture(), Platform.objects.create(name="Android", code="android")),
        ]
        for name, content, platform in records:
            with self.subTest(name=name, platform=platform.code):
                response = self.installer_post("invalida", content, name, platform=platform.pk)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["adminform"].form.errors)
        self.assertFalse(GameVersion.objects.exists())
        self.assertEqual(self.files(), [])

    @override_settings(GAMING_INSTALLER_MAX_BYTES=128)
    def test_large_installer_is_rejected_and_temporary_files_are_removed(self):
        response = self.installer_post("grande", pe_header_fixture())
        self.assertContains(response, "El archivo supera el límite de subida.")
        self.assertFalse(GameVersion.objects.exists())
        self.assertEqual(self.files(), [])

    def test_publication_download_retirement_and_restore_preserve_prior_files(self):
        first, second = (pe_header_fixture(label) for label in (b"first", b"second"))
        self.installer_post("qa1", first)
        previous = GameVersion.objects.get(version="qa1")
        self.assertEqual(self.release(previous).status_code, 302)
        self.installer_post("qa2", second)
        current = GameVersion.objects.get(version="qa2")
        self.assertEqual(self.release(current).status_code, 302)
        previous.refresh_from_db()
        current.refresh_from_db()
        self.assertEqual(previous.status, "archived")
        self.assertEqual(current.status, "published")
        self.assertEqual(self.client.get(self.url(previous)).status_code, 404)
        self.assertNotContains(self.client.get(reverse("games:catalog")), self.url(current))
        self.assertContains(self.client.get(reverse("games:detail", args=[self.game.slug])), self.url(current), count=1)
        response = self.client.get(self.url(current))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="mishiro-prueba.exe"')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), second)
        self.assertEqual(self.release(current, "retire_installer").status_code, 302)
        self.assertEqual(self.client.get(self.url(current)).status_code, 404)
        self.assertEqual(self.release(previous).status_code, 302)
        restored = self.client.get(self.url(previous))
        self.assertEqual(b"".join(restored.streaming_content), first)
        self.assertEqual(len(self.files()), 2)
        self.assertTrue(LogEntry.objects.filter(change_message__icontains="SHA-256").exists())

    def test_upload_cannot_publish_and_managed_records_ignore_status_metadata_edits(self):
        response = self.installer_post(
            "qa1", pe_header_fixture(), status="published", published_at_0="2026-12-04", published_at_1="12:00:00",
        )
        self.assertContains(response, "Adjunta el archivo únicamente a una versión pendiente")
        self.assertFalse(GameVersion.objects.exists())
        self.installer_post("qa1", pe_header_fixture())
        version = GameVersion.objects.get()
        response = self.client.post(reverse("admin:games_gameversion_change", args=[version.pk]), {
            "status": "published", "sha256": "0" * 64, "file_size": 7, "release_notes": "Nota autorizada", "_save": "1",
        })
        self.assertEqual(response.status_code, 302)
        version.refresh_from_db()
        self.assertEqual(version.status, "draft")
        self.assertEqual(version.sha256, hashlib.sha256(pe_header_fixture()).hexdigest())
        self.assertEqual(version.release_notes, "Nota autorizada")

    def test_small_corruption_prevents_replacement_and_duplicate_upload_is_removed(self):
        self.installer_post("original", pe_header_fixture(b"original"))
        original = GameVersion.objects.get()
        self.release(original)
        self.installer_post("duplicado", pe_header_fixture(b"original"))
        self.assertFalse(GameVersion.objects.filter(version="duplicado").exists())
        self.assertEqual(len(self.files()), 1)
        blob = pe_header_fixture(b"new")
        self.installer_post("nueva", blob)
        candidate = GameVersion.objects.get(version="nueva")
        asset_path(candidate.installer_key, "exe").write_bytes(blob[:-1] + b"!")
        self.release(candidate)
        original.refresh_from_db()
        candidate.refresh_from_db()
        self.assertEqual(original.status, "published")
        self.assertEqual(candidate.status, "draft")
        self.assertEqual(self.client.get(self.url(candidate)).status_code, 404)
        self.assertContains(self.client.get(reverse("games:detail", args=[self.game.slug])), self.url(original))

    def test_direct_channel_opt_out_and_archived_game_block_installers(self):
        self.installer_post("qa1", pe_header_fixture())
        version = GameVersion.objects.get()
        self.release(version)
        DistributionChannel.objects.create(
            game=self.game, platform=self.windows, kind=ChannelType.DIRECT, status=ChannelStatus.DISABLED,
        )
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)
        self.assertNotContains(self.client.get(reverse("games:catalog")), self.url(version))
        DistributionChannel.objects.all().delete()
        Game.objects.filter(pk=self.game.pk).update(status="archived")
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)

    def set_windows_channel(self, channel, status):
        return self.client.post(reverse("admin:games_distributionchannel_change", args=[channel.pk]), {
            "game": self.game.pk, "platform": self.windows.pk, "kind": ChannelType.DIRECT,
            "status": status, "external_url": "", "_save": "1",
        })

    def test_windows_channel_accepts_empty_url_only_with_verified_release(self):
        channel = DistributionChannel.objects.create(game=self.game, platform=self.windows, kind=ChannelType.DIRECT)
        blob = pe_header_fixture(b"release")
        GameVersion.objects.create(
            game=self.game, platform=self.windows, version="metadata", status="published",
            published_at=timezone.now(), file_size=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
        )
        response = self.set_windows_channel(channel, ChannelStatus.AVAILABLE)
        self.assertContains(response, "Para dejar la URL externa vacía")
        channel.refresh_from_db()
        self.assertEqual(channel.status, ChannelStatus.UPCOMING)

        self.assertEqual(self.installer_post("managed", blob).status_code, 302)
        version = GameVersion.objects.get(version="managed")
        response = self.set_windows_channel(channel, ChannelStatus.AVAILABLE)
        self.assertContains(response, "Para dejar la URL externa vacía")
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)

        self.assertEqual(self.release(version).status_code, 302)
        detail = reverse("games:detail", args=[self.game.slug])
        self.assertContains(self.client.get(detail), f'href="{self.url(version)}"', count=1)
        self.assertEqual(self.set_windows_channel(channel, ChannelStatus.AVAILABLE).status_code, 302)
        channel.refresh_from_db()
        self.assertEqual(channel.status, ChannelStatus.AVAILABLE)
        self.assertEqual(channel.external_url, "")

    def test_disabled_channel_can_be_reenabled_without_url_and_retirement_does_not_offer_download(self):
        channel = DistributionChannel.objects.create(
            game=self.game, platform=self.windows, kind=ChannelType.DIRECT, status=ChannelStatus.DISABLED,
        )
        blob = pe_header_fixture(b"rollback")
        self.installer_post("restore", blob, name="mishiro prueba.exe")
        version = GameVersion.objects.get()
        self.assertEqual(self.release(version).status_code, 302)
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)
        self.assertEqual(self.set_windows_channel(channel, ChannelStatus.AVAILABLE).status_code, 302)

        detail = reverse("games:detail", args=[self.game.slug])
        self.assertContains(self.client.get(detail), self.url(version))
        self.assertEqual(self.release(version, "retire_installer").status_code, 302)
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)
        self.assertContains(self.client.get(detail), "Próximamente")
        self.assertNotContains(self.client.get(detail), self.url(version))
        channel.refresh_from_db()
        self.assertEqual(channel.status, ChannelStatus.AVAILABLE)

        self.assertEqual(self.release(version).status_code, 302)
        response = self.client.get(self.url(version))
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="mishiro_prueba.exe"')
        self.assertEqual(hashlib.sha256(b"".join(response.streaming_content)).hexdigest(), version.sha256)

    def test_same_size_corruption_blocks_catalog_detail_channel_and_accelerated_delivery(self):
        channel = DistributionChannel.objects.create(game=self.game, platform=self.windows, kind=ChannelType.DIRECT)
        blob = pe_header_fixture(b"integrity")
        self.installer_post("integrity", blob)
        version = GameVersion.objects.get()
        self.assertEqual(self.release(version).status_code, 302)
        detail = reverse("games:detail", args=[self.game.slug])
        self.assertContains(self.client.get(detail), self.url(version))
        response = self.client.get(self.url(version))
        self.assertEqual(b"".join(response.streaming_content), blob)

        path = asset_path(version.installer_key, "exe")
        before = path.stat()
        path.write_bytes(blob[:-1] + b"!")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(path.stat().st_size, version.file_size)
        self.assertNotContains(self.client.get(reverse("games:catalog")), self.url(version))
        self.assertNotContains(self.client.get(detail), self.url(version))
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)
        self.assertContains(self.set_windows_channel(channel, ChannelStatus.AVAILABLE), "Para dejar la URL externa vacía")
        with override_settings(GAMING_LOCAL_DOWNLOADS=False, GAMING_ACCEL_MEDIA=True):
            response = self.client.get(self.url(version))
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("X-Accel-Redirect", response.headers)
        self.assertEqual(self.client.get(f"/_gaming_internal/installers/{path.name}").status_code, 404)

    def test_upload_permissions_are_distinct_and_anonymous_upload_cannot_write(self):
        self.client.logout()
        self.assertEqual(self.installer_post("anonymous", pe_header_fixture()).status_code, 302)
        self.assertEqual(self.files(), [])
        staff = get_user_model().objects.create_user(username="uploader-media", is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="games",
            codename__in=["add_gameversion", "change_gameversion", "view_gameversion"],
        ))
        self.client.force_login(staff)
        response = self.installer_post("sin-permiso", pe_header_fixture())
        self.assertContains(response, "Tu cuenta no puede subir archivos")
        self.assertEqual(self.files(), [])
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="games", codename="upload_installer"))
        self.assertEqual(self.installer_post("pendiente", pe_header_fixture()).status_code, 302)
        version = GameVersion.objects.get()
        self.release(version)
        version.refresh_from_db()
        self.assertEqual(version.status, "draft")
        self.assertEqual(self.client.get(self.url(version)).status_code, 404)

    def test_disk_and_database_failures_remove_temporary_files_and_rollback(self):
        with patch("games.upload_handlers.NamedTemporaryFile", side_effect=OSError("sin espacio")):
            response = self.installer_post("disco-temporal", pe_header_fixture())
        self.assertContains(response, "No se pudo iniciar la subida al disco")
        with patch("games.media_storage.os.link", side_effect=OSError("sin espacio")):
            self.assertEqual(self.installer_post("disco-final", pe_header_fixture()).status_code, 302)
        with patch("games.admin.GameVersionAdmin.log_change", side_effect=RuntimeError("fallo al guardar auditoría")):
            with self.assertRaisesMessage(RuntimeError, "fallo al guardar auditoría"):
                self.installer_post("rollback", pe_header_fixture())
        self.assertFalse(GameVersion.objects.exists())
        self.assertEqual(self.files(), [])

    def test_no_local_delivery_when_disabled(self):
        self.installer_post("qa1", pe_header_fixture())
        version = GameVersion.objects.get()
        self.release(version)
        with override_settings(GAMING_LOCAL_DOWNLOADS=False):
            self.assertEqual(self.client.get(self.url(version)).status_code, 404)
            self.assertNotContains(self.client.get(reverse("games:catalog")), self.url(version))
