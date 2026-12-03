from contextlib import ExitStack, nullcontext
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
