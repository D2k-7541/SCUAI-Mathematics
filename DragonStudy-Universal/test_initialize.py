from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from initialize import ROOT, NAMES, init


class SetupTests(unittest.TestCase):
    def test_clean_start_and_repair(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'templates').mkdir()
            for name in NAMES:
                (root / 'templates' / name).write_bytes((ROOT / 'templates' / name).read_bytes())
            self.assertEqual(init(root), list(NAMES))
            (root / 'USER.md').write_text('test user', encoding='utf-8')
            self.assertEqual(init(root), [])
            (root / 'MEMORY.md').unlink()
            self.assertEqual(init(root), ['MEMORY.md'])
            self.assertEqual((root / 'USER.md').read_text(encoding='utf-8'), 'test user')
