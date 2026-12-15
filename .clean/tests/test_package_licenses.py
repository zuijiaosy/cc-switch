"""Exercise the release gate with real archives, without native packaging tools."""

import importlib.util
import struct
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path


CLEAN = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("verify_packages", CLEAN / "scripts/verify-packages.py")
verify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify)
NOTICE = (CLEAN / "site/LICENSE.txt").read_bytes()


class PackageLicenses(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_portable_requires_exact_notice_next_to_executable(self):
        path = self.root / "CC-Switch-v4.0.55-Windows-Portable.zip"
        for member, text in (("lib/LICENSE.txt", NOTICE), ("LICENSE.txt", b"MIT")):
            with self.subTest(member=member):
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("cc-switch.exe", b"fixture")
                    archive.writestr(member, text)
                with self.assertRaisesRegex(ValueError, "LICENSE.txt|modified"):
                    verify.verify_packages(self.root, {path.name}, NOTICE)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("LICENSE.txt", NOTICE)
        self.assertEqual(verify.packaged_notice(path), NOTICE)
        with self.assertRaisesRegex(ValueError, "missing clean packages"):
            verify.verify_packages(self.root, {path.name, "CC-Switch-v4.0.55-macOS.zip"}, NOTICE)

    def test_macos_notice_must_travel_inside_the_app(self):
        path = self.root / "CC-Switch-v4.0.55-macOS.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("LICENSE.txt", NOTICE)
        with self.assertRaisesRegex(ValueError, "Contents/Resources"):
            verify.packaged_notice(path)
        member = "CC Switch.app/Contents/Resources/LICENSE.txt"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(member, NOTICE)
        self.assertEqual(verify.packaged_notice(path), NOTICE)
        updater = path.with_suffix(".tar.gz")
        with tarfile.open(updater, "w:gz") as archive:
            archive.add(CLEAN / "site/LICENSE.txt", arcname="./" + member)
        self.assertEqual(verify.packaged_notice(updater), NOTICE)

    def test_appimage_ignores_squashfs_marker_inside_runtime(self):
        path = self.root / "test.AppImage"
        header = bytearray(128)
        header[:11] = b"\x7fELF\x02\x01\x01\x00AI\x02"
        struct.pack_into("<Q", header, 40, 64)
        struct.pack_into("<HH", header, 58, 64, 1)
        header[80:84] = b"hsqs"
        path.write_bytes(header)
        with self.assertRaisesRegex(ValueError, "runtime boundary"):
            verify.appimage_offset(path)
        path.write_bytes(header + b"hsqs")
        self.assertEqual(verify.appimage_offset(path), 128)
