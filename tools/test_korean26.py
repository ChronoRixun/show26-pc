import base64
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import korean26

sha = lambda data: hashlib.sha256(data).hexdigest()
b64 = lambda data: base64.b64encode(data).decode()


class KoreanImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='Show 26 한 ')))
        self.dump, self.pack = self.tmp / 'app0', self.tmp / 'mods' / 'korean'
        self.game = {
            'PS5/UI/GAME/GAME.LANG_EN': b'english text', 'PS5/UI/GAME/GAME.TEX': bytes(range(100)),
            'PS5/LIVECONTENT/LIVE.TEX': b'0123456789' * 10, 'PS5/PRESENTATION/SPRESDATA.SPF': b'a player is hurt today',
            'PS5/AUDIO/PXP.SKX': b'sound', 'FILELIST_PS5.BIN': b'list',
        }
        for name, data in self.game.items():
            (self.dump / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dump / name).write_bytes(data)
        self.members, self.rows = {korean26.FONT_LICENSE: b'OFL', 'apply.bat': b'never run'}, []
        korean = '한국어'.encode()
        self.payload('PS5/UI/GAME/GAME.LANG_EN', korean)
        self.payload('FILELIST_PS5.BIN', b'changed list')
        tex = bytearray(self.game['PS5/UI/GAME/GAME.TEX'])
        tex[10:13], tex[13:15], tex[97:100] = b'abc', b'de', b'end'
        self.delta('PS5/UI/GAME/GAME.TEX', 'image_delta', bytes(tex), 'edits', [
            {'offset': '10', 'old': b64(b'\n\x0b\x0c'), 'new': b64(b'abc')}, {'offset': '13', 'new': b64(b'de')},
            {'offset': '97', 'new': b64(b'end')}])
        self.delta('PS5/LIVECONTENT/LIVE.TEX', 'image_relayout', b'NEW' + b'0123456789' * 2 + b'!', 'ops', [
            {'kind': 'data', 'data': b64(b'NEW')}, {'kind': 'copy', 'source_offset': '50', 'length': '20', 'sha256': '0' * 64},
            {'kind': 'data', 'data': b64(b'!')}])
        self.delta('PS5/PRESENTATION/SPRESDATA.SPF', 'presentation_delta', b'a PLAYER is hurt today', 'edits', [
            {'kind': 'presentation_text', 'offset': '2', 'new': b64(b'PLAYER'), 'preimages': []}])
        self.delta('PS5/AUDIO/PXP.SKX', 'delta', b'SOUND', 'edits', [])
        self.results = {'PS5/UI/GAME/GAME.LANG_EN': korean, 'PS5/UI/GAME/GAME.TEX': bytes(tex),
                        'PS5/LIVECONTENT/LIVE.TEX': b'NEW' + b'0123456789' * 2 + b'!',
                        'PS5/PRESENTATION/SPRESDATA.SPF': b'a PLAYER is hurt today'}

    def payload(self, name, data):
        self.members['payload/' + name] = data
        self.rows.append({'file': name, 'kind': 'payload', 'payload': 'payload/' + name, 'output_sha256': sha(data),
                          'output_size': len(data)})

    def delta(self, name, kind, result, key, steps):
        member = f'deltas/{len(self.members)}.json'
        self.members[member] = json.dumps({'file': name, 'output_sha256': sha(result), key: steps}).encode()
        self.rows.append({'file': name, 'kind': kind, 'delta': member, 'delta_sha256': sha(self.members[member]),
                          'output_sha256': sha(result), 'output_size': len(result)})

    def archive(self, root='KR_066_FINAL/', **changes):
        manifest = b'\xef\xbb\xbf' + json.dumps({'files': self.rows}).encode()
        self.enterContext(patch.object(korean26, 'MANIFEST_SHA256', sha(manifest)))
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            for name, content in {**self.members, 'manifest.json': manifest, **changes}.items():
                if content is not None:
                    archive.writestr(root + name, content)
        return data

    def build(self, archive=None):
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.dump.rglob('*') if p.is_file()}
        try:
            return korean26.build(archive or self.archive(), self.dump, self.pack, progress=lambda text: None)
        finally:
            self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.dump.rglob('*') if p.is_file()}, before)

    def refused(self, message, archive=None, *, reason):
        with self.assertRaisesRegex(ValueError, message) as caught:
            self.build(archive)
        self.assertEqual(korean26.reason_for(caught.exception), reason)
        self.assertFalse(self.pack.exists())
        self.assertEqual(list(self.pack.parent.iterdir()) if self.pack.parent.exists() else [], [])

    def test_pack_holds_exact_results_and_credits(self):
        self.assertEqual(self.build()[0], 4)
        for name, data in self.results.items():
            self.assertEqual((self.pack / name).read_bytes(), data, name)
        pack = json.loads((self.pack / 'pack.json').read_text(encoding='utf-8'))
        self.assertEqual(pack['game'], 'show26')
        # The launcher knows the pack by these three and a corrected one by its revision.
        self.assertEqual((pack['name'], pack['author'], pack['version']),
                         ('Korean PS5 community translation (통합 한글패치 066)', 'Korean PS5 community', '066'))
        self.assertIs(type(pack['korean26_revision']), int)
        self.assertGreaterEqual(pack['korean26_revision'], 2)
        self.assertEqual({row['path'] for row in pack['files']}, set(self.results))
        files = {p.relative_to(self.pack).as_posix() for p in self.pack.rglob('*') if p.is_file()}
        self.assertEqual(files, {*self.results, 'pack.json', 'CREDITS.txt', korean26.FONT_LICENSE})
        self.assertIn('Galmuri by Lee Minseo', (self.pack / 'CREDITS.txt').read_text(encoding='utf-8'))

    def test_a_correction_changes_only_its_bytes_and_is_checked(self):
        name, right = 'PS5/UI/GAME/GAME.TEX', bytearray(self.results['PS5/UI/GAME/GAME.TEX'])
        right[50] = 0
        with patch.dict(korean26.CORRECTIONS, {name: (((50, 50, 0),), sha(right))}):
            self.build()
        self.assertEqual((self.pack / name).read_bytes(), bytes(right))
        for wrong in (((50, 51, 0),), sha(right)), (((50, 50, 0),), '0' * 64):
            self.pack = self.tmp / 'mods-2' / 'korean'
            with self.subTest(wrong[1][:4]), patch.dict(korean26.CORRECTIONS, {name: wrong}):
                self.refused('not as expected|correction of', reason='other')

    def test_zip_without_a_wrapper_folder_works(self):
        self.build(self.archive(root=''))
        self.assertTrue(self.pack.is_dir())

    def test_other_versions_and_changed_zips_are_refused(self):
        archive = self.archive()
        with patch.object(korean26, 'MANIFEST_SHA256', '0' * 64):
            self.refused('not the supported Korean translation', archive, reason='other-version')
        self.refused('GAME.LANG_EN in the ZIP is damaged', self.archive(**{'payload/PS5/UI/GAME/GAME.LANG_EN': b'x' * 9}), reason='zip-damaged')
        self.refused('is missing from the ZIP', self.archive(**{'payload/PS5/UI/GAME/GAME.LANG_EN': None}), reason='zip-damaged')
        self.refused('LICENSE_Galmuri.txt is missing', self.archive(**{korean26.FONT_LICENSE: None}), reason='zip-damaged')

    def test_changed_or_missing_game_files_are_named(self):
        file = self.dump / 'PS5/UI/GAME/GAME.TEX'
        file.write_bytes(b'z' * 100)
        self.refused('your game file PS5/UI/GAME/GAME.TEX is not the original one', reason='game-not-original')
        file.write_bytes(b'z')
        self.refused('GAME.TEX is shorter than the original', reason='game-not-original')
        file.unlink()
        self.refused('your game folder has no PS5/UI/GAME/GAME.TEX', reason='game-not-original')

    def test_unsafe_places_and_paths_are_refused(self):
        self.pack.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'already exists') as caught:
            self.build()
        self.assertEqual(caught.exception.reason, 'target-exists')
        self.pack = self.dump / 'PS5/korean'
        with self.assertRaisesRegex(ValueError, 'outside the game folder'):
            self.build()
        self.pack = self.tmp / 'other' / 'pack'
        for name in ('../x.txt', '/x.txt', 'C:/x.txt', 'a\\b.txt', 'a//b.txt'):
            with self.subTest(name=name):
                self.assertFalse(korean26.safe_name(name))
        self.rows[0]['file'] = '../outside.txt'
        self.refused('unsafe path', reason='other')

    def test_command_survives_a_console_without_korean_letters(self):
        archive = self.tmp / '한글.zip'
        archive.write_bytes(self.archive().getvalue())
        script = ('import sys; sys.path.insert(0, sys.argv.pop(1)); import korean26; '
                  'korean26.MANIFEST_SHA256 = sys.argv.pop(1); korean26.main()')
        for pack, code, text in ((self.pack / '한국어', 0, 'Built 4 files'), (self.pack / '한국어', 1, 'already exists')):
            result = subprocess.run(
                [sys.executable, '-B', '-c', script, str(Path(korean26.__file__).parent), korean26.MANIFEST_SHA256,
                 str(archive), str(self.dump), str(pack)],
                capture_output=True, env={**os.environ, 'PYTHONIOENCODING': 'cp1252'})
            output = (result.stdout + result.stderr).decode('cp1252')
            self.assertEqual(result.returncode, code, output)
            self.assertIn(text, output)
            self.assertNotIn('Traceback', output)
            if not code:        # the launcher reads these lines
                self.assertRegex(output, r'(?m)^Building the Korean translation: \d+%\r?$')
                self.assertIn('Building the Korean translation: 100%', output)
            self.assertEqual(result.stderr.decode('cp1252').splitlines()[1:], ['[korean26] reason=target-exists'] if code else [])

    def test_full_disk_is_reported_before_work(self):
        with patch.object(korean26.shutil, 'disk_usage') as usage:
            usage.return_value.free = 10
            self.refused('not enough free space', reason='no-space')

    def test_reasons_of_other_errors(self):
        self.pack.parent.mkdir(parents=True)
        with self.assertRaises(zipfile.BadZipFile) as caught:
            self.build(io.BytesIO(b'no ZIP'))
        self.assertEqual(korean26.reason_for(caught.exception), 'zip-damaged')
        with patch.object(korean26, 'write_result', side_effect=OSError(errno.ENOSPC, 'No space left on device')):
            with self.assertRaises(OSError) as caught:
                self.build()
        self.assertEqual(korean26.reason_for(caught.exception), 'no-space')
        self.assertEqual(korean26.reason_for(PermissionError(errno.EACCES, 'in use')), 'other')
        (self.dump / 'PS5').rename(self.dump / 'PS4')
        with self.assertRaises(ValueError) as caught:
            korean26.build(self.archive(), self.dump, self.pack)
        self.assertEqual(korean26.reason_for(caught.exception), 'game-folder')


if __name__ == '__main__':
    unittest.main()
