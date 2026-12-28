from contextlib import redirect_stderr
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import prepare26


def digest(data):
    return hashlib.sha256(data).hexdigest()


class DumpInputsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dump = Path(temp.name) / 'app0'
        for name in (*prepare26.ASSET_DIRS, 'FRONTEND/STATS'):
            (self.dump / name).mkdir(parents=True)
        self.files = {
            'sce_module/libc.prx': b'original libc',
            'ampr_emu.index': b'index',
            'eboot.bin': b'original eboot',
            'FILELIST_PS5.BIN': b'file list',
            'FRONTEND/FACE.DAT': b'original faces',
            'FRONTEND/STATS/PLAYERS_LIVE.BIN': b'original players',
            'sce_sys/param.json': b'{"titleId":"PPSA30630","contentVersion":"01.018.000"}',
        }
        for name, data in self.files.items():
            path = self.dump / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.enterContext(patch.object(prepare26, 'DUMP_SHA256',
                                       {name: digest(data) for name, data in self.files.items()
                                        if name in prepare26.DUMP_SHA256}))
        self.enterContext(patch.object(prepare26, 'EBOOT_SHA256', digest(self.files['eboot.bin'])))

    def test_reference_files_are_accepted(self):
        (self.dump / 'FRONTEND/servers_local.xml').write_bytes(b'replaced by setup')
        (self.dump / 'FRONTEND/STATS/GAMEDATA.BIN').write_bytes(b'junction-only asset')
        prepare26.verify_dump(self.dump)

    def test_automatic_matching_dump_keeps_pinned_path(self):
        self.assertFalse(prepare26.select_libc_mode(self.dump))

    def test_automatic_libc_only_change_selects_runtime(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        self.assertTrue(prepare26.select_libc_mode(self.dump))

    def test_changed_ampr_index_is_accepted_without_switching_libc(self):
        name = 'ampr_emu.index'
        observed = digest(b'PKG-extracted index')
        (self.dump / name).write_bytes(b'PKG-extracted index')
        mode, accepted = prepare26.verified_dump_inputs(self.dump)
        self.assertFalse(mode)
        self.assertEqual(accepted, {name: {
            'sha256': observed,
            'acceptance': f'accepted: {name} differs (not read by this runtime) (found {observed[:12]})',
        }})

        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        self.assertEqual(prepare26.verified_dump_inputs(self.dump), (True, accepted))

    def test_missing_ampr_index_is_refused_in_both_libc_modes(self):
        name = 'ampr_emu.index'
        self.assertIn(f'app0/{name}', prepare26.asset_sources(self.dump)[0])
        (self.dump / name).unlink()
        for libc_free in (False, True):
            with self.subTest(libc_free=libc_free):
                with self.assertRaises(prepare26.DumpMismatch) as rejected:
                    prepare26.verified_dump_inputs(self.dump, libc_free=libc_free)
                self.assertEqual([path for path, _ in rejected.exception.missing], [name])
                self.assertIn(f'Affected files are {name}.', str(rejected.exception))

    def test_automatic_fallback_refuses_each_incompatible_changed_pin(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        for name, data in self.files.items():
            if name in (prepare26.DUMP_LIBC, 'ampr_emu.index'):
                continue
            with self.subTest(name=name):
                try:
                    (self.dump / name).write_bytes(data + b'changed')
                    with self.assertRaises(prepare26.DumpMismatch):
                        prepare26.select_libc_mode(self.dump)
                finally:
                    (self.dump / name).write_bytes(data)

    @unittest.skipUnless(sys.platform == 'win32', 'Show 26 setup requires Windows')
    def test_automatic_wrong_eboot_refused_before_staging(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        (self.dump / 'eboot.bin').write_bytes(b'wrong eboot')
        output = self.dump.parent / 'refused-run'
        argv = ['prepare26.py', str(self.dump), str(output), '--openssl', sys.executable]
        stderr = io.StringIO()
        with (patch.object(sys, 'argv', argv), patch.object(prepare26, 'PACKAGED', False),
              patch.object(prepare26, 'runtime_files') as runtime, redirect_stderr(stderr),
              self.assertRaises(SystemExit) as stopped):
            prepare26.main()
        self.assertEqual(stopped.exception.code, 1)
        runtime.assert_not_called()
        self.assertFalse(output.exists())
        self.assertIn('eboot.bin', stderr.getvalue())

    def test_automatic_fallback_refuses_missing_libc(self):
        (self.dump / prepare26.DUMP_LIBC).unlink()
        with self.assertRaisesRegex(prepare26.DumpMismatch, r'sce_module/libc\.prx'):
            prepare26.select_libc_mode(self.dump)

    def test_automatic_fallback_refuses_missing_eboot(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        (self.dump / 'eboot.bin').unlink()
        with self.assertRaisesRegex(prepare26.DumpMismatch, r'eboot\.bin'):
            prepare26.select_libc_mode(self.dump)

    def test_automatic_fallback_refuses_extra_module(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        (self.dump / 'sce_module/extra.prx').write_bytes(b'extra module')
        with self.assertRaisesRegex(prepare26.DumpMismatch, r'extra\.prx'):
            prepare26.select_libc_mode(self.dump)

    def test_automatic_fallback_still_checks_title_metadata(self):
        (self.dump / prepare26.DUMP_LIBC).write_bytes(b'PKG-extracted libc')
        data = b'{"titleId":"PPSA00000","contentVersion":"01.018.000"}'
        (self.dump / 'sce_sys/param.json').write_bytes(data)
        prepare26.DUMP_SHA256['sce_sys/param.json'] = digest(data)
        with self.assertRaisesRegex(ValueError, r'expected title PPSA30630'):
            prepare26.select_libc_mode(self.dump)

    def test_libc_variants_and_absent_module_directory_are_accepted(self):
        path = self.dump / 'sce_module/libc.prx'
        path.write_bytes(b'different libc')
        with self.assertRaisesRegex(prepare26.DumpMismatch, r'sce_module/libc\.prx'):
            prepare26.verify_dump(self.dump)
        prepare26.verify_dump(self.dump, libc_free=True)
        path.unlink()
        path.parent.rmdir()
        prepare26.verify_dump(self.dump, libc_free=True)

    @unittest.skipUnless(sys.platform == 'win32', 'Show 26 setup requires Windows')
    def test_mixed_dump_cli_shows_short_hashes_and_keeps_full_stderr_details(self):
        # Keep the eboot and version metadata unchanged, as with a partial update.
        changed = {
            'sce_module/libc.prx': b'updated libc',
            'FRONTEND/FACE.DAT': b'updated faces',
            'FRONTEND/STATS/PLAYERS_LIVE.BIN': b'updated players',
            'ampr_emu.index': b'updated index',
        }
        for name, data in changed.items():
            (self.dump / name).write_bytes(data)
        output = self.dump.parent / 'run'
        argv = ['prepare26.py', str(self.dump), str(output), '--openssl', sys.executable]
        stderr = io.StringIO()
        with (patch.object(sys, 'argv', argv), patch.object(prepare26, 'PACKAGED', False),
              patch.object(prepare26, 'runtime_files') as runtime, redirect_stderr(stderr),
              self.assertRaises(SystemExit) as stopped):
            prepare26.main()
        self.assertEqual(stopped.exception.code, 1)
        runtime.assert_not_called()
        self.assertFalse(output.exists())
        lines = stderr.getvalue().splitlines()
        self.assertEqual(lines[-1], (
            "Prepare failed: Your game folder doesn't match the expected unmodified PPSA30630 "
            '01.018.000 copy (sce_module/libc.prx and 2 others). Files: 3 changed. '
            'A differing libc.prx can use the runtime fallback when the other checks pass. '
            f'Affected files are sce_module/libc.prx (found {digest(changed["sce_module/libc.prx"])[:12]}), '
            f'FRONTEND/FACE.DAT (found {digest(changed["FRONTEND/FACE.DAT"])[:12]}), '
            f'FRONTEND/STATS/PLAYERS_LIVE.BIN (found {digest(changed["FRONTEND/STATS/PLAYERS_LIVE.BIN"])[:12]}). '
            'Copy them again from your original game copy, or remove any mods from the game folder, then try again.'
        ))
        details = '\n'.join(lines[:-1])
        for name, data in changed.items():
            if name == 'ampr_emu.index':
                self.assertIn(f'accepted: {name}', details)
                self.assertIn(digest(data), details)
                continue
            self.assertIn(
                f'{name}: expected SHA-256 {digest(self.files[name])}, found SHA-256 {digest(data)}',
                details,
            )

    def test_visible_mismatch_lists_six_files_and_counts_the_rest(self):
        files = {}
        for index in range(8):
            name = f'FRONTEND/fixture-{index}.dat'
            data = f'updated fixture {index}'.encode()
            (self.dump / name).write_bytes(data)
            prepare26.DUMP_SHA256[name] = digest(b'original fixture')
            files[name] = digest(data)
        with self.assertRaises(prepare26.DumpMismatch) as rejected:
            prepare26.verify_dump(self.dump)
        message = str(rejected.exception)
        self.assertIn(', and 2 more. Copy them again', message)
        self.assertEqual(message.count(' (found '), 6)
        for index, (name, observed) in enumerate(files.items()):
            item = f'{name} (found {observed[:12]})'
            self.assertEqual(item in message, index < 6)
            self.assertIn(f'{name}: expected SHA-256 {digest(b"original fixture")}, found SHA-256 {observed}',
                          rejected.exception.details)

    def test_advice_fits_the_problem(self):
        shutil.rmtree(self.dump / 'FLUX')
        with self.assertRaises(prepare26.DumpMismatch) as rejected:
            prepare26.verify_dump(self.dump)
        self.assertIn('Check that the whole game folder was copied', str(rejected.exception))
        self.assertNotIn('Files:', str(rejected.exception))
        (self.dump / 'FLUX').mkdir()
        data = self.files['sce_sys/param.json'].replace(b'01.018.000', b'01.017.000')
        (self.dump / 'sce_sys/param.json').write_bytes(data)
        prepare26.DUMP_SHA256['sce_sys/param.json'] = digest(data)
        with self.assertRaises(prepare26.DumpMismatch) as rejected:
            prepare26.verify_dump(self.dump)
        self.assertTrue(str(rejected.exception).endswith('Choose a copy of PPSA30630 with update 01.018.000.'))

    def test_unpinned_modules_and_frontend_copies_are_refused(self):
        for name in ('sce_module/EXTRA.PRX', 'FRONTEND/EXTRA.DAT'):
            (self.dump / name).write_bytes(b'unknown file')
        for libc_free in (False, True):
            with self.subTest(libc_free=libc_free):
                with self.assertRaisesRegex(ValueError, r'FRONTEND/EXTRA\.DAT.*sce_module/EXTRA\.PRX'):
                    prepare26.verify_dump(self.dump, libc_free=libc_free)

    def test_missing_pinned_input_names_the_file(self):
        (self.dump / 'FRONTEND/FACE.DAT').unlink()
        with self.assertRaisesRegex(ValueError, r'missing required files \(FRONTEND/FACE\.DAT\)'):
            prepare26.verify_dump(self.dump)


@unittest.skipUnless(sys.platform == 'win32', 'Show 26 setup requires Windows')
class RelinkInputsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dump = self.root / 'app0'
        self.scratch = self.root / 'Preparación'
        self.stage = self.root / 'stage'
        for folder in (self.dump, self.scratch, self.stage):
            folder.mkdir(parents=True)
        (self.stage / 'certs').mkdir()
        (self.stage / 'certs/ca.pem').write_bytes(b'fixture CA')
        self.eboot = b'unwrapped eboot fixture'
        self.relinker = self.root / 'relinker.exe'

    def test_legacy_setup_defaults_to_box_score_names_with_an_opt_out(self):
        output = self.scratch / 'run'
        for flags, expected in (([], True), (['--no-box-score-names'], False)):
            with self.subTest(flags=flags):
                argv = ['prepare26.py', str(self.dump), str(output), '--openssl', sys.executable, *flags]
                with (patch.object(sys, 'argv', argv), patch.object(prepare26, 'PACKAGED', False),
                      patch.object(prepare26, 'prepare') as prepare):
                    prepare26.main()
                self.assertIs(prepare.call_args.kwargs['box_score_names'], expected)

    def exercise(self, *, eboot=None, refuse_pe=False, h2h=False, libc_free=True):
        def run(args, *, cwd, stdout, **_kwargs):
            if args[2:3] == (prepare26.extended_path(prepare26.RUNTIME / 'tools/unwrap_self.py'),):
                decoded = (self.eboot if eboot is None else eboot) if args[-1] == 'input.elf' else b'changed libc'
                (cwd / args[-1]).write_bytes(decoded)
            elif args[2:3] == (prepare26.extended_path(prepare26.SERVER / 'prepare_guest.py'),):
                if refuse_pe:
                    stdout.write(b'ValueError: simulated executable fingerprint\n')
                    return subprocess.CompletedProcess(args, 1)
                self.assertEqual((cwd / args[-1]).read_bytes(), b'fixture CA')
                shutil.copyfile(cwd / args[-3], cwd / args[-2])
            elif args[0] == self.relinker:
                self.assertFalse(args[-1].is_absolute())
                self.assertEqual(cwd, self.scratch)
                (cwd / args[-1]).write_bytes(b'fixture image')
                (cwd / args[-1]).with_suffix('.registry.json').write_text('{}', encoding='ascii')
            return subprocess.CompletedProcess(args, 0)

        with (patch.object(prepare26, 'UNWRAPPED_EBOOT_SHA256', digest(self.eboot)),
              patch.object(prepare26, 'combine_manifests'),
              patch('prepare26.subprocess.run', side_effect=run) as runner):
            self.runner = runner
            prepare26.relink_images(self.dump, self.stage, self.scratch, self.relinker, self.root, h2h,
                                    libc_free=libc_free)

    def test_relinks_without_reading_dump_libc(self):
        self.exercise(h2h=True)
        commands = [call.args[0] for call in self.runner.call_args_list]
        unwraps = [args[-1] for args in commands
                   if args[2:3] == (prepare26.extended_path(prepare26.RUNTIME / 'tools/unwrap_self.py'),)]
        self.assertEqual(unwraps, ['input.elf'])
        relinks = [args for args in commands if args[0] == self.relinker]
        self.assertEqual([args[-1].name for args in relinks],
                         ['app.exe', 'online-plain.exe', 'app-h2h.exe', 'menu-plain.exe'])
        self.assertNotIn('--patches', relinks[0])
        self.assertTrue(all('--patches' in args for args in relinks[1:]))
        self.assertTrue(all(len(Path(args[args.index('--patches') + 1]).parts) == 1 for args in relinks[1:]))
        self.assertTrue(all('--skip-sce-module' in args for args in relinks))
        installs = [args for args in commands
                    if args[2:3] == (prepare26.extended_path(prepare26.SERVER / 'prepare_guest.py'),)]
        self.assertIn('--online-cache-budget', installs[0])
        self.assertNotIn('--online-cache-budget', installs[1])
        self.assertFalse((self.stage / 'online-plain.exe').exists())
        self.assertFalse((self.stage / 'online-plain.registry.json').exists())
        self.assertTrue((self.stage / 'app.registry.json').is_file())
        for name in (*prepare26.BASE_IMAGES, *prepare26.H2H_IMAGES):
            self.assertEqual((self.stage / name).read_bytes(), b'fixture image')

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL is required for this check')
    def test_openssl_certificates_are_copied_to_an_extended_destination(self):
        # Pad from the stage path so the destination passes 260 however short TEMP is.
        parent = self.stage / ('d' * max(180, 262 - len(str(self.stage / 'certs'))))
        output = parent / 'certs'
        self.assertGreater(len(str(output)), 260)
        prepare26.extended_path(parent).mkdir()
        self.addCleanup(shutil.rmtree, prepare26.extended_path(parent))
        with patch.object(prepare26, 'PACKAGED', False):
            prepare26.create_certificates(output, self.scratch, shutil.which('openssl'))
        self.assertEqual({path.name for path in prepare26.extended_path(output).iterdir()},
                         set(prepare26.CERT_FILES))

    def test_unexpected_unwrapped_eboot_is_refused_before_relink(self):
        changed = self.eboot + b'!'
        with self.assertRaisesRegex(ValueError, r'unwrapped eboot\.bin differs') as error:
            self.exercise(eboot=changed)
        self.assertNotIn(self.relinker, [call.args[0][0] for call in self.runner.call_args_list])
        self.assertIn(digest(changed), str(error.exception))

    def test_default_refuses_changed_unwrapped_libc_before_relink(self):
        raw = self.dump / prepare26.DUMP_LIBC
        raw.parent.mkdir()
        raw.write_bytes(b'wrapped libc')
        with self.assertRaisesRegex(ValueError, r'sce_module/libc\.prx differs') as error:
            self.exercise(libc_free=False)
        self.assertNotIn(self.relinker, [call.args[0][0] for call in self.runner.call_args_list])
        self.assertIn(digest(b'changed libc'), str(error.exception))

    def test_pe_refusal_keeps_both_eboot_fingerprints(self):
        with self.assertRaisesRegex(ValueError, r'simulated executable fingerprint') as error:
            self.exercise(refuse_pe=True)
        for value in (prepare26.EBOOT_SHA256, digest(self.eboot)):
            self.assertIn(value, str(error.exception))
            self.assertIn(value, (self.stage / 'prepare.log').read_text(encoding='utf-8'))
