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
from prepare26 import BOX_SCORE_HOOK


class PreparedAssetsTest(unittest.TestCase):
    def test_guarded_dry_run_selects_the_requested_prepared_height(self):
        with (
            patch.object(play26, 'read_setup', return_value={'render_height': 900}),
            patch.object(play26, 'check_lane') as preflight,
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
        self.enterContext(patch.object(play26, 'read_setup', return_value={'h2h': True}))
        self.enterContext(patch.object(play26, 'check_lane'))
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
            if self.elapsed >= 4:
                self.game.poll.return_value = self.peer.poll.return_value = 0

        self.elapsed = 0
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
    def test_capabilities_print_render_sizes(self):
        result = subprocess.run([sys.executable, '-B', str(Path(play26.__file__)), '--capabilities'],
                                capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['render_sizes'], ['full', '1080p', '900p', '720p'])
        self.assertEqual(data['experimental_render_sizes'], ['900p', '720p'])
