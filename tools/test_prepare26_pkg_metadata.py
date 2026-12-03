"""PKG metadata tests against a read-only reference dump selected by SHOW26_TEST_DUMP."""

from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

import install26
import prepare26


PARAM = 'sce_sys/param.json'
PLAYGO = 'sce_sys/playgo-chunk.dat'
REFERENCE = os.environ.get('SHOW26_TEST_DUMP')


@unittest.skipUnless(REFERENCE, 'set SHOW26_TEST_DUMP to the pinned reference app0')
class PkgMetadataTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dump = self.root / 'app0'
        for folder in (*prepare26.ASSET_DIRS, 'FRONTEND/STATS', 'sce_module'):
            (self.dump / folder).mkdir(parents=True)
        for name in (PARAM, PLAYGO):
            shutil.copyfile(Path(REFERENCE) / name, self.dump / name)
            self.assertEqual(prepare26.sha256(self.dump / name), prepare26.DUMP_SHA256[name])
        self.libc = self.dump / prepare26.DUMP_LIBC
        self.libc.write_bytes(b'fixture reference libc')
        eboot = self.dump / 'eboot.bin'
        eboot.write_bytes(b'fixture eboot')
        pins = {name: prepare26.sha256(self.dump / name) for name in (PARAM, PLAYGO, 'eboot.bin', prepare26.DUMP_LIBC)}
        self.enterContext(patch.object(prepare26, 'DUMP_SHA256', pins))
        self.param = json.loads((self.dump / PARAM).read_bytes())
        self.playgo = (self.dump / PLAYGO).read_bytes()

    def write_param(self):
        (self.dump / PARAM).write_text(json.dumps(self.param, indent=1, sort_keys=True), encoding='utf-8')

    def install_variant(self):
        self.param['packageInstall'] = {'source': 'synthetic PKG'}
        self.write_param()
        self.edit_playgo(0x0A, 1, size=400)

    def edit_playgo(self, offset, value, *, size=None):
        data = bytearray(self.playgo[:size])
        struct.pack_into('<H', data, offset, value)
        (self.dump / PLAYGO).write_bytes(data)

    def test_json_format_and_package_metadata_are_accepted(self):
        self.write_param()
        self.assertIn('serialization', prepare26.verify_dump(self.dump)[PARAM]['acceptance'])
        self.param['packageInstall'] = {'source': 'synthetic PKG'}
        self.param['pubtools']['submission'] = False
        self.write_param()
        line = prepare26.verify_dump(self.dump)[PARAM]['acceptance']
        self.assertIn('packageInstall', line)
        self.assertIn('pubtools', line)

    def test_runtime_metadata_changes_name_the_field(self):
        for field, value in (
            ('titleId', 'PPSA00000'), ('contentVersion', '01.019.000'),
            ('contentId', 'other content'), ('appVersion', '01.019.000'),
            ('attribute', 0), ('attribute3', 0), ('applicationCategoryType', False),
            ('downloadDataSize', 0), ('userDefinedParam1', 1),
            ('kernel', {'flexibleMemorySize': 16 * 1024}),
            ('localizedParameters', {'en-US': {'titleName': 'Other title'}}),
        ):
            with self.subTest(field=field), patch.dict(self.param, {field: value}):
                self.write_param()
                with self.assertRaises(prepare26.DumpMismatch) as rejected:
                    prepare26.select_libc_mode(self.dump, libc_free=True)
                observed = prepare26.sha256(self.dump / PARAM)
                self.assertIn(f'{PARAM}: {field}', rejected.exception.details)
                self.assertIn(f'found SHA-256 {observed}', rejected.exception.details)
                self.assertIn(f'{PARAM} (found {observed[:12]})', str(rejected.exception))
                self.assertIn(field, str(rejected.exception))

    def test_json_rejected_by_either_runtime_reader_is_refused(self):
        raw = (self.dump / PARAM).read_bytes()
        for extra, problem in (
            (b'"titleId":"OTHER",', 'duplicate key'),
            (b'"pkg":"\\ud800",', 'surrogate'),
            (b'"pkg":NaN,', 'NaN'),
            (b'"pkg":1e999,', 'number'),
            (b'"pkg":' + b'[' * 66 + b'0' + b']' * 66 + b',', 'nesting'),
        ):
            with self.subTest(problem=problem):
                (self.dump / PARAM).write_bytes(b'{' + extra + raw[1:])
                with self.assertRaises(prepare26.DumpMismatch) as rejected:
                    prepare26.verify_dump(self.dump)
                self.assertIn(problem, rejected.exception.details)

    def test_playgo_minor_revision_preserves_table(self):
        self.edit_playgo(6, 1)
        self.assertIn('layout differs beyond the runtime-read header (minor revision 0 -> 1)',
                      prepare26.verify_dump(self.dump)[PLAYGO]['acceptance'])

    def test_playgo_accepts_400_byte_pkg_variant(self):
        data = self.playgo[:400]
        (self.dump / PLAYGO).write_bytes(data)
        observed = hashlib.sha256(data).hexdigest()
        self.assertEqual(prepare26.verify_dump(self.dump)[PLAYGO], {
            'sha256': observed,
            'acceptance': f'accepted: {PLAYGO} differs; layout differs beyond the runtime-read header '
                          f'(table length is 400 bytes, reference is 464) (found {observed[:12]})',
        })

    def test_playgo_accepts_one_chunk_and_reports_count_in_copy_details(self):
        self.edit_playgo(0x0A, 1, size=400)
        observed = prepare26.sha256(self.dump / PLAYGO)
        record = prepare26.verify_dump(self.dump)[PLAYGO]
        self.assertEqual(record['sha256'], observed)
        self.assertIn('chunk count 1', record['acceptance'])
        self.assertIn('reference is 2', record['acceptance'])
        self.assertIn('enumerating 2 local chunks', record['acceptance'])
        self.assertEqual(record['min_package_chunks'], 2)
        self.assertIn(f'(found {observed[:12]})', record['acceptance'])

    def test_playgo_accepts_larger_nonzero_counts(self):
        for count in (3, 65535):
            with self.subTest(count=count):
                self.edit_playgo(0x0A, count)
                record = prepare26.verify_dump(self.dump)[PLAYGO]
                self.assertIn(f'chunk count {count}', record['acceptance'])
                self.assertNotIn('min_package_chunks', record)

    def test_playgo_accepts_both_magics_at_inclusive_size_limits(self):
        for magic in (b'plgx', b'plgo'):
            for size in (12, 1024 * 1024):
                with self.subTest(magic=magic, size=size):
                    header = struct.pack('<4s6xH', magic, 2)
                    (self.dump / PLAYGO).write_bytes(header.ljust(size, b'\0'))
                    line = prepare26.verify_dump(self.dump)[PLAYGO]['acceptance']
                    self.assertIn(f'table length is {size} bytes', line)

    def test_playgo_reports_runtime_header_match_for_alternate_magic(self):
        (self.dump / PLAYGO).write_bytes(b'plgo' + self.playgo[4:])
        line = prepare26.verify_dump(self.dump)[PLAYGO]['acceptance']
        self.assertTrue(line.startswith(f'accepted: {PLAYGO} differs; runtime-read header matches (chunk count 2)'))

    def test_playgo_reports_layout_differences_without_refusing(self):
        for offset, value, problem in (
            (0x13C, 0xFF, 'chunk 1 label offset'),
            (0x150, 65, 'chunk 0 label'), (0x1B2, 9, 'scenario chunk IDs'),
            (0xC0, 0xFFFF, 'chunk records'),
        ):
            with self.subTest(problem=problem):
                self.edit_playgo(offset, value)
                line = prepare26.verify_dump(self.dump)[PLAYGO]['acceptance']
                self.assertIn(f'layout differs beyond the runtime-read header ({problem}', line)

    def test_playgo_refuses_bad_magic_zero_count_and_short_header(self):
        for value, problem in (
            (b'junk' + self.playgo[4:], 'magic at 0x00 must be plgx or plgo'),
            (self.playgo[:10] + b'\0\0' + self.playgo[12:], 'chunk count at 0x0a: expected at least 1, found 0'),
            (self.playgo[:11], 'truncated PlayGo header (expected at least 12 bytes, found 11)'),
        ):
            with self.subTest(problem=problem, size=len(value)):
                (self.dump / PLAYGO).write_bytes(value)
                with self.assertRaises(prepare26.DumpMismatch) as rejected:
                    prepare26.verify_dump(self.dump)
                self.assertIn(f'{PLAYGO}: {problem}', rejected.exception.details)

    def test_oversize_metadata_reports_hash_of_complete_file(self):
        limit = 1024 * 1024
        (self.dump / PLAYGO).write_bytes(self.playgo.ljust(limit + 1, b'\0') + b'oversize')
        observed = prepare26.sha256(self.dump / PLAYGO)
        with self.assertRaises(prepare26.DumpMismatch) as rejected:
            prepare26.verify_dump(self.dump)
        self.assertIn(f'{PLAYGO} (found {observed[:12]})', str(rejected.exception))
        self.assertIn(f'file exceeds {limit} bytes', str(rejected.exception))
        self.assertIn(f'found SHA-256 {observed}', rejected.exception.details)

    def test_libc_selection_with_accepted_metadata(self):
        self.install_variant()
        self.assertFalse(prepare26.select_libc_mode(self.dump))
        self.assertTrue(prepare26.select_libc_mode(self.dump, libc_free=True))
        self.libc.write_bytes(b'fixture PKG libc')
        self.assertTrue(prepare26.select_libc_mode(self.dump))
        self.libc.unlink()
        with self.assertRaises(prepare26.DumpMismatch):
            prepare26.select_libc_mode(self.dump)
        self.assertTrue(prepare26.select_libc_mode(self.dump, libc_free=True))

    def test_mixed_refusal_keeps_accepted_metadata_in_copy_details(self):
        self.install_variant()
        self.libc.write_bytes(b'fixture PKG libc')
        (self.dump / 'eboot.bin').write_bytes(b'changed fixture eboot')
        with self.assertRaises(prepare26.DumpMismatch) as rejected:
            prepare26.select_libc_mode(self.dump)
        for name in (PARAM, PLAYGO):
            self.assertIn(f'accepted: {name}', rejected.exception.details)
            self.assertIn(prepare26.sha256(self.dump / name), rejected.exception.details)
        self.assertCountEqual([name for name, _ in rejected.exception.changed], [prepare26.DUMP_LIBC, 'eboot.bin'])

    def test_preparation_input_key_tracks_the_exact_accepted_bytes(self):
        build = self.root / 'build'
        relinker = build / 'core/relinker/relinker.exe'
        relinker.parent.mkdir(parents=True)
        relinker.touch()
        with (patch.object(prepare26, 'PACKAGED', False), patch.object(prepare26, 'runtime_files', return_value={}),
              redirect_stdout(io.StringIO()) as output):
            def get_inputs():
                inputs, _, _ = prepare26.preparation_inputs(
                    self.dump, build, build, False, render_1080p=False, box_score_names=False, libc_free=False,
                )
                return inputs

            reference = get_inputs()
            self.install_variant()
            self.libc.write_bytes(b'fixture PKG libc')
            first = get_inputs()
            self.edit_playgo(0x0A, 2, size=400)
            two_chunks = get_inputs()
            self.edit_playgo(0x0A, 1, size=400)
            (self.dump / PARAM).write_bytes((self.dump / PARAM).read_bytes() + b'\n')
            second = get_inputs()
        self.assertNotIn('dump_metadata', reference)
        self.assertTrue(first['libc_free'])
        self.assertEqual(first['dump_metadata'][PLAYGO]['min_package_chunks'], 2)
        self.assertNotIn('min_package_chunks', two_chunks['dump_metadata'][PLAYGO])
        self.assertNotEqual(install26.fingerprint(first), install26.fingerprint(two_chunks))
        self.assertNotEqual(install26.fingerprint(first), install26.fingerprint(second))
        prepare26.record_metadata_acceptances(self.root, second)
        log = (self.root / 'prepare.log').read_text(encoding='utf-8')
        for name in (PARAM, PLAYGO):
            observed = hashlib.sha256((self.dump / name).read_bytes()).hexdigest()
            record = second['dump_metadata'][name]
            self.assertEqual(record['sha256'], observed)
            self.assertTrue(record['acceptance'].endswith(f' (found {observed[:12]})'))
            self.assertIn(record['acceptance'], output.getvalue())
            self.assertNotIn(observed, output.getvalue())
            self.assertIn(f'{record["acceptance"]} [SHA-256 {observed}]', log)
