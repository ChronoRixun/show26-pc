from contextlib import ExitStack, nullcontext
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import play26
from play26 import online_box_score_names
from prepare26 import BOX_SCORE_HOOK, FILE_LIST, STAMP, START_FILE, damaged_game_files, listed_game_files, missing_at_start


class PreparedAssetsTest(unittest.TestCase):
    def test_guarded_dry_run_selects_the_requested_prepared_height(self):
        with (
            patch.object(play26, 'read_setup', return_value={'render_height': 900}),
            patch.object(play26, 'check_lane') as preflight,
            patch.object(play26, 'check_game_start'),
            patch.object(play26, 'dry_run') as dry_run,
        ):
            root = Path(tempfile.gettempdir()).resolve()
            play26.play(root, 'online', dry=True, guarded=True, render_height=900)
            preflight.assert_called_once_with(root, 'a', 'app-online-900.exe', True)
            self.assertEqual(dry_run.call_args.args[3], 'app-online-900.exe')
            with self.assertRaisesRegex(ValueError, '--render-height 720'):
                play26.play(root, 'online', dry=True, guarded=True, render_height=720)

    def test_online_preflight_rejects_missing_title_server_table(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            image = 'app-online.exe'
            (root / image).touch()
            frontend = root / 'app0' / 'FRONTEND'
            frontend.mkdir(parents=True)
            (frontend / 'servers_local.xml').touch()

            with self.assertRaisesRegex(ValueError, 'app0/FRONTEND/SERVERS.XML'):
                play26.check_lane(root, 'a', image, False)

            (frontend / 'SERVERS.XML').touch()
            play26.check_lane(root, 'a', image, False)


class GameFilesTest(unittest.TestCase):
    SHADER = 'PS5/SHADERS/BANK_STANDARD/BLOOM.FXBPS5'
    OTHER = 'CROSS/AI/TABLE.BIN'
    MODULE = 'PS5/SCE_MODULE/LIBC.PRX'

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='Show 26 é '))).resolve()
        self.dump, self.run = self.tmp / 'dump', self.tmp / 'run'
        self.names = [START_FILE, self.SHADER, self.OTHER, self.MODULE, 'sce_sys/param.json', 'CHANGELIST.TXT']
        for name in self.names:
            file = self.dump / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(name.encode() * 3)
        self.list = self.run / 'app0' / FILE_LIST
        self.list.parent.mkdir(parents=True)
        self.list.write_bytes(self.listing({name: len(name) * 3 for name in self.names}))
        self.setup = {'dump': str(self.dump)}
        self.targets = [self.dump / 'PS5', self.dump / 'CROSS']
        (self.run / STAMP).write_text(json.dumps({'junctions': {p.name: str(p) for p in self.targets}}), encoding='utf-8')

    @staticmethod
    def listing(files):
        return b'%d\0%d\0' % (len(files), 133) + b''.join(
            (b'\r' if i else b'') + name.encode() + b'\0%d\0' % size for i, (name, size) in enumerate(files.items())) + b'\r'

    def play_after_exit(self, code):
        process = Mock(pid=1, returncode=code, **{'poll.return_value': code})
        with (patch.object(play26, 'read_setup', return_value=self.setup), patch.object(play26, 'check_lane'),
              patch.object(play26, 'lock_lane', return_value=nullcontext()), patch.object(play26, 'bind_play_lifetime'),
              patch.object(play26, 'readback_requested', return_value=False), patch.object(play26, 'stop_process'),
              patch.object(play26, 'start_game', return_value=process) as started):
            try:
                play26.play(self.run, 'offline')
            finally:
                self.started = started.called

    def test_complete_folder_is_accepted(self):
        self.assertEqual(missing_at_start(self.dump, self.targets), [])
        self.assertEqual(damaged_game_files(self.dump, listed_game_files(self.list)), [])
        self.play_after_exit(0)
        self.assertTrue(self.started)

    def test_missing_start_file_stops_play_and_is_named(self):
        (self.dump / START_FILE).unlink()
        with self.assertRaises(ValueError) as raised:
            self.play_after_exit(0)
        self.assertFalse(self.started)
        self.assertIn(f'{START_FILE} (missing)', str(raised.exception))
        self.assertIn(str(self.dump), str(raised.exception))
        self.assertIn('press Play again', str(raised.exception))

    def test_empty_or_unreadable_start_file_stops_play(self):
        (self.dump / START_FILE).write_bytes(b'')
        self.assertEqual(missing_at_start(self.dump, self.targets), [(START_FILE, 'cannot be read')])
        with patch.object(Path, 'open', side_effect=PermissionError):
            self.assertEqual(missing_at_start(self.dump, self.targets), [(START_FILE, 'cannot be read')])

    def test_wrong_size_start_file_stops_play(self):
        original = (self.dump / START_FILE).read_bytes()
        for content in (original[:-1], original + b'x'):
            with self.subTest(size=len(content)):
                (self.dump / START_FILE).write_bytes(content)
                with self.assertRaises(ValueError) as raised:
                    self.play_after_exit(0)
                self.assertFalse(self.started)
                self.assertIn(f'{START_FILE} (wrong size)', str(raised.exception))
        (self.dump / START_FILE).write_bytes(original)
        self.play_after_exit(0)
        self.assertTrue(self.started)

    def test_unreadable_list_does_not_stop_play(self):
        self.list.write_bytes(b'not a list')
        self.play_after_exit(0)
        self.assertTrue(self.started)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows junctions')
    def test_lost_folder_behind_a_junction_stops_play(self):
        link = self.run / 'app0' / 'PS5'
        subprocess.run(['cmd', '/c', 'mklink', '/J', link, self.targets[0]], check=True, capture_output=True)
        (self.dump / 'PS5').rename(self.dump / 'moved')
        self.assertEqual(link.resolve(), self.targets[0])  # why the junction check alone does not notice
        with self.assertRaisesRegex(ValueError, r'PS5 \(folder missing or cannot be opened\)'):
            self.play_after_exit(0)
        self.assertFalse(self.started)

    def test_crash_names_damaged_files_and_keeps_the_code(self):
        (self.dump / self.OTHER).unlink()
        (self.dump / self.SHADER).write_bytes(b'short')
        with self.assertRaises(ValueError) as raised:
            self.play_after_exit(3221225477)
        message = str(raised.exception)
        self.assertIn(f'{self.OTHER} (missing)', message)
        self.assertIn(f'{self.SHADER} (wrong size)', message)
        self.assertIn('side a exited with code 3221225477', message)

    def test_crash_with_complete_files_keeps_the_original_error(self):
        with patch('builtins.print') as printed, self.assertRaisesRegex(ValueError, '^side a exited with code 5'):
            self.play_after_exit(5)
        self.assertTrue(any('none are missing' in str(call) for call in printed.call_args_list))

    def test_a_failed_check_never_hides_the_crash(self):
        for content in (b'', b'not a list', b'2\x00133\0A/B\x001\0\r', b'1\x00133\0A/B\0x\0\r'):
            with self.subTest(content=content):
                self.list.write_bytes(content)
                with self.assertRaisesRegex(ValueError, '^side a exited with code 5'):
                    self.play_after_exit(5)

    def test_files_that_differ_between_dump_tools_are_ignored(self):
        for name in (self.MODULE, 'sce_sys/param.json', 'CHANGELIST.TXT'):
            (self.dump / name).write_bytes(b'decrypted')
        self.assertEqual(damaged_game_files(self.dump, listed_game_files(self.list)), [])

    def test_unreadable_shader_is_reported_after_a_crash(self):
        with patch('prepare26.read_problem', side_effect=lambda path: 'cannot be read' if path.name == 'BLOOM.FXBPS5' else None):
            self.assertEqual(damaged_game_files(self.dump, listed_game_files(self.list)), [(self.SHADER, 'cannot be read')])

    def warning(self):
        with patch('builtins.print') as printed, patch.object(play26, 'damaged_game_files',
                                                              side_effect=play26.damaged_game_files) as scan:
            self.play_after_exit(0)
        self.assertTrue(self.started)
        lines = [call.args[0] for call in printed.call_args_list if call.args]
        return [line for line in lines if line.startswith('Warning: ')], scan.call_count

    def test_missing_or_wrong_size_files_warn_and_play_continues(self):
        (self.dump / self.OTHER).unlink()
        (self.dump / self.SHADER).write_bytes(b'short')
        for _ in range(2):  # an unfixed folder is checked and reported every time
            (line,), scans = self.warning()
            self.assertEqual(scans, 1)
            self.assertIn(f'{self.OTHER} (missing)', line)
            self.assertIn(f'{self.SHADER} (wrong size)', line)
            self.assertIn(str(self.dump), line)

    def test_clean_result_is_reused_until_a_file_disappears(self):
        self.assertEqual(self.warning(), ([], 1))
        self.assertEqual(self.warning(), ([], 0))
        (self.dump / self.OTHER).unlink()
        lines, scans = self.warning()
        self.assertEqual((len(lines), scans), (1, 1))
        (self.dump / self.OTHER).write_bytes(self.OTHER.encode() * 3)
        self.assertEqual(self.warning(), ([], 1))
        self.assertEqual(self.warning(), ([], 0))

    def test_clean_result_expires_and_a_damaged_record_is_ignored(self):
        self.warning()
        record = self.run / play26.GAME_FILES_CHECKED
        for text in ('', '[]', '{}', json.dumps({**json.loads(record.read_text()), 'checked': time.time() - 8 * 86400}),
                     json.dumps({**json.loads(record.read_text()), 'checked': time.time() + 86400})):
            with self.subTest(text=text[:12]):
                record.write_text(text, encoding='utf-8')
                self.assertEqual(self.warning(), ([], 1))

    def test_a_locked_record_never_stops_play(self):
        self.warning()
        (self.dump / self.OTHER).unlink()
        with patch.object(Path, 'unlink', side_effect=PermissionError):
            lines, _ = self.warning()
        self.assertEqual(len(lines), 1)
        (self.dump / self.OTHER).write_bytes(self.OTHER.encode() * 3)
        with patch.object(Path, 'write_text', side_effect=PermissionError):
            self.assertEqual(self.warning()[0], [])

    def test_a_failed_warning_check_never_stops_play(self):
        self.list.write_bytes(b'not a list')
        self.assertEqual(self.warning(), ([], 0))

    def test_long_lists_are_shortened(self):
        text = play26.file_problems([(f'A/{i}', 'missing') for i in range(8)])
        self.assertIn('A/4 (missing), and 3 more', text)
        self.assertNotIn('A/5', text)


class ReadyReceiptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run = self.tmp / 'run'
        self.run.mkdir()
        self.receipt = self.tmp / 'ready.json'
        self.manifest = b'{ "version": "0.1.7" }\r\n'
        self.sums = b'index with exact line endings\r\n'
        (self.tmp / 'show26-package.json').write_bytes(self.manifest)
        (self.tmp / 'SHA256SUMS.txt').write_bytes(self.sums)
        self.enterContext(patch.object(play26, 'ROOT', self.tmp))
        self.enterContext(patch.object(play26, 'read_setup',
                                        return_value={'h2h': True, 'dump': str(self.tmp / 'dump')}))
        self.enterContext(patch.object(play26, 'check_lane'))
        self.enterContext(patch.object(play26, 'check_game_start'))
        self.enterContext(patch.object(play26, 'warn_about_game_files'))
        self.enterContext(patch.object(play26, 'lock_lane', return_value=nullcontext()))
        self.enterContext(patch.object(play26, 'bind_play_lifetime'))
        self.enterContext(patch.object(play26, 'readback_requested', return_value=False))
        self.create_time = self.enterContext(patch.object(play26, 'process_created', return_value=134150000000000000))
        self.enterContext(patch.object(play26, 'process_handle', side_effect=lambda pid, access: nullcontext(pid)))
        import _winapi

        self.wait_for_game = self.enterContext(patch.object(_winapi, 'WaitForSingleObject',
                                                           return_value=_winapi.WAIT_TIMEOUT))
        self.game = Mock(pid=201, returncode=0, **{'poll.return_value': None})
        self.peer = Mock(pid=202, returncode=0, **{'poll.return_value': None})
        self.server = Mock(pid=203, returncode=0, **{'poll.return_value': None})
        self.start_server = self.enterContext(patch.object(play26, 'start_server', return_value=self.server))
        self.port_owners = self.enterContext(patch.object(play26, 'port_owners', return_value={self.server.pid}))
        self.enterContext(patch.object(play26, 'stop_process'))

    @staticmethod
    def transition(screen, state):
        return f'uiEngine: Entering screen: [TitleLoadingScreen->{screen} ({state})]\n'.encode()

    def session(self, mode, boot, *, tick=None, peer=b'', **options):
        def start(root, side, mode, image, env, logs, seconds, guarded, address):
            self.logs = logs
            (logs / f'{side}-game.log').write_bytes(boot if side == 'a' or mode == 'h2h-join' else peer)
            if guarded:
                folder = play26.lane(root, side)
                folder.mkdir(exist_ok=True)
                (folder / 'launch.pid').write_text(str(301 if side == 'a' else 302), encoding='ascii')
            return self.game if side == 'a' else self.peer

        def sleep(_):
            self.elapsed += 0.25
            if tick is not None:
                tick()
            if self.elapsed >= self.session_ends:
                self.game.poll.return_value = self.peer.poll.return_value = 0

        self.elapsed = 0
        self.session_ends = options.pop('ends', 4)
        with (
            patch.object(play26, 'start_game', side_effect=start),
            patch.object(play26.time, 'monotonic', side_effect=lambda: self.elapsed),
            patch.object(play26.time, 'sleep', side_effect=sleep),
        ):
            play26.play(self.run, mode, ready_receipt=self.receipt, **options)

    def test_publishes_exact_contract_and_play_stays_alive(self):
        publication = []

        def tick():
            if self.receipt.is_file():
                publication.append(self.receipt.read_bytes())
                self.assertIsNone(self.game.poll())

        self.session('online', self.transition('GameModesMain', 62), tick=tick)
        self.assertGreater(len(publication), 1)
        self.assertTrue(all(value == publication[0] for value in publication))
        value = json.loads(publication[0])
        times = [value.pop(key) for key in ('started_at', 'ready_at')]
        self.assertTrue(all(time.endswith('Z') for time in times))
        self.assertLessEqual(*times)
        self.assertEqual(value, {
            'schema': 1, 'set_version': '0.1.7', 'run': str(self.run), 'mode': 'online',
            'milestone': 'interactive-title-menu', 'game_pid': 201, 'server_pid': 203,
            'package_fingerprint': hashlib.sha256(self.manifest + self.sums).hexdigest(),
        })

    def test_early_online_entries_and_repeats_never_confirm(self):
        boot = b''.join(self.transition('GameModesMain', state) for state in (59, 59, 60, 61))
        self.session('online', boot + b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n')
        self.assertFalse(self.receipt.exists())

    def test_modal_after_menu_needs_later_menu_activity(self):
        menu = self.transition('GameModesMain', 62)
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'

        def tick():
            if self.elapsed == 2:
                self.assertFalse(self.receipt.exists())
                with (self.logs / 'a-game.log').open('ab') as log:
                    log.write(b'[src/Open.cpp:407 sceKernelOpen] path=/app0/PS5/UI/MOVIES/BACKGROUND/MAINMENU_RTTS.BK2 flags=0x0\n')

        self.session('online', b'Shaders: VS 51 | ' + menu.rstrip(b'\n') + modal + menu, tick=tick)
        self.assertTrue(self.receipt.exists())

    def test_message_over_finished_online_menu_confirms_after_five_seconds(self):
        # The order of a real online start: every login step, then the roster message.
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'
        boot = (self.transition('GameModesMain', 59) + self.transition('ol_OnlineEntry', 0)
                + self.transition('ol_Announcements', 1) + self.transition('ol_OnlineEntry', 14)
                + self.transition('ol_LoginMisc', 0) + modal + self.transition('ol_OnlineEntry', 2)
                + self.transition('GameModesMain', 60) + self.transition('ol_RewardPopup', 0)
                + self.transition('GameModesMain', 61) + self.transition('ol_DailyLogin', 0)
                + self.transition('GameModesMain', 62) + modal)
        published = []

        def tick():
            if self.receipt.exists():
                published.append(self.elapsed)

        self.session('online', boot, tick=tick, ends=8)
        self.assertTrue(published)
        self.assertGreaterEqual(published[0], 5)

    def test_message_over_menu_does_not_confirm_a_game_that_dies_behind_it(self):
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'
        self.session('online', self.transition('GameModesMain', 62) + modal, ends=4.5)
        self.assertFalse(self.receipt.exists())

    def test_login_dialog_never_confirms_without_activity(self):
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'
        self.session('online', self.transition('ol_OnlineEntry', 0) + modal
                     + self.transition('GameModesMain', 62) + modal, ends=30)
        self.assertFalse(self.receipt.exists())

    def test_message_offline_still_needs_activity(self):
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'
        self.session('offline', self.transition('GameModesMain', 60) + modal, ends=30)
        self.assertFalse(self.receipt.exists())

    def test_login_dialog_blocks_final_menu_transition_until_activity(self):
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'
        boot = (self.transition('ol_OnlineEntry', 0) + modal
                + self.transition('ol_Announcements', 1) + self.transition('ol_OnlineEntry', 14)
                + self.transition('ol_LoginMisc', 0) + self.transition('ol_OnlineEntry', 2)
                + self.transition('GameModesMain', 62))

        def tick():
            if self.elapsed == 2:
                self.assertFalse(self.receipt.exists())
                with (self.logs / 'a-game.log').open('ab') as log:
                    log.write(self.transition('dd_Home', 3))

        self.session('online', boot, tick=tick)
        self.assertTrue(self.receipt.exists())

    def test_server_must_still_own_both_listeners(self):
        self.port_owners.side_effect = lambda port: {203} if port == play26.PORT else {999}
        self.session('online', self.transition('GameModesMain', 62))
        self.assertFalse(self.receipt.exists())

    def test_dd_home_confirms_menu_input_after_roster_dialog(self):
        menu = self.transition('GameModesMain', 62)
        modal = b'uiEngine: Entering screen: [Selection Box 2->Selection Box 2 (0)]\n'

        def tick():
            if self.elapsed == 2:
                self.assertFalse(self.receipt.exists())
                with (self.logs / 'a-game.log').open('ab') as log:
                    log.write(self.transition('ol_OnlineEntry', 1) + self.transition('dd_Home', 3))

        self.session('online', menu + modal, tick=tick)
        self.assertTrue(self.receipt.exists())

    def test_server_that_loses_listener_during_draft_write_cannot_confirm(self):
        dump_json = json.dump

        def stop_listening(*args, **kwargs):
            dump_json(*args, **kwargs)
            self.port_owners.return_value = set()

        with patch.object(play26.json, 'dump', side_effect=stop_listening):
            self.session('online', self.transition('GameModesMain', 62))
        self.assertFalse(self.receipt.exists())
        self.assertEqual(list(self.tmp.glob('*.tmp')), [])

    def test_server_exit_and_game_crash_prevent_publication(self):
        for process, error in ((self.server, 'server exited'), (self.game, 'side a exited')):
            with self.subTest(error=error):
                process.poll.return_value = 2
                with self.assertRaisesRegex(ValueError, error):
                    self.session('online', self.transition('GameModesMain', 62))
                self.assertFalse(self.receipt.exists())
                process.poll.return_value = None

    def test_existing_path_refused_before_play(self):
        self.receipt.write_bytes(b'prior trial')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            play26.play(self.run, 'online', ready_receipt=self.receipt)
        self.start_server.assert_not_called()
        self.assertEqual(self.receipt.read_bytes(), b'prior trial')

    def test_missing_receipt_directory_refused_before_play(self):
        with (
            patch.object(play26, 'start_game', return_value=Mock(pid=201, **{'poll.return_value': 0})),
            self.assertRaisesRegex(ValueError, 'receipt directory'),
        ):
            play26.play(self.run, 'online', ready_receipt=self.tmp / 'missing' / 'ready.json')
        self.start_server.assert_not_called()

    def test_a_file_created_during_play_is_preserved(self):
        def tick():
            if self.elapsed == 0.25:
                self.receipt.write_bytes(b'another writer')

        self.session('offline', self.transition('GameModesMain', 0), tick=tick)
        self.assertEqual(self.receipt.read_bytes(), b'another writer')
        self.assertEqual(list(self.tmp.glob('*.tmp')), [])

    def test_dry_run_and_guarded_default_cannot_publish(self):
        with patch.object(play26, 'dry_run') as dry_run:
            play26.play(self.run, 'online', dry=True, ready_receipt=self.receipt)
            dry_run.assert_called_once()
        with self.assertRaisesRegex(ValueError, '--allow-test-ready-receipt'):
            play26.play(self.run, 'online', guarded=True, ready_receipt=self.receipt)
        self.start_server.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_managed_selection_and_package_receipt_use_same_identity(self):
        cache = self.tmp / 'import-cache'
        with patch.object(play26, 'selected_install', return_value=nullcontext('art-key')) as install:
            self.session('online', self.transition('GameModesMain', 62), import_cache=cache)
        install.assert_called_once_with(self.run, cache, False)
        self.assertEqual(self.start_server.call_args.kwargs, {'import_cache': cache, 'art_key': 'art-key'})
        self.assertEqual(json.loads(self.receipt.read_bytes())['set_version'], '0.1.7')

    def test_h2h_join_uses_its_sole_peer_and_no_server(self):
        self.session('h2h-join', self.transition('GameModesMain', 0), address='127.0.0.1')
        value = json.loads(self.receipt.read_bytes())
        self.assertEqual((value['mode'], value['game_pid'], value['server_pid']), ('h2h-join', 202, None))
        self.start_server.assert_not_called()
        self.port_owners.assert_not_called()

    def test_guarded_h2h_waits_for_side_a_and_reports_game_not_guard(self):
        def tick():
            if self.elapsed == 2:
                self.assertFalse(self.receipt.exists())
                (self.logs / 'a-game.log').write_bytes(self.transition('GameModesMain', 62))

        self.session('h2h', b'', tick=tick, peer=self.transition('GameModesMain', 62), guarded=True,
                     allow_test_ready_receipt=True, seconds=90)
        value = json.loads(self.receipt.read_bytes())
        self.assertEqual((value['mode'], value['game_pid'], value['server_pid']), ('h2h', 301, 203))

    def test_stopped_guarded_session_does_not_publish_queued_menu(self):
        def tick():
            if self.elapsed == 0.25:
                (self.run / 'launch.stop').touch()

        self.session('online', self.transition('GameModesMain', 62), tick=tick, guarded=True,
                     allow_test_ready_receipt=True, seconds=90)
        self.assertFalse(self.receipt.exists())

    def test_guarded_h2h_checks_peer_game_even_if_its_guard_is_live(self):
        import _winapi

        self.wait_for_game.side_effect = lambda handle, _: (
            _winapi.WAIT_OBJECT_0 if handle == 302 else _winapi.WAIT_TIMEOUT)
        self.session('h2h', self.transition('GameModesMain', 62), guarded=True,
                     allow_test_ready_receipt=True, seconds=90)
        self.assertFalse(self.receipt.exists())

    def test_partial_menu_record_is_not_used_until_complete(self):
        line = self.transition('GameModesMain', 0)

        def tick():
            if self.elapsed == 1.5:
                self.assertFalse(self.receipt.exists())
                with (self.logs / 'a-game.log').open('ab') as log:
                    log.write(line[-4:])

        self.session('offline', line[:-4], tick=tick)
        self.assertTrue(self.receipt.exists())


class ServerStartupTest(unittest.TestCase):
    def test_waits_past_normal_deadline_during_texture_cache_preparation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = root / 'server.log'
        log.write_text('preparing local texture cache (3369 ZIPs)\n', encoding='ascii')
        server = Mock(pid=10, **{'poll.return_value': None})

        def ready(_):
            log.write_text('local server listening on loopback\n', encoding='ascii')

        with (
            patch.object(play26, 'clear_server_ports'),
            patch.object(play26, 'spawn', return_value=server),
            patch.object(play26, 'process_handle', return_value=nullcontext(None)),
            patch.object(play26, 'process_created', return_value=3),
            patch.object(play26, 'stop_process') as stop,
            patch.object(play26.time, 'monotonic', side_effect=(0, 1, 31, 32)),
            patch.object(play26.time, 'sleep', side_effect=ready),
        ):
            self.assertIs(play26.start_server(root, {}, log), server)
        stop.assert_not_called()


    def start_slow_server(self, lines, step):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = root / 'server.log'
        log.write_text('prepared LIVE_ROSTERS in memory\n', encoding='ascii')
        server = Mock(pid=10, **{'poll.return_value': None})
        clock = iter(range(0, 100000, step))
        remaining = [lines]

        def grow(_):
            with log.open('a', encoding='ascii') as file:
                if remaining[0]:
                    remaining[0] -= 1
                    file.write('loading card art\n')
                else:
                    file.write('local server listening on loopback\n')

        with (
            patch.object(play26, 'clear_server_ports'),
            patch.object(play26, 'spawn', return_value=server),
            patch.object(play26, 'process_handle', return_value=nullcontext(None)),
            patch.object(play26, 'process_created', return_value=3),
            patch.object(play26, 'stop_process') as stop,
            patch.object(play26.time, 'monotonic', side_effect=lambda: next(clock)),
            patch.object(play26.time, 'sleep', side_effect=grow),
        ):
            return play26.start_server(root, {}, log), server, stop

    def test_waits_while_a_slow_server_keeps_logging(self):
        # About 100 s of steady catalogue output before the listener, as on a cold first launch.
        started, server, stop = self.start_slow_server(lines=10, step=5)
        self.assertIs(started, server)
        stop.assert_not_called()

    def test_gives_up_on_a_server_that_never_listens(self):
        with self.assertRaisesRegex(ValueError, 'local server did not start'):
            self.start_slow_server(lines=10 ** 6, step=5)

class PlayGoEnvironmentTest(unittest.TestCase):
    def test_only_the_prepared_playgo_setting_reaches_the_game(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        variable = 'APS5_PLAYGO_MIN_PACKAGE_CHUNKS'
        game = Mock(**{'poll.return_value': 0})
        for metadata, expected in (
            ({}, None),
            ({'sce_sys/playgo-chunk.dat': {'acceptance': 'layout differs'}}, None),
            ({'sce_sys/playgo-chunk.dat': {'min_package_chunks': 2}}, '2'),
        ):
            with (
                self.subTest(metadata=metadata),
                patch.dict(os.environ, {variable: '1000'}),
                patch.object(play26, 'read_setup', return_value={'dump_metadata': metadata}),
                patch.object(play26, 'check_lane'),
                patch.object(play26, 'check_game_start'),
                patch.object(play26, 'warn_about_game_files'),
                patch.object(play26, 'lock_lane', return_value=nullcontext()),
                patch.object(play26, 'bind_play_lifetime'),
                patch.object(play26, 'readback_requested', return_value=False),
                patch.object(play26, 'start_game', return_value=game) as start,
            ):
                play26.play_selected(root, 'offline', False, None, None, False, False, None, None, None, None)
                self.assertEqual(start.call_args.args[4].get(variable), expected)


class WindowSizeTest(unittest.TestCase):
    def test_largest_fitting_16_by_9_size_up_to_1080p(self):
        for work_area, expected in (
            ((1920, 1080), (1840, 1035)),
            ((1920, 1032), (1760, 990)),
            ((2560, 1440), (1920, 1080)),
            ((3840, 2160), (1920, 1080)),
            ((1366, 768), (1296, 729)),
        ):
            with self.subTest(work_area=work_area):
                size = play26.fitted_window_size(work_area)
                self.assertEqual(size, expected)
                self.assertLessEqual(size[0] + play26.FALLBACK_WINDOW_FRAME[0], work_area[0])
                self.assertLessEqual(size[1] + play26.FALLBACK_WINDOW_FRAME[1], work_area[1])

    def test_scaled_frame_and_tiny_display(self):
        self.assertEqual(play26.fitted_window_size((1920, 1032), (20, 48)), (1744, 981))
        self.assertIsNone(play26.fitted_window_size((320, 200)))

    def test_player_size_kept_and_unknown_display_left_to_runtime(self):
        root = Path(tempfile.gettempdir())
        with patch.object(play26, 'display_work_area', return_value=((1920, 1032), (16, 39))) as query:
            with patch.dict(os.environ, {'ANYPS5_WINDOW_SIZE': '2560x1440'}):
                env = play26.game_environment(root, local=False, guarded=False)
                self.assertEqual(env['ANYPS5_WINDOW_SIZE'], '2560x1440')
                query.assert_not_called()
                self.assertEqual(play26.game_environment(root, local=False, guarded=True)['ANYPS5_WINDOW_SIZE'],
                                 '1280x720')
            with patch.dict(os.environ, {'ANYPS5_DISPLAY_INDEX': '1'}):
                os.environ.pop('ANYPS5_WINDOW_SIZE', None)
                self.assertEqual(play26.game_environment(root, local=False, guarded=False)['ANYPS5_WINDOW_SIZE'],
                                 '1760x990')
                query.assert_called_once_with(1)
        for failure in (Mock(return_value=None), Mock(side_effect=OSError)):
            with (
                patch.object(play26, 'display_work_area', failure),
                patch.dict(os.environ, {'ANYPS5_DISPLAY_INDEX': '0'}),
            ):
                os.environ.pop('ANYPS5_WINDOW_SIZE', None)
                self.assertNotIn('ANYPS5_WINDOW_SIZE', play26.game_environment(root, local=False, guarded=False))


class UpscaleDefaultTest(unittest.TestCase):
    def environment(self, player_value, render_height, guarded=False):
        inherited = {} if player_value is None else {'ANYPS5_UPSCALE': player_value}
        with (
            patch.dict(os.environ, inherited, clear=True),
            patch.object(play26, 'display_work_area', return_value=None),
        ):
            return play26.game_environment(Path(tempfile.gettempdir()), local=False, guarded=guarded,
                                           render_height=render_height)

    def test_reduced_render_size_defaults_to_fsr_and_respects_the_player(self):
        for guarded in (False, True):
            for height in (720, 900, 1080):
                for player_value, expected in (
                    (None, 'fsr'), ('', 'fsr'), ('none', 'none'), ('NONE', 'none'), (' None ', 'none'),
                    ('rcas', 'rcas'), ('cmaa2', 'cmaa2'), ('fsr', 'fsr'),
                ):
                    with self.subTest(guarded=guarded, height=height, player_value=player_value):
                        env = self.environment(player_value, height, guarded)
                        self.assertEqual(env.get('ANYPS5_UPSCALE'), expected)
                        if expected == 'fsr':
                            self.assertEqual(env.get('ANYPS5_FSR_SHARPNESS'), '0.5')
                        else:
                            self.assertNotIn('ANYPS5_FSR_SHARPNESS', env)

    def test_player_sharpness_wins(self):
        with (
            patch.dict(os.environ, {'ANYPS5_FSR_SHARPNESS': '0.2'}, clear=True),
            patch.object(play26, 'display_work_area', return_value=None),
        ):
            env = play26.game_environment(Path(tempfile.gettempdir()), local=False, guarded=False, render_height=720)
        self.assertEqual((env.get('ANYPS5_UPSCALE'), env.get('ANYPS5_FSR_SHARPNESS')), ('fsr', '0.2'))

    def test_full_render_size_leaves_the_upscaler_to_the_player(self):
        for guarded in (False, True):
            with self.subTest(guarded=guarded):
                self.assertNotIn('ANYPS5_UPSCALE', self.environment(None, 0, guarded))
                self.assertEqual(self.environment('rcas', 0, guarded)['ANYPS5_UPSCALE'], 'rcas')
                self.assertEqual(self.environment('None', 0, guarded)['ANYPS5_UPSCALE'], 'none')

    def test_pinned_pipeline_skips_both_prewarm_modes_and_checks_staged_bytes(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / play26.PIPELINE_ASSET
        path.parent.mkdir(parents=True)
        path.write_bytes(b'fixture')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with (
            patch.object(play26, 'PIPELINE_SHA256', digest),
            patch.object(play26, 'read_setup', return_value={'dump': str(root), 'pipeline_sha256': digest}),
            patch.object(play26, 'check_lane'),
            patch.object(play26, 'check_game_start'),
            patch.object(play26, 'warn_about_game_files'),
            patch.object(play26, 'lock_lane', return_value=nullcontext()),
            patch.object(play26, 'bind_play_lifetime'),
            patch.object(play26, 'readback_requested', return_value=False),
            patch.object(play26, 'prewarm_shaders') as prewarm,
            patch.object(play26, 'launch_session') as launch,
        ):
            args = (True, None, None, False, 0, None, None, None, None)
            play26.play_selected(root, 'prewarm', *args)
            launch.assert_not_called()
            play26.play_selected(root, 'offline', *args, prewarm=True)
            play26.play_selected(root, 'online', *args, prewarm=True)
            play26.play_selected(root, 'offline', *args)
            self.assertEqual(launch.call_count, 3)
            prewarm.assert_not_called()
            path.write_bytes(b'wrong bytes')
            with self.assertRaisesRegex(ValueError, 'repair'):
                play26.play_selected(root, 'offline', *args)
            self.assertEqual(launch.call_count, 3)

    def test_sessions_and_prewarm_get_the_render_size(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        game = Mock(**{'poll.return_value': 0})
        for height, expected in ((0, None), (720, 'fsr'), (900, 'fsr'), (1080, 'fsr')):
            with (
                self.subTest(height=height),
                patch.dict(os.environ, {}, clear=True),
                patch.object(play26, 'read_setup', return_value={}),
                patch.object(play26, 'prepared_render_height', return_value=height),
                patch.object(play26, 'check_lane'),
                patch.object(play26, 'check_game_start'),
                patch.object(play26, 'warn_about_game_files'),
                patch.object(play26, 'lock_lane', return_value=nullcontext()),
                patch.object(play26, 'bind_play_lifetime'),
                patch.object(play26, 'readback_requested', return_value=False),
                patch.object(play26, 'display_work_area', return_value=None),
                patch.object(play26, 'start_game', return_value=game) as start,
            ):
                play26.play_selected(root, 'offline', False, None, None, False, height, None, None, None, None)
                self.assertEqual(start.call_args.args[4].get('ANYPS5_UPSCALE'), expected)
        for height in (0, 900):
            with (
                self.subTest(guarded=True, height=height),
                patch.dict(os.environ, {}, clear=True),
                patch.object(play26, 'read_setup', return_value={}),
                patch.object(play26, 'prepared_render_height', return_value=height),
                patch.object(play26, 'check_lane'),
                patch.object(play26, 'check_game_start'),
                patch.object(play26, 'warn_about_game_files'),
                patch.object(play26, 'lock_lane', return_value=nullcontext()),
                patch.object(play26, 'bind_play_lifetime'),
                patch.object(play26, 'readback_requested', return_value=False),
                patch.object(play26, 'launch_session') as session,
            ):
                play26.play_selected(root, 'offline', True, None, None, False, height, None, None, None, None)
                self.assertEqual(session.call_args.kwargs['render_height'], height)
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(play26, 'read_setup', return_value={'dump': str(root)}),
            patch.object(play26, 'prepared_render_height', return_value=720),
            patch.object(play26, 'check_lane'),
            patch.object(play26, 'check_game_start'),
            patch.object(play26, 'warn_about_game_files'),
            patch.object(play26, 'lock_lane', return_value=nullcontext()),
            patch.object(play26, 'bind_play_lifetime'),
            patch.object(play26, 'readback_requested', return_value=False),
            patch.object(play26, 'prewarm_shaders') as prewarm,
        ):
            play26.play_selected(root, 'prewarm', True, None, None, False, 720, None, None, None, None)
            self.assertEqual(prewarm.call_args.args[4], 720)


class PlayerNameTest(unittest.TestCase):
    def session_environment(self, mode, value):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        local = mode in ('online', 'h2h')
        sides = ('a', 'b') if mode == 'h2h' else ('a',)
        env = {'APS5_LOCAL_NP_NAME': 'InheritedName'}
        if value is not None:
            env['BB_USER_NAME'] = value
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(play26, 'start_game', return_value=Mock(**{'poll.return_value': 0})) as game,
            patch.object(play26, 'start_server', return_value=Mock(**{'poll.return_value': None})) as server,
        ):
            play26.launch_session(root, sides, mode, 'unused.exe', local, False, None, None)
        if local:
            self.assertEqual(server.call_args.args[1], game.call_args.args[4])
        else:
            server.assert_not_called()
        return game.call_args.args[4]

    def test_play_and_offline_forward_trimmed_name(self):
        for mode in ('online', 'offline'):
            with self.subTest(mode=mode):
                env = self.session_environment(mode, '  TestName26  ')
                self.assertEqual(env.get('APS5_LOCAL_NP_NAME'), 'TestName26')
                self.assertEqual(env.get('APS5_NET_DISCONNECTED'), '1' if mode == 'offline' else None)

    def test_valid_boundaries_and_invalid_names(self):
        for value, expected in (
            ('A-_', 'A-_'), ('Abcdef0123_-4567', 'Abcdef0123_-4567'),
            (None, 'Player'), ('', 'Player'), ('Ab', 'Player'), ('A' * 17, 'Player'),
            ('A B', 'Player'), ('Ábc', 'Player'), ('A<b', 'Player'), ('1Ab', 'Player'),
            ('_Ab', 'Player'), ('-Ab', 'Player'),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.session_environment('online', value).get('APS5_LOCAL_NP_NAME'), expected)

    def test_h2h_keeps_existing_names(self):
        for mode in ('h2h', 'h2h-host', 'h2h-join'):
            with self.subTest(mode=mode):
                self.assertNotIn('APS5_LOCAL_NP_NAME', self.session_environment(mode, 'TestName26'))


class BoxScoreSettingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = self.root / 'libs' / 'libSceNet.prx'
        self.library.parent.mkdir()
        self.library.write_bytes(BOX_SCORE_HOOK)

    def test_prepared_setting_and_play_override(self):
        for prepared, override, expected in (
            (True, None, True),
            (False, None, False),
            (True, False, False),
            (False, True, True),
        ):
            with self.subTest(prepared=prepared, override=override):
                self.assertIs(online_box_score_names(self.root, {'box_score_names': prepared}, override), expected)

    def test_legacy_install_needs_explicit_opt_in_and_hook(self):
        self.assertFalse(online_box_score_names(self.root, {}, None))
        self.assertTrue(online_box_score_names(self.root, {}, True))
        self.library.write_bytes(b'legacy runtime')
        self.assertFalse(online_box_score_names(self.root, {}, None))
        with self.assertRaisesRegex(ValueError, 'does not support'):
            online_box_score_names(self.root, {}, True)


FAKE_SERVER = """
import socket
import time
with socket.socket() as server:
    server.bind(('127.0.0.1', PORT))
    server.listen()
    print('fake server listening on loopback', flush=True)
    time.sleep(45)
"""

FAKE_GAME = """
from pathlib import Path
import os
import time
Path('fake-game.pid').write_text(str(os.getpid()), encoding='ascii')
time.sleep(45)
"""

FAKE_GUARD = """
from pathlib import Path
import subprocess
import sys
with subprocess.Popen([sys.executable, '-B', 'fake-game.py']) as game:
    Path('launch.pid').write_text(str(game.pid), encoding='ascii')
    game.wait()
"""

PLAY_HARNESS = """
from pathlib import Path
import sys
import play26

root = Path(sys.argv[1])
guarded = sys.argv[2] == 'guarded'
if sys.argv[2] == 'control':
    play26.bind_play_lifetime = lambda: None
play26.PORT = int(sys.argv[3])
play26.HTTPS_PORT = int(sys.argv[4])
play26.SERVER = root
play26.read_setup = lambda _: {}
play26.check_lane = lambda *_: None
play26.check_game_start = lambda *_: None
play26.warn_about_game_files = lambda *_: None
play26.pad = lambda *_: None
play26.game_command = lambda *_: [sys.executable, '-B', root / ('fake-guard.py' if guarded else 'fake-game.py')]
play26.play(root, 'online', guarded=guarded, seconds=90)
"""


@unittest.skipUnless(sys.platform == 'win32', 'Windows process and port ownership')
class PlayLifetimeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='Show 26 é ')))
        self.enterContext(patch.object(play26, 'SERVER', self.root))
        with socket.socket() as binary, socket.socket() as https:
            binary.bind((play26.BIND, 0))
            https.bind((play26.BIND, 0))
            self.port = binary.getsockname()[1]
            self.https = https.getsockname()[1]
        self.enterContext(patch.multiple(play26, PORT=self.port, HTTPS_PORT=self.https))
        (self.root / 'olserver.py').write_text(f'PORT = {self.port}\n' + FAKE_SERVER, encoding='utf-8')

    def register_stop(self, process):
        def cleanup():
            if process.poll() is None:
                process.kill()
                process.wait(5)
        self.addCleanup(cleanup)
        return process

    def wait_text(self, path, expected):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if path.is_file():
                value = path.read_text(encoding='utf-8', errors='replace')
                if expected in value and value.strip():
                    return value.strip()
            time.sleep(0.05)
        self.fail(f'{path} did not contain {expected!r}')

    def kill_play(self, mode):
        import _winapi

        (self.root / 'fake-game.py').write_text(FAKE_GAME, encoding='utf-8')
        (self.root / 'fake-guard.py').write_text(FAKE_GUARD, encoding='utf-8')
        with (self.root / 'play.log').open('wb') as log:
            parent = self.register_stop(subprocess.Popen(
                [sys.executable, '-B', '-c', PLAY_HARNESS, self.root, mode, str(self.port), str(self.https)],
                cwd=Path(play26.__file__).parent, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ))
        with ExitStack() as stack:
            handles = {}
            # Wait for the game PID so the server and guard have also started.
            game = int(self.wait_text(self.root / 'fake-game.pid', ''))
            record = json.loads((self.root / play26.SERVER_PID).read_text(encoding='ascii'))
            log = self.wait_text(self.root / 'play.log', 'Guard PID' if mode == 'guarded' else 'Game PID')
            pids = {'server': record['pid'], 'game': game}
            if mode == 'guarded':
                pids['guard'] = int(next(line.split()[2].rstrip('.') for line in log.splitlines()
                                        if line.startswith('Guard PID ')))
            for name, pid in pids.items():
                handles[name] = stack.enter_context(play26.process_handle(pid, play26.SYNCHRONIZE | play26.PROCESS_TERMINATE))
            try:
                parent.kill()
                parent.wait(5)
                expected = _winapi.WAIT_TIMEOUT if mode == 'control' else _winapi.WAIT_OBJECT_0
                for name, handle in handles.items():
                    with self.subTest(child=name):
                        self.assertEqual(_winapi.WaitForSingleObject(handle, 250 if mode == 'control' else 5000),
                                         expected)
            finally:
                for handle in handles.values():
                    if _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT:
                        _winapi.TerminateProcess(handle, 1)
                        _winapi.WaitForSingleObject(handle, 5000)

    def test_children_survive_killed_play_without_job(self):
        self.kill_play('control')

    def test_killed_play_reaps_unguarded_server_and_game(self):
        self.kill_play('unguarded')
        self.assertFalse(play26.conflicting_ports())

    def test_killed_play_reaps_guard_and_game_grandchild(self):
        self.kill_play('guarded')
        self.assertFalse(play26.conflicting_ports())

    def listener(self, command):
        log = self.root / 'listener.log'
        child = self.register_stop(play26.spawn(command, self.root, os.environ.copy(), log))
        self.wait_text(log, 'listening on')
        return child

    def record(self, child, offset=0):
        with play26.process_handle(child.pid, play26.PROCESS_QUERY_LIMITED_INFORMATION) as handle:
            created = play26.process_created(handle)
        (self.root / play26.SERVER_PID).write_text(
            json.dumps({'pid': child.pid, 'created': created + offset}), encoding='ascii')

    def test_recovers_verified_server_and_starts_replacement(self):
        old = self.listener(play26.server_command(self.root, unlock_all_cards=True))
        self.record(old)
        replacement = self.register_stop(play26.start_server(self.root, os.environ.copy(), self.root / 'new.log'))
        self.assertEqual(old.wait(5), 1)
        self.assertIsNone(replacement.poll())
        record = json.loads((self.root / play26.SERVER_PID).read_text(encoding='ascii'))
        self.assertEqual(record['pid'], replacement.pid)

    def test_clears_dead_pid_record(self):
        child = self.listener(play26.server_command(self.root))
        self.record(child)
        child.kill()
        child.wait(5)
        play26.clear_server_ports(self.root)
        self.assertFalse((self.root / play26.SERVER_PID).exists())

    def test_live_server_with_missing_or_reused_pid_record_is_preserved(self):
        child = self.listener(play26.server_command(self.root))
        message = f'Another Show 26 local server is already running (PID {child.pid}, {self.root}). '
        message += 'Close it, or end that process, then press Play again.'
        for recorded in (False, True):
            with self.subTest(recorded=recorded):
                if recorded:
                    self.record(child, offset=-1)
                with self.assertRaises(ValueError) as raised:
                    play26.clear_server_ports(self.root)
                self.assertEqual(str(raised.exception), message)
                self.assertIsNone(child.poll())

    def test_other_run_on_https_is_preserved_even_if_pid_record_matches(self):
        other = self.root / 'other run'
        other.mkdir()
        script = other / 'olserver.py'
        script.write_text(f'PORT = {self.https}\n' + FAKE_SERVER, encoding='utf-8')
        child = self.listener([sys.executable, '-B', script, '--run-dir', other])
        self.record(child)
        with self.assertRaises(ValueError) as raised:
            play26.start_server(self.root, os.environ.copy(), self.root / 'new.log')
        self.assertEqual(str(raised.exception),
                         f'Another Show 26 local server is already running (PID {child.pid}, {other}). '
                         'Close it, or end that process, then press Play again.')
        self.assertIsNone(child.poll())

    def test_server_refusal_after_preflight_reaches_player(self):
        message = ('Another Show 26 local server is already running (PID 123, other run). '
                   'Close it, or end that process, then press Play again.')
        (self.root / 'olserver.py').write_text(f'raise SystemExit({message!r})', encoding='utf-8')
        with self.assertRaises(ValueError) as raised:
            play26.start_server(self.root, os.environ.copy(), self.root / 'new.log')
        self.assertEqual(str(raised.exception), message)
        self.assertFalse((self.root / play26.SERVER_PID).exists())


class CapabilitiesTest(unittest.TestCase):
    def test_manifest_reaches_both_child_environments_unchanged(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key = 'BB_MODS_MANIFEST'

        def spawn(command, cwd, env, log):
            if log.name == 'server.log':
                log.write_bytes(b'listening on')
                return Mock(pid=10, **{'poll.return_value': None})
            return Mock(pid=11, **{'poll.return_value': 0})

        for value in (None, '', str(root / 'Mods é' / '.current')):
            inherited = {} if value is None else {key: value}
            with (
                self.subTest(value=value),
                patch.dict(os.environ, inherited, clear=True),
                patch.object(play26, 'clear_server_ports'),
                patch.object(play26, 'process_handle', return_value=nullcontext()),
                patch.object(play26, 'process_created', return_value=1),
                patch.object(play26, 'spawn', side_effect=spawn) as children,
            ):
                play26.launch_session(root, ('a',), 'online', 'unused.exe', True, False, None, None)
                server, game = children.call_args_list
                self.assertIn(play26.SERVER / 'olserver.py', server.args[0])
                self.assertEqual(game.args[0], [root / 'unused.exe'])
                for child in (server, game):
                    self.assertEqual(child.args[2].get(key), value)

    def test_capabilities_print_render_sizes(self):
        result = subprocess.run([sys.executable, '-B', str(Path(play26.__file__)), '--capabilities'],
                                capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['render_sizes'], ['full', '1080p', '900p', '720p'])
        self.assertEqual(data['experimental_render_sizes'], ['900p', '720p'])
        self.assertEqual(data['shadow_scale'], ['auto', 'on', 'off'])
        self.assertEqual(data['gpu_info'], 1)
        self.assertEqual(data['capabilities'], ['mod-overlay-v1', 'card-checks-v1', 'switch-careers-v1',
                                                'spread-lighting-v1', 'save-keeper-v1'])


REAL_DETECTED_GPU = play26.detected_gpu
REAL_ANNOUNCE_SHADOW = play26.announce_shadow
GTX_1660_TI = ('NVIDIA GeForce GTX 1660 Ti', 6144 * 1024 * 1024, 4318, 0)
BASIC_RENDER = ('Microsoft Basic Render Driver', 0, 5140, play26.DXGI_ADAPTER_FLAG_SOFTWARE)
INTEL_IGPU = ('Intel(R) UHD Graphics', 128 * 1024 * 1024, 32902, 0)


def card(megabytes, name='Test GPU'):
    return {'adapter': name, 'dedicated_mb': megabytes, 'vendor_id': 4318, 'chosen_by': 'largest-dedicated'}, None


class GpuInfoTest(unittest.TestCase):
    def info(self, adapters, gpu=None):
        with patch.dict(os.environ, {} if gpu is None else {'ANYPS5_GPU': gpu}, clear=True):
            return play26.gpu_info(adapters)

    def test_largest_hardware_adapter_wins_and_software_is_skipped(self):
        big_software = ('Big Software', 64 * 1024 ** 3, 1, play26.DXGI_ADAPTER_FLAG_SOFTWARE)
        info, reason = self.info([INTEL_IGPU, big_software, GTX_1660_TI, BASIC_RENDER])
        self.assertIsNone(reason)
        self.assertEqual(info, {'adapter': 'NVIDIA GeForce GTX 1660 Ti', 'dedicated_mb': 6144, 'vendor_id': 4318,
                                'chosen_by': 'largest-dedicated'})

    def test_anyps5_gpu_picks_the_first_name_match_in_any_case(self):
        info, reason = self.info([GTX_1660_TI, INTEL_IGPU], gpu='uhd')
        self.assertIsNone(reason)
        self.assertEqual((info['adapter'], info['dedicated_mb'], info['chosen_by']),
                         ('Intel(R) UHD Graphics', 128, 'ANYPS5_GPU'))
        second = ('NVIDIA GeForce RTX 3060', 12 * 1024 ** 3, 4318, 0)
        info, _ = self.info([GTX_1660_TI, second], gpu='NVIDIA')
        self.assertEqual(info['adapter'], 'NVIDIA GeForce GTX 1660 Ti')
        self.assertEqual(self.info([GTX_1660_TI, BASIC_RENDER], gpu='basic render'),
                         (None, 'ANYPS5_GPU matches no graphics adapter'))

    def test_failures_return_none_and_a_reason(self):
        self.assertEqual(self.info([]), (None, 'no hardware graphics adapter found'))
        self.assertEqual(self.info([BASIC_RENDER]), (None, 'no hardware graphics adapter found'))
        with patch.object(play26, 'dxgi_adapters', side_effect=OSError('CreateDXGIFactory1 failed (0x887A0004)')):
            self.assertEqual(play26.gpu_info(), (None, 'CreateDXGIFactory1 failed (0x887A0004)'))
        with patch.object(play26, 'dxgi_adapters', side_effect=RuntimeError()):
            self.assertEqual(play26.gpu_info(), (None, 'RuntimeError'))
        self.assertEqual(self.info([('broken',)])[0], None)

    def test_detection_is_cached_once_per_process(self):
        with (
            patch.object(play26, 'detected_gpu', REAL_DETECTED_GPU),
            patch.object(play26, '_detected_gpu', None),
            patch.object(play26, 'gpu_info', return_value=card(6144)) as detect,
        ):
            self.assertEqual(play26.detected_gpu(), card(6144))
            self.assertEqual(play26.detected_gpu(), card(6144))
            detect.assert_called_once_with()

    def test_gpu_info_json_shape(self):
        with patch.object(play26, 'gpu_info', return_value=card(6144, 'NVIDIA GeForce GTX 1660 Ti')):
            self.assertEqual(json.loads(play26.gpu_info_json()),
                             {'schema': 1, 'adapter': 'NVIDIA GeForce GTX 1660 Ti', 'dedicated_mb': 6144,
                              'vendor_id': 4318, 'chosen_by': 'largest-dedicated'})
        with patch.object(play26, 'gpu_info', return_value=(None, 'no hardware graphics adapter found')):
            self.assertEqual(json.loads(play26.gpu_info_json()), {'schema': 1, 'error': 'no hardware graphics adapter found'})

    def test_gpu_info_option_prints_one_json_line(self):
        result = subprocess.run([sys.executable, '-B', str(Path(play26.__file__)), '--gpu-info'],
                                capture_output=True, text=True, check=True)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        data = json.loads(lines[0])
        self.assertEqual(data['schema'], 1)
        if 'error' in data:
            self.assertEqual(set(data), {'schema', 'error'})
        else:
            self.assertEqual(set(data), {'schema', 'adapter', 'dedicated_mb', 'vendor_id', 'chosen_by'})
            self.assertIsInstance(data['dedicated_mb'], int)


class TextureHeadroomDefaultTest(unittest.TestCase):
    def test_on_by_default_and_a_player_value_wins(self):
        for inherited, expected in ((None, '1'), ('', '1'), (' ', '1'), ('0', '0'), ('1', '1')):
            for guarded in (False, True):
                with (
                    self.subTest(inherited=inherited, guarded=guarded),
                    patch.dict(os.environ, {} if inherited is None else {play26.TEXTURE_HEADROOM_ENV: inherited}, clear=True),
                    patch.object(play26, 'display_work_area', return_value=None),
                    patch.object(play26, 'detected_gpu', return_value=card(8192)),
                    patch.object(play26, 'announce_shadow'),
                ):
                    env = play26.game_environment(Path(tempfile.gettempdir()), local=False, guarded=guarded)
                    self.assertEqual(env['KYTY_VRAM_REUSE_HEADROOM'], expected)


class BufferStepsDefaultTest(unittest.TestCase):
    def test_buffers_grow_in_larger_steps_unless_the_player_set_it(self):
        for inherited, expected in ((None, '1'), ('', '1'), (' ', '1'), ('0', '0'), ('1', '1')):
            for guarded in (False, True):
                with (
                    self.subTest(inherited=inherited, guarded=guarded),
                    patch.dict(os.environ, {} if inherited is None else {play26.BUFFER_STEPS_ENV: inherited}, clear=True),
                    patch.object(play26, 'display_work_area', return_value=None),
                    patch.object(play26, 'detected_gpu', return_value=card(8192)),
                    patch.object(play26, 'announce_shadow'),
                ):
                    env = play26.game_environment(Path(tempfile.gettempdir()), local=False, guarded=guarded)
                    self.assertEqual(env['KYTY_BUFFER_JOIN_LEAP'], expected)


class SpreadLightingSwitchTest(unittest.TestCase):
    def test_only_1_turns_it_on_and_everything_else_is_not_passed_on(self):
        for inherited, expected in ((None, None), ('', None), ('0', None), ('2', None), ('on', None), ('true', None), ('1', '1'), (' 1 ', '1')):
            for local in (False, True):
                for guarded in (False, True):
                    with (
                        self.subTest(inherited=inherited, local=local, guarded=guarded),
                        patch.dict(os.environ, {} if inherited is None else {play26.SPREAD_LIGHTING_ENV: inherited}, clear=True),
                        patch.object(play26, 'display_work_area', return_value=None),
                        patch.object(play26, 'detected_gpu', return_value=card(8192)),
                        patch.object(play26, 'announce_shadow'),
                    ):
                        env = play26.game_environment(Path(tempfile.gettempdir()), local=local, guarded=guarded)
                        self.assertEqual(env.get('KYTY_SPREAD_STADIUM_LIGHTING'), expected)
                        self.assertEqual(env['KYTY_BUFFER_JOIN_LEAP'], '1')


class ShadowDefaultTest(unittest.TestCase):
    def shadow(self, inherited, detected=card(12288)):
        with (
            patch.dict(os.environ, inherited, clear=True),
            patch.object(play26, 'display_work_area', return_value=None),
            patch.object(play26, 'detected_gpu', return_value=detected) as detect,
            patch.object(play26, 'announce_shadow') as announce,
        ):
            env = play26.game_environment(Path(tempfile.gettempdir()), local=False, guarded=False)
        return env, announce.call_args.args[0], detect.call_count

    def test_explicit_values_pass_through_normalised_without_detection(self):
        for value, expected in (('2', '2'), ('on', '2'), ('ON', '2'), (' On ', '2'),
                                ('0', '0'), ('off', '0'), ('OFF', '0'), (' Off\t', '0')):
            for detected in (card(4096), card(12288)):
                with self.subTest(value=value, detected=detected):
                    env, line, detections = self.shadow({'KYTY_SHADOW_SCALE': value}, detected)
                    self.assertEqual(env['KYTY_SHADOW_SCALE'], expected)
                    self.assertEqual(env['KYTY_SHADOW_SCALE_REASON'], 'set by the player or launcher')
                    self.assertEqual(line, f"Half-size shadows: {'on' if expected == '2' else 'off'} "
                                           '(set by the player or launcher)')
                    self.assertEqual(detections, 0)

    def test_launcher_reason_is_kept(self):
        for value, reason in (('2', 'launcher auto: NVIDIA GeForce GTX 1660 Ti, 6144 MB'), ('0', 'launcher setting: off')):
            with self.subTest(value=value):
                env, line, _ = self.shadow({'KYTY_SHADOW_SCALE': value, 'KYTY_SHADOW_SCALE_REASON': reason}, card(6144))
                self.assertEqual((env['KYTY_SHADOW_SCALE'], env['KYTY_SHADOW_SCALE_REASON']), (value, reason))
                self.assertIn(reason, line)

    def test_unsupported_value_passes_through_for_the_runtime_warning(self):
        env, line, detections = self.shadow({'KYTY_SHADOW_SCALE': '3'}, card(4096))
        self.assertEqual((env['KYTY_SHADOW_SCALE'], detections), ('3', 0))
        self.assertIn('not supported, off', line)

    def test_auto_by_dedicated_memory(self):
        for megabytes, expected, sign in ((6144, '2', '<='), (7891, '2', '<='), (8192, '2', '<='), (8193, '0', '>'),
                                          (10053, '0', '>'), (12288, '0', '>')):
            for inherited in ({}, {'KYTY_SHADOW_SCALE': ''}, {'KYTY_SHADOW_SCALE': ' ', 'KYTY_SHADOW_SCALE_REASON': 'stale'}):
                with self.subTest(megabytes=megabytes, inherited=inherited):
                    env, line, detections = self.shadow(inherited, card(megabytes, 'NVIDIA GeForce GTX 1660 Ti'))
                    reason = f'auto: NVIDIA GeForce GTX 1660 Ti, {megabytes} MB dedicated {sign} 8192 MB'
                    self.assertEqual((env['KYTY_SHADOW_SCALE'], env['KYTY_SHADOW_SCALE_REASON']), (expected, reason))
                    self.assertEqual(line, f"Half-size shadows: {'on' if expected == '2' else 'off'} ({reason})")
                    self.assertEqual(detections, 1)

    def test_detection_failure_stays_off(self):
        env, line, _ = self.shadow({}, (None, 'no hardware graphics adapter found'))
        self.assertEqual((env['KYTY_SHADOW_SCALE'], env['KYTY_SHADOW_SCALE_REASON']),
                         ('0', 'auto: GPU memory unknown (no hardware graphics adapter found)'))
        self.assertEqual(line, 'Half-size shadows: off (auto: GPU memory unknown (no hardware graphics adapter found))')

    def test_anyps5_gpu_choice_drives_the_auto_rule(self):
        adapters = [('NVIDIA GeForce RTX 3060', 12 * 1024 ** 3, 4318, 0), GTX_1660_TI]
        with (
            patch.dict(os.environ, {'ANYPS5_GPU': '1660'}, clear=True),
            patch.object(play26, 'detected_gpu', REAL_DETECTED_GPU),
            patch.object(play26, '_detected_gpu', None),
            patch.object(play26, 'dxgi_adapters', return_value=adapters),
        ):
            env = {}
            line = play26.apply_shadow_default(env)
        self.assertEqual(env['KYTY_SHADOW_SCALE'], '2')
        self.assertEqual(line, 'Half-size shadows: on (auto: NVIDIA GeForce GTX 1660 Ti, 6144 MB dedicated <= 8192 MB)')

    def test_each_line_is_printed_once(self):
        with (
            patch.object(play26, 'announce_shadow', REAL_ANNOUNCE_SHADOW),
            patch.object(play26, '_shadow_announced', set()),
            patch('builtins.print') as printed,
        ):
            play26.announce_shadow('Half-size shadows: on (x)')
            play26.announce_shadow('Half-size shadows: on (x)')
            play26.announce_shadow('Half-size shadows: off (y)')
        self.assertEqual([call.args[0] for call in printed.call_args_list],
                         ['Half-size shadows: on (x)', 'Half-size shadows: off (y)'])


def setUpModule():
    # Other tests build game environments too: keep them off the real graphics adapters and quiet.
    for patcher in (patch.object(play26, 'detected_gpu', return_value=card(12288)),
                    patch.object(play26, 'announce_shadow')):
        patcher.start()
        unittest.addModuleCleanup(patcher.stop)
