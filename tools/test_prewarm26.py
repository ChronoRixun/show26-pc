import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from prepare26 import ROOT, STAMP, TITLE, VERSION, sha256


@unittest.skipUnless(sys.platform == 'win32', 'Windows prepared runs')
class PrewarmTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run = self.root / 'game'
        self.run.mkdir()
        self.sandbox = self.root / 'sandbox'
        self.sandbox.mkdir()

    def test_stages_only_prepared_offline_files(self):
        from prewarm26 import stage_offline_run

        files = ('app-720.exe', 'app-online-720.exe', 'libs/libSceAgcDriver.prx',
                 'app0/eboot.bin', 'certs/local.key', '_sd/player-save')
        for name in files:
            path = self.run / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding='ascii')
        (self.run / STAMP).write_text(json.dumps({
            'files': {name: sha256(self.run / name) for name in files}, 'junctions': {},
        }), encoding='ascii')
        stage_offline_run(self.run, self.sandbox, 'app-720.exe', self.root / 'disc')
        self.assertEqual(sorted(p.relative_to(self.sandbox).as_posix() for p in self.sandbox.rglob('*') if p.is_file()),
                         ['app-720.exe', 'app0/eboot.bin', 'libs/libSceAgcDriver.prx'])

    def test_rejects_a_redirected_asset(self):
        from prewarm26 import stage_offline_run

        (self.run / 'app.exe').touch()
        (self.run / STAMP).write_text(json.dumps({
            'files': {'app.exe': 'digest'}, 'junctions': {'app0/PS5': str(self.root / 'elsewhere')},
        }), encoding='ascii')
        with patch('prewarm26.file_matches', return_value=True), self.assertRaisesRegex(ValueError, 'asset'):
            stage_offline_run(self.run, self.sandbox, 'app.exe', self.root / 'disc')

    def prepare_cache(self):
        from prewarm26 import CACHE

        cache = self.sandbox / CACHE
        cache.mkdir()
        for name in (f'{TITLE}.bin', f'{TITLE}.shaders', f'{TITLE}_{VERSION}.kpm', f'{TITLE}_{VERSION}.code'):
            (cache / name).write_bytes(b'test data')
        return cache

    def test_publishes_the_complete_cache_directory(self):
        from prewarm26 import CACHE, promote_cache

        source = self.prepare_cache()
        promote_cache(self.sandbox, self.run)
        self.assertFalse(source.exists())
        self.assertEqual((self.run / CACHE / f'{TITLE}_{VERSION}.kpm').read_bytes(), b'test data')

    def test_existing_or_incomplete_cache_is_left_alone(self):
        from prewarm26 import CACHE, promote_cache

        source = self.prepare_cache()
        (source / f'{TITLE}.bin').unlink()
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            promote_cache(self.sandbox, self.run)
        self.assertFalse((self.run / CACHE).exists())
        (source / f'{TITLE}.bin').write_bytes(b'test data')
        (self.run / CACHE).mkdir()
        with self.assertRaises(FileExistsError):
            promote_cache(self.sandbox, self.run)
        self.assertEqual(list((self.run / CACHE).iterdir()), [])
        self.assertTrue(source.exists())

    def test_routes_by_ordered_complete_screen_events(self):
        from prewarm26 import ScreenLog

        path = self.sandbox / 'game.log'
        screens = ScreenLog(path)
        self.assertFalse(screens.poll(b'TeamSelect'))
        path.write_bytes(b'uiEngine: Entering screen: [TitleLoadingScreen->TeamSelect (0)]')
        self.assertFalse(screens.poll(b'TeamSelect'))
        with path.open('ab') as file:
            file.write(b'\nuiEngine: Entering screen: [TitleLoadingScreen->StadiumSelect (0)]\n')
        self.assertTrue(screens.poll(b'TeamSelect'))
        self.assertTrue(screens.poll(b'StadiumSelect'))
        self.assertFalse(screens.poll(b'TeamSelect'))

    def run_recipe(self, *, scorebar, fresh=False, after_network=None):
        from prewarm26 import field_route

        title = ('TitleLoadingScreen->TitleLoadingScreen (0)',)
        login = 'TitleLoadingScreen->ol_OnlineEntry (0)'
        modal = 'Selection Box 2->Selection Box 2 (0)'
        explorer = ('TitleLoadingScreen->BootFlowConfig (8)', modal)
        if fresh:
            title += ('TitleLoadingScreen->BootFlowConfig (1)', login,
                      'Online Icons->Online Icons (0)', 'Online Icons->Online Icons (0)')
            title += ('TitleLoadingScreen->BootFlowConfig (4)',) if after_network else explorer
        else:
            title += (login, 'TitleLoadingScreen->GameModesMain (60)', modal)
        timeline = ('TitleLoadingScreen->TeamSelect (0)', 'TitleLoadingScreen->StadiumSelect (0)')
        if fresh:
            timeline += ('TitleLoadingScreen->SelectStarter (0)', 'TitleLoadingScreen->PreGameLineup (0)')
        timeline += ('LaunchGame->StartingLineup (0)', 'PresSkip->PresSkip (0)')
        if scorebar:
            timeline += ('Scorebar->Scorebar (0)',)
        path = self.sandbox / 'game.log'

        def emit(events):
            with path.open('a', encoding='ascii') as log:
                for event in events:
                    log.write(f'uiEngine: Entering screen: [{event}]\n')

        emit(title if fresh else title + timeline)
        now = 0
        dialog_at = None

        def sleep(seconds):
            nonlocal now, dialog_at
            now += seconds
            if dialog_at is not None and now >= dialog_at:
                emit((modal,))
                dialog_at = None

        progress = []
        buttons = []

        def press(button, _):
            nonlocal dialog_at
            buttons.append(button)
            if not fresh or len(buttons) < 7:
                return
            if len(buttons) > 8:
                if isinstance(after_network, tuple):
                    self.fail('sent input after entering the tutorial')
                decline = 11 if after_network == 'explorer' else 10
                if after_network not in ('main', 'superseded') and len(buttons) == decline:
                    self.assertEqual(buttons[-2:], ['down', 'cross'])
                    emit(('TitleLoadingScreen->GameModesMain (0)',) + timeline)
                return
            if not after_network:
                return
            if len(buttons) == 7:
                # The network error can arrive later than the old six-second retry.
                dialog_at = now + (8 if after_network == 'main' else .2)
            elif len(buttons) == 8:
                self.assertIsNone(dialog_at, 'confirmed before the dialog appeared')
                self.assertEqual(button, 'cross')
                if after_network == 'main':
                    emit(('TitleLoadingScreen->GameModesMain (59)', 'TitleLoadingScreen->GameModesMain (60)') + timeline)
                elif after_network == 'explorer':
                    emit(explorer)
                elif after_network == 'superseded':
                    emit((explorer[0], 'TitleLoadingScreen->GameModesMain (0)') + timeline)
                elif isinstance(after_network, tuple):
                    emit(after_network)

        with patch('prewarm26.time.monotonic', side_effect=lambda: now), patch('prewarm26.time.sleep', side_effect=sleep):
            field_route(path, lambda: None, press, lambda message: progress.append((now, message)))
        return progress, now, buttons

    def test_waits_two_minutes_on_the_field(self):
        progress, end, _ = self.run_recipe(scorebar=True)
        self.assertIn('first two minutes', progress[-1][1])
        self.assertGreaterEqual(end - progress[-1][0], 120)

    def test_missing_scorebar_is_a_failure(self):
        with self.assertRaisesRegex(ValueError, 'timed out waiting for Scorebar'):
            self.run_recipe(scorebar=False)

    def test_fresh_profile_finishes_setup_and_declines_options_explorer(self):
        progress, _, buttons = self.run_recipe(scorebar=True, fresh=True)
        self.assertEqual(buttons[:10], ['cross', 'down', 'down', 'down', 'down', 'down', 'cross',
                                       'cross', 'down', 'cross'])
        self.assertIn('first two minutes', progress[-1][1])

    def test_fresh_profile_dismisses_network_dialog_before_options_explorer(self):
        progress, _, buttons = self.run_recipe(scorebar=True, fresh=True, after_network='explorer')
        self.assertEqual(buttons[7:14], ['cross', 'cross', 'down', 'cross', 'down', 'down', 'cross'])
        self.assertIn('first two minutes', progress[-1][1])

    def test_network_dialog_can_go_straight_to_main_menu(self):
        _, _, buttons = self.run_recipe(scorebar=True, fresh=True, after_network='main')
        self.assertEqual(buttons[7:11], ['cross', 'down', 'down', 'cross'])

    def test_declines_options_explorer_under_network_error_without_reentry(self):
        progress, _, buttons = self.run_recipe(scorebar=True, fresh=True, after_network='unchanged')
        self.assertEqual(buttons[7:13], ['cross', 'down', 'cross', 'down', 'down', 'cross'])
        self.assertIn('first two minutes', progress[-1][1])

    def test_already_open_main_menu_supersedes_explorer(self):
        _, _, buttons = self.run_recipe(scorebar=True, fresh=True, after_network='superseded')
        self.assertEqual(buttons[7:11], ['cross', 'down', 'down', 'cross'])

    def test_unexpected_tutorial_stops_without_more_input(self):
        # Both traces start practice at StadiumSelect 11. Also catch a partial
        # log beginning at either OnRamp panel, before the repeating modal.
        for events in (
            ('TitleLoadingScreen->StadiumSelect (11)', 'LaunchGame->LaunchGame (0)',
             'LaunchGame->StartingLineup (0)'),
            ('PM_Main_Alternate->PM_Main_Alternate (27)', 'PM_Main_Alternate->OnRamp_Panels (1)'),
            ('PM_Main_Alternate->BootFlowConfig (0)', 'PM_Main_Alternate->OnRamp_Panels (0)',
             'Selection Box 2->Selection Box 2 (0)'),
        ):
            with self.subTest(events=events), self.assertRaisesRegex(ValueError, 'Options Explorer tutorial'):
                self.run_recipe(scorebar=True, fresh=True, after_network=events)

    def load_guard(self):
        spec = importlib.util.spec_from_file_location('prewarm_guard', ROOT / 'anykyty/scripts/launch.py')
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        return guard

    def test_guard_refuses_launch_below_16_gib(self):
        guard = self.load_guard()
        game_log = self.sandbox / 'game.log'
        args = ['launch.py', str(self.sandbox), str(game_log), '720', 'LAUNCH_INPUT_GUARD=1',
                'LAUNCH_RAM_WATCHDOG=1', 'APS5_PAD_FILE_ONLY=1', 'APS5_PAD_INPUT_FILE=pad.txt']
        with (
            patch.object(guard.sys, 'argv', args),
            patch.object(guard, 'use_physical_screen_coordinates'),
            patch.object(guard, 'cursor_state', return_value=(None, None, None)),
            patch.object(guard, 'available_ram', return_value=(16 << 30) - 1),
            patch.object(guard.subprocess, 'Popen') as spawn,
            self.assertRaisesRegex(RuntimeError, '16 GiB'),
        ):
            guard.main()
        spawn.assert_not_called()

    def test_guard_stops_its_game_below_3_gib(self):
        guard = self.load_guard()
        game_log = self.sandbox / 'game.log'
        game_log.touch()
        process = Mock(pid=123, **{'poll.side_effect': [None, 1]})
        with (
            patch.object(guard, 'available_ram', return_value=(3 << 30) - 1),
            patch.object(guard.u32, 'SetWinEventHook', return_value=1),
            patch.object(guard.u32, 'UnhookWinEvent'),
        ):
            result = guard.monitor_input_run(process, self.sandbox, game_log, 0, 720, False, True, True)
        self.assertEqual(result, 2)
        process.kill.assert_called_once_with()
        self.assertIn('less than 3 GiB', (self.sandbox / 'launch.capture').read_text())
