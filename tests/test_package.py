"""Packaging checks. The default tests do not fetch dependencies."""
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare


class PackageTest(unittest.TestCase):
    def test_manifest(self):
        for key, entry in prepare.SOURCES.items():
            with self.subTest(key=key):
                self.assertTrue(entry['url'].startswith('https://'))
                self.assertRegex(entry['sha256'], '^[0-9a-f]{64}$')
                self.assertTrue((ROOT / key).resolve().is_relative_to(ROOT))

    def test_invalid_cached_file_stops_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / 'sentient.zip').write_bytes(b'wrong version')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                prepare.verified(cache, 'sentient.zip')

    def test_only_runtime_files_extracted(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, dest = Path(tmp) / 'test.zip', Path(tmp) / 'game'
            with ZipFile(package, 'w') as archive:
                archive.writestr('Data/SKSE/Plugins/SkyrimLEAIChat.dll', b'old')
                archive.writestr('fallout3_adapters/normalization.py', b'')
                archive.writestr('.env', b'')
            prepare.unpack(package, dest)
            self.assertTrue((dest / 'fallout3_adapters/normalization.py').is_file())
            self.assertFalse((dest / 'Data').exists())
            self.assertFalse((dest / '.env').exists())

    def test_no_archive_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / 'test.zip'
            with ZipFile(package, 'w') as archive:
                archive.writestr('sentient_core/../../unsafe.py', b'')
            with self.assertRaises(ValueError):
                prepare.unpack(package, Path(tmp) / 'game')
            self.assertFalse((Path(tmp) / 'unsafe.py').exists())
