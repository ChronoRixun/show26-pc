import hashlib
import io
import json
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import switch_save26 as tool

TITLE = b'Test Player, Test Team Shortstop May 1, 2026'


def career(tables=b'T1', data=b''):
    """A synthetic career of the real size with three description blocks."""
    body = tool.CAREER_HEAD + tables + b'[DATA]' + data + b'[DESC]T2[DATA][DESC]T3[DATA]'
    return body + bytes(tool.CAREER_SIZE - len(body))


def layout_of(raw):
    return tool.layout_hash(raw)[1]


def make_switch(folder, name='CARR0000000000000A01', raw=None, title=TITLE, info_hash=None):
    raw = career() if raw is None else raw
    packed = zlib.compress(raw, 9)
    slot = Path(folder) / name
    slot.mkdir(parents=True)
    digest = info_hash if info_hash is not None else hashlib.sha256(packed).digest()
    (slot / 'SAVEINFO').write_bytes(title.ljust(tool.TITLE_SIZE, b'\0') + b'\x84\xbf\x07\x6b\0\0\0\0' + digest)
    (slot / 'SAVE_000').write_bytes(packed)
    return slot, packed


class SwitchSaveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.switch = self.root / 'switch'
        self.savedata = self.root / 'savedata'
        self.savedata.mkdir()
        self.layout = patch.object(tool, 'LAYOUT_SHA256', layout_of(career()))
        self.layout.start()

    def tearDown(self):
        self.layout.stop()
        self.temp.cleanup()

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = tool.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_converts_into_a_new_slot_with_title_meta_and_the_same_save(self):
        slot, packed = make_switch(self.switch)
        code, out, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual((code, err), (0, ''), out)
        new = self.savedata / slot.name
        self.assertEqual(sorted(p.name for p in new.iterdir()), ['META', 'SAVE_000', 'TITLE'])
        self.assertEqual((new / 'TITLE').read_bytes(), TITLE + b'\0')
        self.assertEqual((new / 'META').read_bytes(), hashlib.sha256(packed).digest())
        self.assertEqual((new / 'SAVE_000').read_bytes(), packed)
        self.assertEqual([p.name for p in self.savedata.iterdir()], [slot.name])  # no staging left

    def test_converts_every_career_in_a_save_folder_and_ignores_other_saves(self):
        make_switch(self.switch, 'CARR0000000000000A01')
        make_switch(self.switch, 'CARR0000000000000A02')
        (self.switch / 'SETT00000000364F5B42').mkdir()
        self.assertEqual(self.run_tool('convert', self.switch, self.savedata)[0], 0)
        self.assertEqual(sorted(p.name for p in self.savedata.iterdir()), ['CARR0000000000000A01', 'CARR0000000000000A02'])

    def test_never_replaces_an_existing_slot(self):
        slot, _ = make_switch(self.switch)
        mine = self.savedata / slot.name
        mine.mkdir()
        (mine / 'SAVE_000').write_bytes(b'my own career')
        code, out, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual((code, err), (0, ''))
        self.assertIn(f'Already there, not changed: {slot.name} (the save there is a different one)', out)
        self.assertIn('Done: 0 added, 1 already there.', out)
        self.assertEqual([p.name for p in mine.iterdir()], ['SAVE_000'])
        self.assertEqual((mine / 'SAVE_000').read_bytes(), b'my own career')

    def test_running_again_adds_only_the_missing_career(self):
        first, _ = make_switch(self.switch, 'CARR0000000000000A01')
        self.assertEqual(self.run_tool('convert', self.switch, self.savedata)[0], 0)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (self.savedata / first.name).iterdir()}
        make_switch(self.switch, 'CARR0000000000000A02')
        code, out, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual((code, err), (0, ''))
        self.assertIn(f'Already there, not changed: {first.name}\n', out)
        self.assertIn('Done: 1 added, 1 already there.', out)
        self.assertTrue((self.savedata / 'CARR0000000000000A02' / 'SAVE_000').is_file())
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (self.savedata / first.name).iterdir()}, before)

    def test_leftover_of_the_second_career_stops_before_the_first_is_written(self):
        make_switch(self.switch, 'CARR0000000000000A01')
        make_switch(self.switch, 'CARR0000000000000A02')
        blocker = self.savedata / '.CARR0000000000000A02.partial'
        blocker.mkdir()
        code, out, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual(code, 1)
        self.assertIn('No career was added', err)
        self.assertNotIn('Added', out)
        self.assertEqual(list(self.savedata.iterdir()), [blocker])

    def test_a_later_write_error_names_what_was_added(self):
        make_switch(self.switch, 'CARR0000000000000A01')
        make_switch(self.switch, 'CARR0000000000000A02')
        real = tool.write_slot

        def second_fails(savedata, name, *rest):
            if name.endswith('0A02'):
                raise OSError('disk full')
            return real(savedata, name, *rest)

        with patch.object(tool, 'write_slot', second_fails):
            code, out, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual(code, 1)
        self.assertIn('Added', out)
        self.assertIn('disk full. Already added: CARR0000000000000A01.', err)
        self.assertNotIn('No career was added', err)
        self.assertTrue((self.savedata / 'CARR0000000000000A01' / 'SAVE_000').is_file())

    def test_one_bad_career_stops_before_anything_is_written(self):
        make_switch(self.switch, 'CARR0000000000000A01')
        make_switch(self.switch, 'CARR0000000000000A02', info_hash=bytes(32))
        code, _, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual(code, 1)
        self.assertIn('does not match the hash', err)
        self.assertEqual(list(self.savedata.iterdir()), [])

    def test_json_result_for_the_launcher(self):
        make_switch(self.switch, 'CARR0000000000000A01')
        make_switch(self.switch, 'CARR0000000000000A02')
        (self.savedata / 'CARR0000000000000A02').mkdir()
        results = []
        for command in (('check', self.switch), ('convert', self.switch, self.savedata), ('convert', self.switch, self.savedata)):
            code, out, err = self.run_tool('--json', *command)
            self.assertEqual((code, err, out.count('\n')), (0, '', 1))
            data = json.loads(out)
            self.assertEqual((data['schema'], data['ok'], data['error']), (1, True, None))
            self.assertEqual([row['title'] for row in data['careers']], [TITLE.decode()] * 2)
            results.append([row['result'] for row in data['careers']])
        self.assertEqual(results, [['ok', 'ok'], ['added', 'different-save-there'], ['already-there', 'different-save-there']])

    def test_json_error_keeps_the_exit_code(self):
        make_switch(self.switch, info_hash=bytes(32))
        code, out, err = self.run_tool('--json', 'convert', self.switch, self.savedata)
        data = json.loads(out)
        self.assertEqual((code, err, data['ok'], data['careers']), (1, '', False, []))
        self.assertIn('does not match the hash', data['error'])

    def test_check_writes_nothing(self):
        make_switch(self.switch)
        code, out, _ = self.run_tool('check', self.switch)
        self.assertEqual(code, 0)
        self.assertIn('OK CARR0000000000000A01: ' + TITLE.decode(), out)
        self.assertEqual(list(self.savedata.iterdir()), [])

    def test_refuses_damaged_or_foreign_saves(self):
        cases = {
            'hash': dict(info_hash=bytes(32)),
            'size': dict(raw=career()[:-1]),
            'format': dict(raw=b'LE93' + career()[4:]),
            'tables': dict(raw=career(tables=b'T1-other')),
            'title': dict(title=b''),
        }
        for label, kwargs in cases.items():
            with self.subTest(label):
                folder = self.root / label
                slot, _ = make_switch(folder, **kwargs)
                with self.assertRaises(tool.SaveError):
                    tool.read_switch_career(slot)

    def test_refuses_extra_data_after_the_stream_and_oversized_files(self):
        slot, packed = make_switch(self.switch)
        (slot / 'SAVE_000').write_bytes(packed + b'x')
        info = (slot / 'SAVEINFO').read_bytes()
        (slot / 'SAVEINFO').write_bytes(info[:-32] + hashlib.sha256(packed + b'x').digest())
        with self.assertRaises(tool.SaveError):
            tool.read_switch_career(slot)
        with patch.object(tool, 'MAX_PACKED', len(packed) - 1), self.assertRaises(tool.SaveError):
            tool.read_switch_career(slot)

    def test_refuses_wrong_names_and_a_missing_savedata_folder(self):
        slot, _ = make_switch(self.switch, 'CARR0000000000000A01')
        with self.assertRaises(tool.SaveError):
            tool.read_switch_career(slot.rename(self.switch / 'SETT00000000364F5B42'))
        make_switch(self.root / 'again')
        self.assertEqual(self.run_tool('convert', self.root / 'again', self.root / 'missing')[0], 1)
        self.assertFalse((self.root / 'missing').exists())

    def test_leftover_staging_folder_blocks_the_write(self):
        slot, _ = make_switch(self.switch)
        (self.savedata / f'.{slot.name}.partial').mkdir()
        code, _, err = self.run_tool('convert', self.switch, self.savedata)
        self.assertEqual(code, 1)
        self.assertIn('left from an earlier attempt', err)
        self.assertFalse((self.savedata / slot.name).exists())


if __name__ == '__main__':
    unittest.main()
