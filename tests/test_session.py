"""Windows launcher's temporary changes operate only inside the test directory."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'launcher'))
if sys.platform == 'win32':
    from skyrim_session import TempFiles


@unittest.skipUnless(sys.platform == 'win32', 'Launcher is Windows-only')
class SessionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        game = Path(tmp.name) / 'Skyrim'
        base = game / 'SentientRU'
        self.data = game / 'Data'
        self.profile = Path(tmp.name) / 'profile'
        for folder in (base, self.data, self.profile):
            folder.mkdir(parents=True)
        for name in ('Skyrim.esm', 'Sentient.esp', 'RUTravel.esp', 'SexLab.esm', 'SkyUI.esp', 'FNIS.esp'):
            (self.data / name).touch()
        (base / 'SkyrimLEAIChat.dll').write_bytes(b'test')
        self.original = b'Skyrim.esm\r\nOther.esp\r\n'
        self.plugins = self.profile / 'plugins.txt'
        self.plugins.write_bytes(self.original)
        self.files = TempFiles(base, game, self.profile)

    def test_base_session_leaves_optional_mods_disabled_and_restores_profile(self):
        self.files.start()
        self.assertIn(b'RUTravel.esp', self.plugins.read_bytes())
        self.assertNotIn(b'SexLab.esm', self.plugins.read_bytes())
        self.assertNotIn(b'FNIS.esp', self.plugins.read_bytes())
        self.assertTrue(self.files.targets['plugin'].exists())
        self.files.recover()
        self.assertEqual(self.plugins.read_bytes(), self.original)
        self.assertFalse(self.files.targets['plugin'].exists())
        self.assertFalse((self.profile / 'loadorder.txt').exists())

    def test_optional_session_needs_generated_behaviors(self):
        (self.data / 'RUPrivate.esp').touch()
        with self.assertRaises(RuntimeError):
            self.files.start()
        self.assertEqual(self.plugins.read_bytes(), self.original)
        (self.data / 'Scripts').mkdir()
        (self.data / 'Scripts/FNISVersionGenerated.pex').write_bytes(b'marker')
        self.files.start()
        self.assertIn(b'SexLab.esm', self.plugins.read_bytes())
        self.assertIn(b'RUPrivate.esp', self.plugins.read_bytes())
        self.files.recover()
        self.assertEqual(self.plugins.read_bytes(), self.original)
