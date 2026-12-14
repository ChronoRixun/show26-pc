"""End-to-end tests on hand-built LANG v2 data, independent of the codec."""

import csv
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).with_name('lang26.py')
TARGET = 'PS5/UI/FRONTEND/FRONTEND.LANG_EN'


def fixture():
    # Two primary rows, plus a secondary row sharing the first string.
    pool = 32 + 2 * 16 + 24
    first = b'Play ^b1^ %s\0'
    second = b'A long\tlabel\n"quoted"\0'
    descriptor = pool + len(first) + len(second)
    return b''.join((
        struct.pack('<QQIIII', 32, 64, 2, 1, descriptor + 16, 2),
        struct.pack('<QQ', 5, pool),
        struct.pack('<QQ', 0x100000009, pool + len(first)),
        struct.pack('<QQQ', 5, pool, descriptor),
        first, second, bytes(range(16)),
    ))


class LangTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stock = self.root / 'stock.LANG_EN'
        self.tsv = self.root / 'edit.tsv'
        self.output = self.root / 'new.LANG_EN'
        self.pack = self.root / 'My pack'
        self.stock.write_bytes(fixture())

    def cli(self, *args, error=None):
        result = subprocess.run([sys.executable, '-B', TOOL, *args], cwd=self.root,
                                capture_output=True, text=True, encoding='utf-8')
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def write_edits(self, *rows):
        with self.tsv.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(['id', 'text'])
            writer.writerows(rows)

    def rows(self):
        with self.tsv.open(encoding='utf-8', newline='') as stream:
            return list(csv.reader(stream, delimiter='\t'))

    def test_unchanged_exact_round_trip_and_quoted_tsv(self):
        self.cli('export', self.stock, self.tsv)
        self.assertEqual(self.rows(), [
            ['id', 'text'], ['p:00000005', 'Play ^b1^ %s'],
            ['p:100000009', 'A long\tlabel\n"quoted"'], ['s:00000005', 'Play ^b1^ %s'],
        ])
        self.cli('import', self.stock, self.tsv, self.output)
        self.assertEqual(self.output.read_bytes(), fixture())
        self.assertEqual(set(self.root.iterdir()), {self.stock, self.tsv, self.output})

    def test_longer_shorter_accents_and_unchanged_shared_secondary(self):
        longer = '¡Jugar mañana! ^b1^ %s'
        shorter = 'Sí'
        self.write_edits(('p:00000005', longer), ('p:100000009', shorter))
        self.cli('import', self.stock, self.tsv, self.output)
        result = self.output.read_bytes()
        self.assertEqual(struct.unpack_from('<I', result, 24)[0], len(result))
        self.assertEqual(result[64:len(fixture())], fixture()[64:])
        for slot, text in ((40, longer), (56, shorter)):
            offset, = struct.unpack_from('<Q', result, slot)
            self.assertEqual(result[offset:].split(b'\0', 1)[0], text.encode())
        self.assertEqual(self.stock.read_bytes(), fixture())
        self.tsv.unlink()
        self.cli('export', self.output, self.tsv)
        self.assertEqual([row[1] for row in self.rows()[1:]], [longer, shorter, 'Play ^b1^ %s'])

    def test_pack_contains_only_edited_file_and_show26_manifest(self):
        self.write_edits(('p:100000009', 'Más'))
        self.cli('import', self.stock, self.tsv, self.output)
        self.cli('pack', self.output, self.pack, '--path', TARGET, '--stock', self.stock)
        manifest = self.pack / 'pack.json'
        metadata = json.loads(manifest.read_text(encoding='utf-8'))
        self.assertEqual(metadata['game'], 'show26')
        entry, = metadata['files']
        self.assertEqual(entry['path'], TARGET)
        asset = self.pack / entry['source']
        self.assertEqual(asset.read_bytes(), self.output.read_bytes())
        self.assertNotEqual(asset.read_bytes(), fixture())
        self.assertEqual({p for p in self.pack.rglob('*') if p.is_file()}, {asset, manifest})

    def test_optional_stock_comparison_and_explicit_ps4_path(self):
        self.cli('export', self.stock, self.tsv)
        self.cli('import', self.stock, self.tsv, self.output)
        self.cli('pack', self.output, self.pack, '--path', TARGET, '--stock', self.stock,
                 error='nothing changed')
        self.assertFalse(self.pack.exists())
        target = 'PS4/UI/SAMPLE.LANG_ES'
        self.cli('pack', self.output, self.pack, '--path', target)
        entry, = json.loads((self.pack / 'pack.json').read_bytes())['files']
        self.assertEqual(entry['path'], target)
        self.assertEqual((self.pack / entry['source']).read_bytes(), fixture())

    def test_pack_requires_safe_app0_lang_destination(self):
        self.cli('pack', self.stock, self.pack, error='--path')
        for path in ('PS5/../bad.LANG_EN', '/PS5/bad.LANG_EN', 'PS5/a\\b.LANG_EN',
                     'PS5//a.LANG_EN', 'PS5/NUL.LANG_EN', 'PS5/a:bad.LANG_EN',
                     'UI/example.LANG_EN', 'PS5/thing.TEX', 'PS5/a.LANG_', 'PS5/./a.LANG_EN',
                     'PS5/' + 'é' * 240 + '.LANG_EN'):
            with self.subTest(path=path):
                self.cli('pack', self.stock, self.pack, '--path', path, error='--path')
                self.assertFalse(self.pack.exists())

    def test_invalid_edits_do_not_write_output(self):
        row = ('p:100000009', 'Sí')
        for rows, error in (
            ([row, row], 'duplicate'), ([('unknown', 'x')], 'unknown'),
            ([('s:00000005', 'Changed ^b1^ %s')], 'secondary'),
            ([('p:00000005', 'Play %s')], 'markers'), ([('p:100000009', 'a\0b')], 'NUL'),
        ):
            with self.subTest(rows=rows):
                self.write_edits(*rows)
                self.cli('import', self.stock, self.tsv, self.output, error=error)
                self.assertFalse(self.output.exists())

    def test_malformed_lang_and_existing_outputs(self):
        self.write_edits(('p:100000009', 'edit'))
        self.cli('import', self.stock, self.tsv, self.stock, error='exists')
        self.assertEqual(self.stock.read_bytes(), fixture())
        self.pack.mkdir()
        (self.pack / 'keep').write_bytes(b'keep')
        self.cli('pack', self.stock, self.pack, '--path', TARGET, error='empty')
        self.assertEqual(list(self.pack.iterdir()), [self.pack / 'keep'])
        self.stock.write_bytes(fixture()[:-1])
        self.cli('export', self.stock, self.output, error='header')
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
