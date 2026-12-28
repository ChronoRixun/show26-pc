"""PKG metadata checks with a synthetic reference app0."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install26
import pkg_metadata26
import prepare26


PARAM = 'sce_sys/param.json'
PLAYGO = 'sce_sys/playgo-chunk.dat'


class PkgMetadataTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dump = self.root / 'app0'
        for folder in (*prepare26.ASSET_DIRS, 'FRONTEND/STATS', 'sce_module'):
            (self.dump / folder).mkdir(parents=True)
        self.param = {
            **pkg_metadata26.PARAM_RUNTIME_FIELDS,
            'localizedParameters': {'defaultLanguage': 'en-US',
                                    'en-US': {'titleName': pkg_metadata26.PARAM_RUNTIME_TITLE}},
            'pubtools': {'submission': True},
        }
        (self.dump / PARAM).write_bytes(json.dumps(self.param, separators=(',', ':')).encode('ascii'))
        self.enterContext(patch.object(pkg_metadata26, 'PARAM_PACKAGE_FIELDS', {
            name: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()
            for name, value in self.param.items() if name not in pkg_metadata26.PARAM_RUNTIME_FIELDS
        }))
        playgo = bytearray(pkg_metadata26.PLAYGO_SIZE)
        struct.pack_into('<4s6xH', playgo, 0, b'plgx', 2)
        for offset, layout, value in pkg_metadata26.PLAYGO_HEADER.values():
            struct.pack_into('<' + layout, playgo, offset, value)
        for index, (_, start, size) in enumerate(pkg_metadata26.PLAYGO_SECTIONS):
            struct.pack_into('<II', playgo, 0xC0 + index * 8, start, size)
        struct.pack_into('<I', playgo, 0x13C, 1)
        struct.pack_into('<HH', playgo, 0x1B0, 0, 1)
        self.playgo = bytes(playgo)
        (self.dump / PLAYGO).write_bytes(self.playgo)
        self.enterContext(patch.object(pkg_metadata26, 'PLAYGO_FIXED_RANGES', tuple(
            (name, start, end, hashlib.sha256(playgo[start:end]).hexdigest())
            for name, start, end, _ in pkg_metadata26.PLAYGO_FIXED_RANGES
        )))
        self.libc = self.dump / prepare26.DUMP_LIBC
        self.libc.write_bytes(b'fixture reference libc')
        eboot = self.dump / 'eboot.bin'
        eboot.write_bytes(b'fixture eboot')
        (self.dump / prepare26.AMPR_INDEX).write_bytes(b'fixture ampr index')
        pins = {name: prepare26.sha256(self.dump / name)
                for name in (PARAM, PLAYGO, 'eboot.bin', prepare26.DUMP_LIBC, prepare26.AMPR_INDEX)}
        self.enterContext(patch.object(prepare26, 'DUMP_SHA256', pins))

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

    def diagnostic(self, *flags):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (patch.object(sys, 'argv', ['prepare26.py', '--diagnose-dump-json', str(self.dump), *flags]),
              patch.object(prepare26, 'setup_run') as setup, redirect_stdout(stdout), redirect_stderr(stderr)):
            code = prepare26.main()
        setup.assert_not_called()
        self.assertEqual(stderr.getvalue(), '')
        line = stdout.getvalue()
        self.assertEqual(line.count('\n'), 1)
        self.assertLessEqual(len(line.encode('ascii')) + 1, 2048)  # Allow the Windows CR in CRLF.
        self.assertTrue(line.startswith('SHOW26_SETUP_DIAGNOSTIC '))
        result = json.loads(line.removeprefix('SHOW26_SETUP_DIAGNOSTIC '))
        self.assertEqual(set(result), {'schema', 'result', 'libc_mode', 'counts', 'files', 'directories', 'param'})
        self.assertEqual(result['schema'], 1)
        self.assertEqual(code, 0 if result['result'] == 'matches' else 1)
        return result, line

    def test_diagnostic_and_prepare_keep_libc_playgo_and_ampr_acceptances(self):
        self.install_variant()
        (self.dump / prepare26.AMPR_INDEX).write_bytes(b'different index')
        self.assertEqual(self.diagnostic()[0]['libc_mode'], 'pinned')
        self.libc.write_bytes(b'different libc')
        report, _ = self.diagnostic()
        self.assertEqual(report['result'], 'matches')
        self.assertEqual(report['libc_mode'], 'runtime')
        self.assertEqual(report['files'], {})
        mode, accepted = prepare26.verified_dump_inputs(self.dump)
        self.assertTrue(mode)
        self.assertEqual(set(accepted), {PARAM, PLAYGO, prepare26.AMPR_INDEX})
        self.assertEqual(accepted[PLAYGO]['min_package_chunks'], 2)

        self.libc.unlink()
        self.assertEqual(self.diagnostic()[0]['files'], {prepare26.DUMP_LIBC: 'missing'})
        self.assertEqual(self.diagnostic('--libc-free')[0]['libc_mode'], 'runtime')
        (self.dump / PLAYGO).unlink()
        self.assertEqual(self.diagnostic('--libc-free')[0]['files'], {PLAYGO: 'missing'})
        (self.dump / prepare26.AMPR_INDEX).unlink()
        self.assertEqual(self.diagnostic('--libc-free')[0]['files'], {PLAYGO: 'missing', prepare26.AMPR_INDEX: 'missing'})

    def test_diagnostic_keeps_combined_issues_and_omits_private_input(self):
        private = 'fixture-private-user'
        self.dump = self.dump.rename(self.root / private)
        self.libc = self.dump / prepare26.DUMP_LIBC
        self.libc.write_bytes(b'different libc')
        (self.dump / 'eboot.bin').write_bytes(b'changed eboot')
        (self.dump / PLAYGO).unlink()
        (self.dump / 'BOOT').rmdir()
        self.param.update(titleId='PPSA99999', contentVersion='09.999.999', appVersion='01.018.000',
                          packageInstall={'data': f'https://example.invalid/{private}'})
        self.write_param()
        for index in range(200):
            (self.dump / f'FRONTEND/{private}-{index}.dat').touch()
        report, line = self.diagnostic()
        self.assertEqual(report, {
            'schema': 1, 'result': 'refused', 'libc_mode': None,
            'counts': {'changed': 3, 'missing': 1, 'unreadable': 0, 'unexpected': 200},
            'files': {prepare26.DUMP_LIBC: 'changed', 'eboot.bin': 'changed', PARAM: 'changed', PLAYGO: 'missing'},
            'directories': {'BOOT': 'missing'},
            'param': {'status': 'identity_mismatch', 'identity': {
                'title_id': 'mismatch', 'content_version': 'mismatch', 'app_version': 'match', 'version_conflict': True,
            }},
        })
        for private_value in (private, 'PPSA99999', '09.999.999', 'https:', 'packageInstall'):
            self.assertNotIn(private_value, line)
        self.assertEqual(self.diagnostic('--libc-free')[0]['counts']['changed'], 2)
        with self.assertRaises(prepare26.DumpMismatch) as error:
            prepare26.verified_dump_inputs(self.dump)
        self.assertIn('Content version and app version disagree.', str(error.exception))
        self.assertIn('other checks pass', str(error.exception))

    def test_diagnostic_distinguishes_bad_metadata_from_read_errors(self):
        path = self.dump / PARAM
        raw = path.read_bytes()
        for data, status in (
            (b'{"fixture-private-key":0,"fixture-private-key":1}', 'malformed'),
            (b'\xff', 'malformed'),
            (b'[]', 'invalid_fields'),
            (b' ' * (pkg_metadata26.PARAM_MAX_BYTES + 1), 'oversized'),
        ):
            with self.subTest(status=status, size=len(data)):
                path.write_bytes(data)
                report, line = self.diagnostic()
                self.assertEqual(report['param'], {'status': status, 'identity': None})
                self.assertNotIn('fixture-private-key', line)
                with self.assertRaises(prepare26.DumpMismatch) as error:
                    prepare26.verified_dump_inputs(self.dump)
                self.assertNotIn('fixture-private-key', error.exception.details + str(error.exception))
        path.unlink()
        report, _ = self.diagnostic()
        self.assertEqual(report['param']['status'], 'missing')
        self.assertEqual(report['counts']['missing'], 1)
        path.write_bytes(raw)
        read_metadata = prepare26.read_dump_metadata

        def read(path, limit):
            if path.name == 'param.json':
                raise PermissionError('fixture-private-path')
            return read_metadata(path, limit)

        with patch.object(prepare26, 'read_dump_metadata', side_effect=read):
            (self.dump / 'eboot.bin').write_bytes(b'changed eboot')
            report, line = self.diagnostic()
            self.assertEqual(report['param']['status'], 'unreadable')
            self.assertEqual(report['files'], {PARAM: 'unreadable', 'eboot.bin': 'changed'})
            self.assertEqual(report['counts'], {'changed': 1, 'missing': 0, 'unreadable': 1, 'unexpected': 0})
            self.assertNotIn('fixture-private-path', line)

    def test_diagnostic_uses_checked_identity_fields_only(self):
        cases = (
            ({'titleId': 'PPSA99999'}, 'identity_mismatch', ('mismatch', 'match', 'missing', False)),
            ({'contentVersion': '09.999.999'}, 'identity_mismatch', ('match', 'mismatch', 'missing', False)),
            ({'contentVersion': '09.999.999', 'titleId': ['/fixture/private'], 'attribute': False},
             'invalid_fields', ('invalid', 'mismatch', 'missing', False)),
            ({'contentVersion': '9' * 512, 'appVersion': '01.018.000'},
             'invalid_fields', ('match', 'invalid', 'match', False)),
            ({'appVersion': '09.999.999'}, 'identity_mismatch', ('match', 'match', 'mismatch', True)),
            ({'appVersion': '01.018.000', 'originContentVersion': '09.999.999'}, None, None),
        )
        for edits, status, identity in cases:
            with self.subTest(fields=list(edits)), patch.dict(self.param, edits):
                self.write_param()
                param = self.diagnostic()[0]['param']
                if status is None:
                    self.assertIsNone(param)
                else:
                    self.assertEqual(param, {
                        'status': status,
                        'identity': dict(zip(('title_id', 'content_version', 'app_version', 'version_conflict'), identity)),
                    })

    @unittest.skipUnless(sys.platform == 'win32', 'Show 26 setup requires Windows')
    def test_normal_legacy_and_managed_prepare_keep_refusal_channel(self):
        (self.dump / 'eboot.bin').write_bytes(b'different eboot')
        (self.dump / PLAYGO).unlink()
        for managed in (False, True):
            with self.subTest(managed=managed):
                output = self.root / ('managed' if managed else 'legacy') / 'run'
                argv = ['prepare26.py', str(self.dump), str(output), '--openssl', sys.executable]
                if managed:
                    argv += ['--update-in-place', '--import-cache', str(output.parent / 'imports')]
                stdout, stderr = io.StringIO(), io.StringIO()
                with (patch.object(sys, 'argv', argv), patch.object(prepare26, 'PACKAGED', False),
                      patch.object(prepare26, 'runtime_files') as runtime, redirect_stdout(stdout),
                      redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped):
                    prepare26.main()
                runtime.assert_not_called()
                self.assertEqual(stopped.exception.code, 1)
                self.assertEqual(stdout.getvalue(), '')
                lines = stderr.getvalue().splitlines()
                self.assertTrue(lines[-1].startswith('Prepare failed:'))
                self.assertIn('Files: 1 changed, 1 missing. ', lines[-1])
                self.assertIn('eboot.bin: expected SHA-256 ', lines[0])
                self.assertIn(f'{PLAYGO}: expected SHA-256 ', lines[1])
                self.assertFalse((output.parent / 'selection.json').exists())
                self.assertFalse(output.exists())

    def test_standalone_cli_framing_and_usage(self):
        script = Path(prepare26.__file__).resolve()
        root = self.root / 'wrong app0'
        command = [sys.executable, '-E', '-B', str(script), '--diagnose-dump-json', str(root)]
        refused = subprocess.run(command, capture_output=True)
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(refused.stderr, b'')
        sentinel, data = refused.stdout.split(b' ', 1)
        self.assertEqual(sentinel, b'SHOW26_SETUP_DIAGNOSTIC')
        self.assertEqual(json.loads(data)['result'], 'refused')
        self.assertEqual(set(json.loads(data)['files']), set(prepare26.DIAGNOSTIC_FILES))
        self.assertEqual(data.splitlines(), [data.rstrip(b'\r\n')])
        self.assertLessEqual(len(refused.stdout), 2048)
        self.assertFalse(root.exists())
        invalid = subprocess.run([*command, '--fetch-cards'], capture_output=True)
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, b'')
        self.assertNotIn(b'wrong app0', invalid.stderr)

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
