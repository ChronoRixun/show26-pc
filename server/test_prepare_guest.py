import hashlib
import json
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

    def test_online_cache_budget_refuses_plain_and_cross_route_images(self):
        plain, retail, runtime = b'plain', b'patched retail libc', b'patched runtime libc'
        def digest(image):
            return hashlib.sha256(image).hexdigest()

        with (
                tempfile.TemporaryDirectory() as directory,
                patch.object(prepare_guest, 'PINNED', {digest(plain)}),
                patch.object(prepare_guest, 'ONLINE_CACHE_SHA256', digest(retail)),
                patch.object(prepare_guest, 'LIBC_FREE_ONLINE_CACHE_SHA256', digest(runtime)),
                patch.object(prepare_guest, 'section_offset', side_effect=ValueError('trust check reached')),
        ):
            root = Path(directory)
            original = root / 'online-plain.exe'
            output = root / 'app-online.exe'
            for use_runtime, pinned in ((False, retail), (True, runtime)):
                for image in (plain, retail, runtime, pinned + b'changed'):
                    with self.subTest(libc_free=use_runtime, image=image):
                        original.write_bytes(image)
                        error = 'trust check reached' if image == pinned else 'unexpected PPSA30630'
                        with self.assertRaisesRegex(ValueError, error):
                            prepare_guest.install_root(original, output, root / 'unused-ca.pem',
                                                       libc_free=use_runtime, online_cache_budget=True)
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
            project = Path(prepare_guest.__file__).resolve().parents[1]
            source = project / 'tools/prepare26.py'
            script = package / 'tools/prepare26.py'
            shutil.copyfile(source, script)
            shutil.copyfile(source.with_name('pkg_metadata26.py'), script.with_name('pkg_metadata26.py'))
            with patch.object(sys, 'path', [str(source.parent), *sys.path]):
                from package26 import describe_patch
                from prepare26 import ONLINE_PATCHES
            manifests = {}
            for name in ONLINE_PATCHES:
                description = describe_patch(project / 'anykyty/patches' / name)
                packaged = package / 'patches' / Path(name).with_suffix('.json')
                packaged.parent.mkdir(exist_ok=True)
                packaged.write_bytes(description)
                manifests[packaged.name] = hashlib.sha256(description).hexdigest()
            env = dict(os.environ, TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
            # The archived 0.1.4 runtime predates the optional box-score hook.
            run = """\
import runpy
import sys
from pathlib import Path

script, dump, output = map(Path, sys.argv[1:4])
setup = runpy.run_path(str(script))
setup['prepare'](dump, output, setup['BUILD'], setup['RUNTIME'] / 'libs',
                 None, False, box_score_names=False, libc_free=sys.argv[4] == 'runtime')
"""
            for route in ('retail', 'runtime'):
                with self.subTest(libc=route):
                    output = package / f'game-{route}'
                    result = subprocess.run(
                        [package / 'python/python.exe', '-I', '-c', run, script, Path(app0).resolve(), output, route],
                        cwd=package, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=180,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout.decode('utf-8', errors='replace'))
                    offline = (output / 'app.exe').read_bytes()
                    online = (output / 'app-online.exe').read_bytes()
                    offline_pin = hashlib.sha256(offline).hexdigest()
                    if route == 'retail':
                        self.assertEqual(offline_pin, prepare_guest.APP_SHA256)
                        self.assertIn(b'sce_module/libc.prx (unwrapped) SHA-256', (output / 'prepare.log').read_bytes())
                    else:
                        self.assertIn(offline_pin, prepare_guest.LIBC_FREE_PINNED)
                    stamp = json.loads((output / 'preview26.json').read_bytes())
                    self.assertEqual(stamp['inputs']['patches'], manifests)
                    self.assertIn('app0/FRONTEND/SERVERS.XML', stamp['files'])
                    for name in manifests:
                        manifest = json.loads((package / 'patches' / name).read_bytes())
                        for change in manifest['patch']:
                            rva, length = change['va'] + 0x10000, change['length']
                            offset = prepare_guest.section_offset(offline, rva, length)
                            self.assertEqual(hashlib.sha256(offline[offset:offset + length]).hexdigest(),
                                             change['sha256'])
                            offset = prepare_guest.section_offset(online, rva, length)
                            self.assertEqual(online[offset:offset + length], bytes.fromhex(change['value']))
