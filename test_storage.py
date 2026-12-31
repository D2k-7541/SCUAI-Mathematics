import tempfile
import unittest
import shutil
import zipfile
from pathlib import Path
import storage as s


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.d = self.root/'data'
        if s.PROFILE.startswith('math'):
            for n in s.NAMES:
                (self.root/n).write_text('legacy '+n,'utf8')
            (self.root/s.LEDGER).write_text('{"id":"'+'b'*64+'"}','utf8')
        elif s.PROFILE == 'english':
            self.d.mkdir()
            (self.d/'events.json').write_text('{"version":1,"events":[]}', 'utf8')
            (self.root/'USER.md').write_text('user','utf8')
        else:
            (self.root/'office.local.json').write_text('{}','utf8')
            (self.root/'day-2030-01-01.local.json').write_text('{}','utf8')
        (self.root/'attachments').mkdir()
        (self.root/'attachments'/'图.png').write_bytes(b'123')
        (self.root/'PERSONA.md').write_text('custom','utf8')
        (self.root/'TODAY.json').write_bytes(b'keep')

    def test_move(self):
        s.setup(self.root)
        self.assertEqual((self.root/'TODAY.json').read_bytes(),b'keep')
        self.assertEqual((self.d/'PERSONA.md').read_bytes(),b'custom')
        self.assertEqual((self.d/'attachments/图.png').read_bytes(),b'123')
        self.assertFalse(s.legacy(self.root))
        with zipfile.ZipFile(next((self.root/'backups').glob('*.zip'))) as z:
            self.assertEqual(z.read('PERSONA.md'),b'custom')
        self.assertEqual(s.setup(self.root),[])
        self.assertEqual(len(list((self.root/'backups').glob('*.zip'))),1)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.d,Path(tmp)/'data')
            s.setup(Path(tmp),check=True)

    def test_conflict(self):
        self.d.mkdir(exist_ok=True)
        (self.d/'PERSONA.md').write_bytes(b'other')
        with self.assertRaises(ValueError):
            s.setup(self.root)
        self.assertEqual((self.root/'PERSONA.md').read_bytes(),b'custom')

    def test_version(self):
        s.setup(self.root)
        (self.d/s.META).write_text('{"schema":90,"profile":"future"}','utf8')
        with self.assertRaises(ValueError):
            s.setup(self.root)

    def test_pending(self):
        (self.root/s.PENDING).touch()
        with self.assertRaises(ValueError):
            s.setup(self.root)
        self.assertTrue((self.root/'PERSONA.md').exists())

    def test_corrupt(self):
        s.setup(self.root)
        (self.d/'broken.json').write_bytes(b'{"a":1,"a":2}')
        with self.assertRaises(ValueError):
            s.setup(self.root,check=True)

    def test_optional_persona(self):
        (self.root/'PERSONA.md').unlink()
        s.setup(self.root)
        target = self.d/'PERSONA.md'
        self.assertIn('设置状态：待选择', target.read_text('utf8'))
        for state in ('已询问', '已跳过', '已设置'):
            text = '设置状态：' + state + '\n性格与语气：简洁'
            target.write_text(text, 'utf8')
            s.setup(self.root)
            self.assertEqual(target.read_text('utf8'), text)
