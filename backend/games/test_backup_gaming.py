from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TestCase, override_settings

from .management.commands.backup_gaming import backup_files
from .media_storage import MediaError, asset_path, digest_file, media_directory
from .models import Game, GameCover, GameVersion, Platform


class ManagedBackupTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="gaming-backup-test-")
        self.addCleanup(work.cleanup)
        root = Path(work.name).resolve()
        config = override_settings(GAMING_STORAGE_ROOT=root / "active")
        config.enable()
        self.addCleanup(config.disable)
        self.backup = root / "backup"
        self.game = Game.objects.create(name="Juego de prueba", slug="juego-de-prueba")

    def test_copies_historical_cover_and_leaves_unreferenced_files_in_place(self):
        directory = media_directory("covers", create=True)
        orphan = directory / "sin-referencia.png"
        orphan.write_bytes(b"sin referencia")
        cover = GameCover.objects.create(game=self.game, suffix="png", file_size=8)
        source = asset_path(cover.pk, cover.suffix)
        source.write_bytes(b"historia")
        entries = backup_files(self.backup)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["bytes"], cover.file_size)
        self.assertEqual(entry["sha256"], digest_file(source))
        self.assertEqual((self.backup / entry["path"]).read_bytes(), b"historia")
        self.assertTrue(orphan.is_file())

    def test_refuses_same_size_installer_with_different_checksum(self):
        from uuid import uuid4

        platform = Platform.objects.create(name="Windows", code="windows")
        version = GameVersion.objects.create(
            game=self.game, platform=platform, version="1.0", installer_key=uuid4(),
            file_size=4, sha256="0" * 64, installer_name="prueba.exe",
            uploaded_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        media_directory("installers", create=True)
        asset_path(version.installer_key, "exe").write_bytes(b"test")
        with self.assertRaisesRegex(MediaError, "SHA-256"):
            backup_files(self.backup)
        self.assertFalse(self.backup.exists())
