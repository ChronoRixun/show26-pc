"""Play a prepared Show 26 install or run its guarded pad-file tests."""

import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from prepare26 import (
    BASE_IMAGES, DEFAULT_RUN, H2H_IMAGES, HOSTS, PACKAGED, ROOT, RUNTIME, SERVER, STAMP, TITLE, VERSION,
    box_score_supported, check_existing, render_1080p_name,
)

LAUNCHER = (RUNTIME / 'tools' if PACKAGED else RUNTIME.parent / 'scripts') / 'launch.py'
PAD = RUNTIME / 'tools' / 'pad_input.py'
TEST_ACTIVE = '.test-active.json'
SDL_MODE_FLAGS = {
    'SDL_AUDIODRIVER', 'SDL_VIDEODRIVER', 'SDL_MOUSE_AUTO_CAPTURE', 'SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN',
}


def join_address(value):
    try:
        address = IPv4Address(value)
    except ValueError:
        raise ValueError('join requires a numeric IPv4 loopback address') from None
    if not address.is_loopback:
        raise ValueError('join requires a numeric IPv4 loopback address')
    return str(address)


def game_environment(root, *, local, guarded):
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(('APS5_NET_', 'APS5_LOCAL_NP', 'APS5_SHOW26_', 'LAUNCH_', 'APS5_PAD_'))
        and key.upper() not in (SDL_MODE_FLAGS | {'APS5_NO_PAD_INPUT'})
    }
    env.update(APS5_NET_LOOPBACK_ONLY='1', APS5_LOG_TIMESTAMPS='1')
    if local:
        env.update(
            APS5_LOCAL_NP='1', APS5_NET_LOOPBACK_HOSTS=','.join(HOSTS),
            APS5_NET_LOOPBACK_TCP_PORT_MAP='10000:10026', APS5_NET_LOOPBACK_HTTPS_PORT='10443',
            APS5_NET_LOOPBACK_CA=str(root / 'certs' / 'ca.pem'),
        )
    else:
        env['APS5_NET_DISCONNECTED'] = '1'
    if guarded:
        env.update(
            APS5_NO_PAD_INPUT='1', APS5_PAD_FILE_ONLY='1', SDL_AUDIODRIVER='dummy',
            SDL_MOUSE_AUTO_CAPTURE='0', SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN='1',
            ANYPS5_WINDOW_SIZE='1280x720', LAUNCH_INPUT_GUARD='1',
            LAUNCH_INPUT_SELF_TEST='1', LAUNCH_LOW_PRIORITY='1',
        )
    else:
        env.setdefault('ANYPS5_DISPLAY_INDEX', '0')
        env.setdefault('ANYPS5_WINDOW_SIZE', '1920x1080')
    return env


def read_setup(root):
    try:
        setup = json.loads((root / STAMP).read_text(encoding='utf-8'))['inputs']
        dump = Path(setup['dump'])
        if (setup['title'], setup['version']) != (TITLE, VERSION) or root.is_relative_to(dump):
            raise ValueError('run folder does not match this package')
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(f'run prepare26.py first for {root}') from None
    return setup


def lane(root, side):
    return root if side == 'a' else root / 'peer'


def check_lane(root, side, image, guarded):
    folder = lane(root, side)
    local_names = (
        image, 'libs', 'app0/FRONTEND', 'app0/sce_module', '_sd', 'download0', 'data', '_trophy',
        'user', '_PipelineCache', 'ssl', 'certs', 'logs', 'dd-state.json', 'cpu-reports', '.play26.lock',
    )
    local_paths = (folder, *(folder / name for name in local_names))
    if any(not path.resolve().is_relative_to(root) for path in local_paths):
        raise ValueError(f'run folder has an unexpected link for side {side}')
    if not (folder / image).is_file():
        raise ValueError(f'run prepare26.py again to stage {image} for side {side}')
    if guarded:
        library = folder / 'libs' / 'libSceVideoOut.prx'
        if b'native pad-file-only ready:' not in library.read_bytes():
            raise ValueError('VideoOut lacks native pad-file-only support')


@contextmanager
def lock_lane(folder):
    import msvcrt

    with (folder / '.play26.lock').open('a+b') as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError(f'already playing in {folder}') from None
        yield


def pad(folder, button, hold_ms=300):
    subprocess.run([sys.executable, '-I', PAD, folder / 'pad.txt', button, '--hold-ms', str(hold_ms)],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)


def spawn(command, cwd, env, log, creationflags=subprocess.CREATE_NO_WINDOW):
    with log.open('xb') as output:
        return subprocess.Popen(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=creationflags)


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        process.wait(30)


def server_command(root, unlock_all_cards=None):
    command = [sys.executable, '-E', '-s', '-B', SERVER / 'olserver.py', '--run-dir', root]
    if unlock_all_cards is not None:
        command.append('--unlock-all-cards' if unlock_all_cards else '--no-unlock-all-cards')
    return command


def start_server(root, env, log, unlock_all_cards=None):
    server = spawn(server_command(root, unlock_all_cards), root, env, log)
    try:
        deadline = time.monotonic() + 30
        while server.poll() is None and time.monotonic() < deadline:
            if b'listening on' in log.read_bytes():
                print(f'Local server PID {server.pid}', flush=True)
                return server
            time.sleep(0.2)
        raise ValueError(f'local server did not start. See {log}')
    except BaseException:
        stop_process(server)
        raise


def game_command(folder, mode, image, game_log, seconds, guarded, address):
    guest = []
    if mode == 'h2h-host':
        guest = ['olHost']
    elif mode == 'h2h-join':
        guest = [f'olConnect={address}']
    if not guarded:
        return [folder / image, *guest]
    command = [sys.executable, '-I', LAUNCHER, folder, game_log, str(seconds)]
    if guest:
        command.extend(('--', *guest))
    return command


def start_game(root, side, mode, image, env, logs, seconds, guarded, address):
    folder = lane(root, side)
    game_env = env.copy()
    game_env['PATH'] = f'{folder / "libs"}{os.pathsep}{game_env.get("PATH", "")}'
    game_log = logs / f'{side}-game.log'
    if mode.startswith('h2h'):
        game_env['APS5_SHOW26_LOOPBACK_BIND'] = '127.0.0.1' if side == 'a' else '127.0.0.2'
    if mode == 'h2h':
        game_env['APS5_SHOW26_PREGAME_ROUTE'] = 'host' if side == 'a' else 'join'
        game_env['APS5_LOCAL_NP_PLAYER'] = '1' if side == 'a' else '2'
    command = game_command(folder, mode, image, game_log, seconds, guarded, address)
    if not guarded:
        game = spawn(command, folder, game_env, game_log)
        print(f'Game PID {game.pid}. Log {game_log}', flush=True)
        return game

    for name in ('launch.pid', 'launch.capture', 'launch.stop'):
        (folder / name).unlink(missing_ok=True)
    pad(folder, 'release')
    game_env.update(LAUNCH_EXE=image, APS5_PAD_INPUT_FILE=str(folder / 'pad.txt'))
    process = spawn(command, folder, game_env, logs / f'{side}-launcher.log')
    print(f'Guard PID {process.pid}. Log {game_log}', flush=True)
    return process


def dry_run(root, sides, mode, image, local, guarded, seconds, address, setup, unlock_all_cards=None):
    check_existing(root, setup)
    stamp = json.loads((root / STAMP).read_bytes())
    dump = Path(setup['dump'])
    if any(not Path(target).is_relative_to(dump) for target in stamp['junctions'].values()):
        raise ValueError('an asset junction points outside the original dump')
    paths = [root]
    commands = []
    if local:
        commands.append(server_command(root, unlock_all_cards))
        paths.extend((SERVER / 'olserver.py', SERVER / 'ol-messages.csv', root / 'certs'))
    if guarded:
        paths.extend((PAD, LAUNCHER))
    for side in sides:
        folder = lane(root, side)
        paths.extend((folder / image, folder / 'libs'))
        commands.append(game_command(folder, mode, image, root / 'logs' / f'{side}-game.log',
                                     seconds, guarded, address))
    for path in paths:
        if not path.exists() or (PACKAGED and not path.resolve().is_relative_to(ROOT)):
            raise ValueError(f'missing or external package path: {path}')
    print(json.dumps({
        'mode': mode, 'prepared_files_verified': len(stamp['files']),
        'dump_asset_junctions_verified': len(stamp['junctions']),
        'paths': [str(path.resolve()) for path in paths],
        'commands': [[str(arg) for arg in command] for command in commands],
    }, indent=2))


def online_box_score_names(root, setup, override):
    if override is None:
        return setup.get('box_score_names') is True
    if override and not box_score_supported(root / 'libs' / 'libSceNet.prx'):
        raise ValueError('the prepared runtime does not support --box-score-names')
    return override


def play(root, mode, *, guarded=False, seconds=None, address=None, dry=False, render_1080p=False,
         unlock_all_cards=None, box_score_names=None):
    if PACKAGED and not root.is_relative_to(ROOT):
        raise ValueError('choose a run directory inside the extracted package folder')
    setup = read_setup(root)
    local = mode in ('online', 'h2h')
    sides = ('a', 'b') if mode == 'h2h' else ('b',) if mode == 'h2h-join' else ('a',)
    image = {
        'offline': BASE_IMAGES[0], 'online': BASE_IMAGES[1],
        'h2h-host': H2H_IMAGES[0], 'h2h-join': H2H_IMAGES[0], 'h2h': H2H_IMAGES[1],
    }[mode]
    if mode.startswith('h2h') and not setup.get('h2h'):
        raise ValueError('prepare a new run with prepare26.py --h2h first')
    if render_1080p:
        if not setup.get('render_1080p'):
            raise ValueError('prepare a new run with prepare26.py --render-1080p first')
        image = render_1080p_name(image)
    for side in sides:
        check_lane(root, side, image, guarded)
    show_box_names = mode == 'online' and online_box_score_names(root, setup, box_score_names)
    if dry:
        dry_run(root, sides, mode, image, local, guarded, seconds, address, setup, unlock_all_cards)
        return
    with ExitStack() as locks:
        for side in sides:
            locks.enter_context(lock_lane(lane(root, side)))
        launch_session(root, sides, mode, image, local, guarded, seconds, address,
                       unlock_all_cards=unlock_all_cards, show_box_names=show_box_names)


def launch_session(root, sides, mode, image, local, guarded, seconds, address, *,
                   unlock_all_cards=None, show_box_names=False):
    env = game_environment(root, local=local, guarded=guarded)
    if show_box_names:
        env['APS5_SHOW26_BOX_SCORE_NAMES'] = '1'
    log_root = root / 'logs'
    log_root.mkdir(exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix=datetime.now().strftime('%Y%m%d-%H%M%S-') + mode + '-', dir=log_root))
    print(f'Run logs {logs}', flush=True)
    server = None
    active = []
    marker = root / TEST_ACTIVE
    try:
        if local:
            server = start_server(root, env, logs / 'server.log', unlock_all_cards)
        for side in sides:
            started = start_game(root, side, mode, image, env, logs, seconds, guarded, address)
            active.append((side, started))
        if guarded:
            deadline = time.monotonic() + 25
            while not all((lane(root, side) / 'launch.pid').is_file() for side in sides):
                if any(process.poll() is not None for _, process in active) or time.monotonic() >= deadline:
                    raise ValueError(f'an input guard did not start. See {logs}')
                time.sleep(0.1)
            for side in sides:
                pid = (lane(root, side) / 'launch.pid').read_text(encoding='ascii').strip()
                print(f'Side {side} game PID {pid}', flush=True)
            marker.write_text(json.dumps(sides), encoding='utf-8')
        while True:
            if server is not None and server.poll() is not None:
                raise ValueError(f'local server exited. See {logs / "server.log"}')
            for side, process in active:
                if process.poll() not in (None, 0):
                    raise ValueError(f'side {side} exited with code {process.returncode}. See {logs}')
            if all(process.poll() == 0 for _, process in active):
                return
            time.sleep(0.25)
    finally:
        try:
            if guarded:
                marker.unlink(missing_ok=True)
                for side, process in active:
                    if process.poll() is None:
                        (lane(root, side) / 'launch.stop').touch()
                for _, process in active:
                    process.wait()
            else:
                for _, process in active:
                    stop_process(process)
        finally:
            if server is not None:
                stop_process(server)


def control(root, action, side=None, button=None, hold_ms=300):
    read_setup(root)
    try:
        sides = json.loads((root / TEST_ACTIVE).read_text(encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        raise ValueError('no guarded test session is active') from None
    if not sides or any(value not in ('a', 'b') for value in sides):
        raise ValueError('invalid test session marker')
    if action == 'pad':
        if side not in sides:
            raise ValueError(f'test side {side} is not active')
        pad(lane(root, side), button, hold_ms)
    else:
        for active in sides:
            (lane(root, active) / 'launch.stop').touch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=DEFAULT_RUN,
                        help=f'prepared directory (default {DEFAULT_RUN.relative_to(ROOT)})')
    parser.add_argument('--dry-run', action='store_true', help='verify paths without launching any processes')
    parser.add_argument('--render-1080p', action='store_true', help='use the prepared 1080p render table')
    parser.add_argument('--unlock-all-cards', action=argparse.BooleanOptionalAction, default=None,
                        help='override the prepared run\'s unlock-all-cards.json for this Play')
    parser.add_argument('--box-score-names', action=argparse.BooleanOptionalAction, default=None,
                        help='override the prepared run\'s online DD box-score and line-score names')
    commands = parser.add_subparsers(dest='mode', required=True)
    for mode in ('offline', 'online', 'h2h-host', 'h2h-join'):
        command = commands.add_parser(mode)
        if mode == 'h2h-join':
            command.add_argument('address')
    tests = commands.add_parser('test', help='pad-only test with a hidden, guarded window')
    actions = tests.add_subparsers(dest='action', required=True)
    for mode in ('offline', 'online', 'h2h'):
        action = actions.add_parser(mode)
        action.add_argument('--seconds', type=int, default=1100 if mode == 'h2h' else 420)
    pad_cmd = actions.add_parser('pad')
    pad_cmd.add_argument('button')
    pad_cmd.add_argument('--side', choices=('a', 'b'), default='a')
    pad_cmd.add_argument('--hold-ms', type=int, default=300)
    actions.add_parser('stop')
    args = parser.parse_args()
    try:
        if sys.platform != 'win32':
            raise ValueError('this launcher requires Windows')
        root = args.run.resolve()
        if args.mode != 'test':
            address = join_address(args.address) if args.mode == 'h2h-join' else None
            play(root, args.mode, address=address, dry=args.dry_run, render_1080p=args.render_1080p,
                 unlock_all_cards=args.unlock_all_cards, box_score_names=args.box_score_names)
        elif args.action in ('stop', 'pad'):
            if args.dry_run:
                raise ValueError('--dry-run needs a play mode')
            control(root, args.action, getattr(args, 'side', None), getattr(args, 'button', None),
                    getattr(args, 'hold_ms', 300))
        else:
            if args.seconds < 65:
                raise ValueError('allow at least 65 seconds for the input guard check')
            play(root, args.action, guarded=True, seconds=args.seconds, dry=args.dry_run,
                 render_1080p=args.render_1080p, unlock_all_cards=args.unlock_all_cards,
                 box_score_names=args.box_score_names)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Play failed: {error}\n')
    except KeyboardInterrupt:
        parser.exit(130)


if __name__ == '__main__':
    main()
