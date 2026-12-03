"""Windows fixtures for prepare26's staged carry-over."""

from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import carry26
import package26
import prepare26


@unittest.skipUnless(sys.platform == 'win32', 'Show 26 prepare requires Windows')
class CarryOverTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dump = self.root / 'synthetic-content'
        self.dump.mkdir()
        self.sentinel = self.put(self.dump, 'sentinel.bin', b'synthetic dump content')
        self.source = self.root / 'previous' / 'run'
        self.output = self.root / 'next' / 'run'
        self.stamp = self.put(self.source, prepare26.STAMP, b'')
        self.set_version('0.1.4')
        self.args = SimpleNamespace(
            dump=self.dump, output=self.output, carry_from=self.source, carry_check=False,
            package_version='0.1.5', fetch_cards=False, fetch_card_art=False, openssl=None,
            h2h=False, render_1080p=False, box_score_names=False,
        )
        build = self.root / 'build'
        self.put(build, 'core/relinker/relinker.exe', b'')
        self.args.build = build
        self.start_patch('prepare26.shutil.which', return_value=sys.executable)
        self.start_patch('prepare26.verify_dump')
        self.start_patch('prepare26.runtime_files', return_value={})
        self.start_patch('prepare26.stage_assets', side_effect=self.assets)
        self.start_patch('prepare26.create_certificates', side_effect=self.certificates)
        self.start_patch('prepare26.relink_images', side_effect=self.images)

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    @staticmethod
    def put(root, path, data):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def set_version(self, package_version):
        self.stamp.write_text(json.dumps({'inputs': {
            'title': prepare26.TITLE, 'version': prepare26.VERSION, 'eboot_sha256': prepare26.EBOOT_SHA256,
            'package_version': package_version,
        }}), encoding='utf-8')

    def assets(self, dump, stage):
        from _winapi import CreateJunction

        for relative in prepare26.RUN_SUPPORT[1:]:
            self.put(stage, relative, b'')
        CreateJunction(str(dump), str(stage / 'app0' / 'FRONTEND' / 'STATS'))

    def certificates(self, certs, *_):
        for name in prepare26.CERT_FILES:
            self.put(certs, name, b'')

    def images(self, _dump, stage, *_, libc_free=False):
        for name in (*prepare26.BASE_IMAGES, *(() if libc_free else (prepare26.GUEST_LIBC,))):
            self.put(stage, name, b'')

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob('*') if p.is_file()}

    def advisory(self):
        self.args.carry_check = True
        out = StringIO()
        try:
            with redirect_stdout(out):
                status = prepare26.carry_run(self.args)
        finally:
            self.args.carry_check = False
        return status, json.loads(out.getvalue())

    def copy(self):
        with redirect_stdout(StringIO()):
            return prepare26.carry_run(self.args)

    def test_played_run_copies_only_allowlist(self):
        state = b'{"version":1}'
        self.start_patch('carry26.validate_dd', side_effect=lambda path, _: self.assertEqual(path.read_bytes(), state))
        payloads = {
            '_sd/savedata/OPTIONS/SAVE_000': b'opaque native payload',
            '_sd/savedata.param': bytes(carry26.PARAM_SIZE), '_sd/savedata.blocks': b'16384\n',
            '_sd_mem/u1/slot0.bin': b'base',
            '_sd_mem/u1/slot0.journal': b'APS5MJN1' + struct.pack('<QQ', 1, 1) + b'x',
            '_sd_backup/savedata/save/F': b'backup', '_sd_backup/savedata/save.param': bytes(carry26.PARAM_SIZE),
            '_trophy/1_0.txt': b'1 4321\n', '_trophy/1_0.stats.txt': b'3000000000 2\n',
            'data/custom.bin': b'data', 'user/home/00000001/profile': b'user',
            'dd-state.json': state, 'unlock-all-cards.json': b'{"unlock_all_cards":false}',
            'download0/PA_SAVE.BIN': b'pa', 'download0/PXP_SAVE.BIN': b'pxp',
            'download0/PXP_RF_SAVE.BIN': b'pxprf', 'download0/PLAYER_ACCOUNTID.DAT': b'id',
            'download0/LG.DAT': b'lg', 'download0/2_123A_1': b'account',
            'download0/GRANT_123A_1': b'grant', 'download0/INV_123A': b'inventory',
            'download0/AUDIOUNLOCKABLES_123A.DAT': b'audio', 'download0/ARENALOGOCACHE': b'logo',
            'download0/ARENAUNIFORMS/HOME/uniform': b'home',
            'download0/ARENAUNIFORMS/AWAY/hash': b'away', 'download0/Unknown/keep': b'unknown',
        }
        dropped = [
            'download0/Ui_Download/art', 'download0/Debug/log', 'download0/TEXTURE_CACHE.XML',
            'download0/PLAYER_DEFAULT_ROSTERS.ZIP', 'download0/PLAYER_LIVE_ROSTERS.ZIP',
            'app0/payload', '_PipelineCache/shader', 'temp0/replay', 'user/av_contents/content_tmp/scratch',
            'peer/_sd/peer', 'cpu-reports/raw', 'card-art/art.zip', 'logs/old.log', '.dd-state-abandoned',
        ]
        for path, value in payloads.items():
            self.put(self.source, path, value)
        for path in dropped:
            self.put(self.source, path, b'excluded')
        self.put(self.source, carry26.LOCK, b'')
        before = self.snapshot(self.source)
        status, check = self.advisory()
        self.assertEqual(status, 0, check)
        self.assertFalse(self.output.parent.exists())
        self.assertEqual(self.copy(), 0)
        actual = json.loads((self.output / carry26.RECEIPT).read_text(encoding='utf-8'))
        self.assertEqual(check, actual)
        self.assertEqual(actual['unclassified_download0'], ['download0/Unknown/keep'])
        self.assertEqual({f['path']: f['size'] for f in actual['files']}, {p: len(b) for p, b in payloads.items()})
        for path, value in payloads.items():
            self.assertEqual((self.output / path).read_bytes(), value)
        for path in dropped:
            self.assertFalse((self.output / path).exists(), path)
        self.assertEqual(self.snapshot(self.source), before)

    def test_missing_saves_and_missing_lock(self):
        before = self.snapshot(self.source)
        status, check = self.advisory()
        self.assertEqual(status, 0, check)
        self.assertEqual(check['files'], [])
        self.assertFalse(self.output.parent.exists())
        self.assertEqual(self.snapshot(self.source), before)
        self.assertEqual(self.copy(), 0)
        receipt = json.loads((self.output / carry26.RECEIPT).read_text(encoding='utf-8'))
        self.assertTrue(receipt['transient_source_lock'])
        self.assertEqual(self.snapshot(self.source), before)

    def test_transient_lock_blocks_play26_and_is_removed(self):
        code = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from play26 import lock_lane
try:
    with lock_lane(Path(sys.argv[2])):
        pass
except (OSError, ValueError):
    sys.exit(41)
"""
        command = [sys.executable, '-B', '-c', code, str(prepare26.ROOT / 'tools'), str(self.source)]
        with carry26.source_lock(self.source) as transient:
            self.assertTrue(transient)
            self.assertEqual(subprocess.run(command).returncode, 41)
        self.assertFalse((self.source / carry26.LOCK).exists())
        self.assertEqual(subprocess.run(command).returncode, 0)

    def test_locked_source(self):
        from play26 import lock_lane

        with lock_lane(self.source):
            status, receipt = self.advisory()
            self.assertEqual(status, 1)
            self.assertIn('already playing', receipt['reason'])
            with self.assertRaisesRegex(carry26.Refused, 'already playing'):
                self.copy()
        self.assertFalse(self.output.parent.exists())

    def test_refuses_recovery_and_dd_temporary_only(self):
        for name in sorted(carry26.RECOVERY) + ['.dd-state-leftover']:
            with self.subTest(name=name):
                item = self.put(self.source, name, b'')
                status, receipt = self.advisory()
                self.assertEqual(status, 1)
                self.assertRegex(receipt['reason'], 'interrupted|temporary')
                item.unlink()
        interrupted = self.put(self.source, '_sd/savedata.blocks.tmp.1.2', b'')
        with self.assertRaisesRegex(carry26.Refused, 'interrupted'):
            self.copy()
        self.assertTrue(interrupted.is_file())
        self.assertFalse(self.output.exists())

    def test_refuses_invalid_native_marker(self):
        self.put(self.source, '_sd/savedata.param', b'outdated')
        status, receipt = self.advisory()
        self.assertEqual(status, 1)
        self.assertIn('parameter size', receipt['reason'])

    def test_refuses_invalid_and_future_dd_states(self):
        sys.path.insert(0, str(prepare26.SERVER))
        self.addCleanup(sys.path.remove, str(prepare26.SERVER))
        self.start_patch('dd.load_players', return_value={})
        self.start_patch('dd.load_catalogue', return_value=({}, {}, None))
        self.start_patch('dd.load_clubs', return_value={})
        for state, reason in ((b'{broken', 'JSONDecodeError'), (b'{"version":2}', 'unknown local'),
                              (b'{"version":true}', 'unknown local'), (b'{}', 'KeyError')):
            with self.subTest(state=state):
                self.put(self.source, 'dd-state.json', state)
                status, receipt = self.advisory()
                self.assertEqual(status, 1)
                self.assertIn(reason, receipt['reason'])
                self.assertFalse(self.output.exists())

    def test_refuses_hardlink_and_junction_and_preserves_dump(self):
        from _winapi import CreateJunction

        sentinel_hash = hashlib.sha256(self.sentinel.read_bytes()).hexdigest()
        folder = self.source / 'data'
        folder.mkdir()
        junction = folder / 'linked-directory'
        CreateJunction(str(self.dump), str(junction))
        try:
            with self.assertRaisesRegex(carry26.Refused, 'reparse'):
                self.copy()
        finally:
            junction.rmdir()
        link = folder / 'linked-file'
        os.link(self.sentinel, link)
        try:
            with self.assertRaisesRegex(carry26.Refused, 'multiply linked'):
                self.copy()
        finally:
            link.unlink()
        self.assertFalse(self.output.exists())
        self.assertEqual(hashlib.sha256(self.sentinel.read_bytes()).hexdigest(), sentinel_hash)

    def test_source_and_destination_junctions_refused(self):
        from _winapi import CreateJunction

        linked_source = self.root / 'linked-source'
        linked_target = self.root / 'linked-target'
        CreateJunction(str(self.source.parent), str(linked_source))
        CreateJunction(str(self.dump), str(linked_target))
        try:
            self.args.carry_from = linked_source / 'run'
            self.assertIn('reparse', self.advisory()[1]['reason'])
            self.args.carry_from = self.source
            self.args.output = linked_target / 'run'
            self.assertIn('reparse', self.advisory()[1]['reason'])
        finally:
            linked_source.rmdir()
            linked_target.rmdir()
        self.assertEqual(list(self.dump.iterdir()), [self.sentinel])

    def test_downgrade_and_existing_destination_refused(self):
        self.set_version('0.1.10')
        status, receipt = self.advisory()
        self.assertEqual(status, 1)
        self.assertEqual(receipt['from_package_version'], '0.1.10')
        self.assertIn('newer', receipt['reason'])
        self.set_version('0.1.5-preview.2')
        self.args.package_version = '0.1.5-preview.10'
        self.assertEqual(self.advisory()[0], 0)
        self.put(self.output, 'player-progress', b'keep')
        self.assertIn('empty destination', self.advisory()[1]['reason'])
        self.assertEqual((self.output / 'player-progress').read_bytes(), b'keep')

    def test_source_stamp_and_package_must_agree(self):
        self.put(self.source.parent, 'show26-package.json', b'{"format":1,"version":"0.1.6"}')
        status, receipt = self.advisory()
        self.assertEqual(status, 1)
        self.assertIn('versions disagree', receipt['reason'])

    def test_release_members_advertise_and_ship_transfer(self):
        args = SimpleNamespace(
            version='0.1.5', build=self.root, runtime_bin=self.root, server_ref='HEAD',
            source=self.root, python_zip=None, pillow_wheel=None, cert_build=self.root,
            ffmpeg_notices=self.root, toolchain_notices=self.root,
        )
        for relative in package26.CERT_PROGRAMS.values():
            self.put(self.root, relative, b'MZ')
        self.start_patch('package26.EXPECTED_PRXS', new=0)
        self.start_patch('package26.runtime_files', return_value={})
        self.start_patch('package26.git', return_value=b'fixture')
        self.start_patch('package26.describe_patch', return_value=b'{}')
        self.start_patch('package26.licenses', return_value={})
        self.start_patch('package26.python_members', return_value={})
        files = package26.release_members(args, 'fixture', self.root / 'relinker.exe', {}, [], self.root)
        manifest = json.loads(files['show26-package.json'])
        self.assertEqual(manifest['format'], 1)
        self.assertEqual(manifest['version'], '0.1.5')
        self.assertEqual(manifest['carry_over'], 1)
        self.assertEqual(files['tools/carry26.py'], prepare26.ROOT / 'tools/carry26.py')

    def test_failure_before_publish_cleans_stage_and_preserves_source_and_dump(self):
        self.put(self.source, '_sd/save/F', b'source')
        original = self.snapshot(self.source)
        original_dump = self.snapshot(self.dump)

        def fail_rename(stage, output):
            self.assertTrue((stage / carry26.RECEIPT).is_file())
            self.assertTrue((stage / prepare26.STAMP).is_file())
            self.assertEqual(output, self.output)
            raise OSError('injected failure immediately before publish')

        with patch.object(Path, 'rename', autospec=True, side_effect=fail_rename):
            with self.assertRaisesRegex(OSError, 'injected failure'):
                self.copy()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.output.parent.iterdir()), [])
        self.assertEqual(self.snapshot(self.source), original)
        self.assertEqual(self.snapshot(self.dump), original_dump)
        self.assertEqual(self.copy(), 0)

    def test_source_change_during_preparation_refused(self):
        file = self.put(self.source, '_sd/save/F', b'source')

        def race(*args, **kwargs):
            file.write_bytes(b'a separate writer changed the source')
            self.images(*args, **kwargs)

        with patch('prepare26.relink_images', side_effect=race):
            with self.assertRaisesRegex(carry26.Refused, 'data changed'):
                self.copy()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.output.parent.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
