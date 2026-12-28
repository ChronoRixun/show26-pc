import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

import filelist26
import prepare26

PIN = prepare26.DUMP_SHA256[prepare26.FILE_LIST]
FIXED = (('CHANGELIST.TXT', 131), ('PS5/SCE_MODULE/LIBC.PRX', 99), ('eboot.bin', 7))
FILES = {
    'BOOT/CONFIG.TXT': 3, 'CROSS/AI/TABLE.BIN': 10, 'FLUX/LIGHT.JSON': 4, 'FRONTEND/EQUIPMENT/BATS.DAT': 5,
    'FRONTEND/STATS/PLAYERS.BIN': 6, 'PS4/CREATEPLAYER/HEAD.PS4': 8, 'PS5/UI/FRONTEND/MENU.LANG_EN': 12,
    'PS5/UI/FRONTEND/OTHER.LANG_EN': 13,
}


class FileListTest(unittest.TestCase):
    def setUp(self):
        self.dump = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='Show 26 é '))) / 'app0'
        for name, size in FILES.items():
            self.write(name, size)
        self.write('PS5/SCE_MODULE/LIBC.PRX', 50)  # decrypted, so not the published size
        (self.dump / 'sce_sys').mkdir()
        (self.dump / 'eboot.bin').write_bytes(b'decrypted')
        groups = {}
        for row in sorted(FILES.items()):
            groups.setdefault(filelist26.folder_of(row[0]), []).append(row)
        self.enterContext(patch.object(filelist26, 'FIXED', FIXED))
        self.enterContext(patch.object(filelist26, 'FOLDERS', {
            name: (len(rows), zlib.crc32(repr(rows).encode())) for name, rows in groups.items()}))
        self.stock = filelist26.encode(FILES)
        self.pin = hashlib.sha256(self.stock).hexdigest()
        self.list = self.dump / prepare26.FILE_LIST
        self.list.write_bytes(self.stock)
        self.enterContext(patch.object(prepare26, 'DUMP_SHA256', {prepare26.FILE_LIST: self.pin}))

    def write(self, name, size):
        path = self.dump / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'x' * size)

    def verify(self):
        """verify_dump ends with a title check that these fixtures do not need."""
        with patch.object(prepare26, 'DUMP_SHA256', {prepare26.FILE_LIST: self.pin, prepare26.PARAM: hashlib.sha256(
                self.param()).hexdigest()}):
            return prepare26.verify_dump(self.dump)

    def param(self):
        data = b'{"titleId":"%s","contentVersion":"%s"}' % (prepare26.TITLE.encode(), prepare26.VERSION.encode())
        (self.dump / prepare26.PARAM).write_bytes(data)
        return data

    def refusal(self):
        with self.assertRaises(prepare26.DumpMismatch) as raised:
            self.verify()
        with self.assertRaisesRegex(ValueError, 'cannot be rebuilt'):
            prepare26.file_list_source(self.dump)
        return str(raised.exception)

    def test_format(self):
        self.assertTrue(self.stock.startswith(b'11\x00133\x00BOOT/CONFIG.TXT\x003\x00\rCHANGELIST.TXT\x00131\x00\r'))
        self.assertTrue(self.stock.endswith(b'\reboot.bin\x007\x00\r'))

    def test_original_list_is_used_as_it_is(self):
        with patch.object(filelist26, 'game_files') as scan:
            self.assertEqual(self.verify(), {})
            self.assertEqual(prepare26.file_list_source(self.dump), self.list)
        scan.assert_not_called()

    def test_changed_lists_are_replaced_only_in_the_prepared_run(self):
        for changed in (b'', b'not a list', self.stock.replace(b'\r', b'\r\n'), self.stock.replace(b'\x0010\x00', b'\x0011\x00'),
                        b'\xff' * 100, self.stock[:60]):
            with self.subTest(changed=changed[:20]):
                self.list.write_bytes(changed)
                before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.dump.rglob('*')
                          if p.is_file() and p.name != 'param.json'}
                accepted = self.verify()[prepare26.FILE_LIST]
                self.assertEqual(accepted['sha256'], hashlib.sha256(changed).hexdigest())
                self.assertIn('rebuilt from your game files', accepted['acceptance'])
                source = prepare26.file_list_source(self.dump)
                self.assertFalse(source.is_relative_to(self.dump))
                self.assertEqual(source.read_bytes(), self.stock)
                self.assertEqual({p: (p.stat().st_mtime_ns, p.read_bytes()) for p in before}, before)

    def test_staged_run_gets_the_original_list(self):
        self.list.write_bytes(b'changed')
        (self.dump / 'ampr_emu.index').write_bytes(b'index')
        with (tempfile.TemporaryDirectory() as run, patch.object(prepare26, 'create_junction')):
            prepare26.stage_assets(self.dump, Path(run))
            self.assertEqual((Path(run) / 'app0' / prepare26.FILE_LIST).read_bytes(), self.stock)
        self.assertEqual(self.list.read_bytes(), b'changed')

    def test_letter_case_and_windows_files_do_not_matter(self):
        (self.dump / 'CROSS/AI/TABLE.BIN').rename(self.dump / 'CROSS/AI/Table.bin')
        self.write('PS5/UI/Thumbs.db', 9)
        self.write('FRONTEND/desktop.ini', 9)
        self.write('FRONTEND/servers_local.xml', 9)
        self.assertEqual(filelist26.rebuild(filelist26.game_files(self.dump), self.pin), self.stock)

    def test_modified_game_names_files_when_the_list_still_knows_them(self):
        self.write('PS5/UI/FRONTEND/MENU.LANG_EN', 20)
        self.write('PS5/UI/FRONTEND/NEW.LANG_EN', 2)
        (self.dump / 'PS4/CREATEPLAYER/HEAD.PS4').unlink()
        self.list.write_bytes(self.stock + b'x')
        message = self.refusal()
        self.assertIn('PS5/UI/FRONTEND/MENU.LANG_EN (wrong size)', message)
        self.assertIn('PS5/UI/FRONTEND/NEW.LANG_EN (added)', message)
        self.assertIn('PS4/CREATEPLAYER/HEAD.PS4 (missing)', message)
        self.assertNotIn(str(self.dump), message)

    def test_modified_game_with_a_matching_new_list_names_the_folder(self):
        self.write('PS5/UI/FRONTEND/NEW.LANG_EN', 2)
        self.list.write_bytes(filelist26.encode(filelist26.game_files(self.dump)))
        self.assertIn('PS5/UI/FRONTEND (3 files, the original has 2)', self.refusal())
        (self.dump / 'PS5/UI/FRONTEND/NEW.LANG_EN').unlink()
        self.write('PS5/UI/FRONTEND/MENU.LANG_EN', 20)
        self.list.write_bytes(filelist26.encode(filelist26.game_files(self.dump)))
        self.assertIn('PS5/UI/FRONTEND (a changed file)', self.refusal())

    def test_long_reports_are_shortened(self):
        for number in range(9):
            self.write(f'CROSS/AI/EXTRA{number}.BIN', 1)
        self.list.write_bytes(b'')
        self.assertIn('and 4 more', filelist26.describe(filelist26.game_files(self.dump), self.stock))


class OriginalFileListTest(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(len(filelist26.FIXED), 18)
        self.assertEqual(sum(count for count, _ in filelist26.FOLDERS.values()) + 18, 113064)

    @unittest.skipUnless(os.environ.get('SHOW26_TEST_DUMP'), 'set SHOW26_TEST_DUMP to the app0 directory for read-only checks')
    def test_own_game_folder(self):
        dump = Path(os.environ['SHOW26_TEST_DUMP'])
        rows = filelist26.game_files(dump)
        data = filelist26.rebuild(rows, PIN)
        self.assertEqual(data, (dump / prepare26.FILE_LIST).read_bytes())
        self.assertEqual(filelist26.differences(rows, data), ([], []))
