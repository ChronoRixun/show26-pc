import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import prepare_guest


class PrepareGuestTest(unittest.TestCase):
    def test_mutated_image_reports_digest_and_size_without_creating_output(self):
        pinned = b'MZ' + bytes(510)
        mutated = pinned[:-1] + b'\x01'
        pinned_digest = hashlib.sha256(pinned).hexdigest()
        observed = hashlib.sha256(mutated).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / 'app.exe'
            output = root / 'app-online.exe'
            original.write_bytes(mutated)
            with patch.object(prepare_guest, 'PINNED', {pinned_digest}):
                with self.assertRaisesRegex(
                        ValueError, rf'unexpected PPSA30630 01\.018\.000 AnyKyty executable.*'
                                    rf'SHA-256 {observed}.*{len(mutated)} bytes'):
                    prepare_guest.install_root(original, output, root / 'unused-ca.pem')
            self.assertFalse(output.exists())
            self.assertEqual(original.read_bytes(), mutated)

    def test_libc_free_pin_is_only_accepted_in_experimental_mode(self):
        experimental = b'MZ' + bytes(512)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / 'app.exe'
            output = root / 'app-online.exe'
            original.write_bytes(experimental)
            with patch.object(prepare_guest, 'LIBC_FREE_PINNED', {hashlib.sha256(experimental).hexdigest()}):
                with self.assertRaisesRegex(ValueError, 'unexpected PPSA30630'):
                    prepare_guest.install_root(original, output, root / 'unused-ca.pem')
                with patch.object(prepare_guest, 'section_offset', side_effect=ValueError('trust check reached')):
                    with self.assertRaisesRegex(ValueError, 'trust check reached'):
                        prepare_guest.install_root(original, output, root / 'unused-ca.pem', libc_free=True)
            self.assertFalse(output.exists())


class PackagedPrepareTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'Show 26 setup requires Windows')
    def test_prepare_under_accented_package_and_scratch_paths(self):
        archive = os.environ.get('SHOW26_PREPARE_TEST_ZIP')
        app0 = os.environ.get('SHOW26_PREPARE_TEST_APP0')
        if not archive or not app0:
            self.skipTest('set SHOW26_PREPARE_TEST_ZIP and SHOW26_PREPARE_TEST_APP0')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / 'Configuración Ñandú'
            scratch = root / 'Preparación'
            scratch.mkdir()
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(package)
            shutil.copyfile(prepare_guest.__file__, package / 'server/prepare_guest.py')
            source = Path(prepare_guest.__file__).resolve().parents[1] / 'tools/prepare26.py'
            script = package / 'tools/prepare26.py'
            shutil.copyfile(source, script)
            output = package / 'game'
            env = dict(os.environ, TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
            # The archived 0.1.4 runtime predates the optional box-score hook.
            run = """\
import runpy
import sys
from pathlib import Path

script, dump, output = map(Path, sys.argv[1:])
setup = runpy.run_path(str(script))
setup['prepare'](dump, output, setup['BUILD'], setup['RUNTIME'] / 'libs',
                 None, False, box_score_names=False)
"""
            result = subprocess.run(
                [package / 'python/python.exe', '-I', '-c', run, script, Path(app0).resolve(), output],
                cwd=package, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=180,
            )
            self.assertEqual(result.returncode, 0, result.stdout.decode('utf-8', errors='replace'))
            with (output / 'app.exe').open('rb') as image:
                self.assertEqual(hashlib.file_digest(image, 'sha256').hexdigest(), prepare_guest.APP_SHA256)
            self.assertTrue((output / 'app-online.exe').is_file())
            log = (output / 'prepare.log').read_bytes()
            self.assertIn(b'sce_module/libc.prx (unwrapped) SHA-256', log)
