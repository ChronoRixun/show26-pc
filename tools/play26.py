"""Play a prepared Show 26 install or run its guarded pad-file tests."""

import argparse
from contextlib import contextmanager, ExitStack, nullcontext, suppress
import ctypes
from ctypes import wintypes as win
from datetime import datetime, timedelta, timezone
import hashlib
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

from pkg_metadata26 import PLAYGO, PLAYGO_CHUNK_COUNT, PLAYGO_MIN_PACKAGE_CHUNKS_ENV
from prepare26 import (
    BASE_IMAGES, DEFAULT_RUN, FILE_LIST, H2H_IMAGES, HOSTS, PACKAGED, ROOT, RUNTIME, SERVER, STAMP, TITLE, VERSION,
    PIPELINE_ASSET, PIPELINE_SHA256, RENDER_SIZES, box_score_supported, check_existing, damaged_game_files,
    START_FILE, game_folder_state, listed_game_files, missing_at_start, prepared_render_height, render_height_name,
)
from uniform_cache26 import (
    COMPRESSOR_HASHES, READBACK_SWITCH, SHADER_SELECTION, readback_forced, readback_requested, repair_blank_uniforms,
)

# The same module handles port diagnostics when olserver is run directly.
sys.path.append(str(SERVER))
from local_ports import (
    BIND, CONFLICT_PREFIX, HTTPS_PORT, PORT, conflict_message, is_port_conflict,
    port_owners, process_arguments, run_folder,
)
from player_name import LOCAL_NAME_ENV, validated_player_name

LAUNCHER = (RUNTIME / 'tools' if PACKAGED else RUNTIME.parent / 'scripts') / 'launch.py'
PAD = RUNTIME / 'tools' / 'pad_input.py'
TEST_ACTIVE = '.test-active.json'
GAME_FILES_CHECKED = 'logs/game-files-checked.json'
GAME_FILES_DAYS = 7
SERVER_PID = '.olserver.pid'
MENU_SETTLE_SECONDS = 1.0
# A message over the finished online menu, such as the one after a roster update,
# still counts as the menu when the game keeps running this long behind it.
MENU_MESSAGE_SETTLE_SECONDS = 5.0
MENU_EVENTS = re.compile(
    rb'uiEngine: Entering screen: \[(?P<source>[^\]\r\n]+?)->(?P<screen>[^\]\r\n]+?) \((?P<state>\d+)\)\]'
    rb'|sceKernelOpen\] path=/app0/PS5/UI/MOVIES/BACKGROUND/MAINMENU_[A-Z0-9_]+\.BK2(?= )'
)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
SYNCHRONIZE = 0x100000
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


UPSCALE_ENV = 'ANYPS5_UPSCALE'
SHARPNESS_ENV = 'ANYPS5_FSR_SHARPNESS'
FSR_DEFAULT_SHARPNESS = '0.5'


def apply_upscale_default(env, render_height):
    """FSR 1 for a reduced render size unless the player chose a present filter.

    With --render-height or --render-1080p the game draws a smaller image and the runtime scales it to the window;
    FSR 1 (EASU + RCAS) sharpens that. ANYPS5_UPSCALE=none in any case turns it off; other values pass through.
    """
    value = env.get(UPSCALE_ENV)
    if value and value.strip().lower() == 'none':
        env[UPSCALE_ENV] = 'none'
    elif render_height and not value:
        env[UPSCALE_ENV] = 'fsr'
    # 0.5 tested better than the runtime's 0.2 (less grass and dirt grain, still clearly sharp); a player value wins.
    if env.get(UPSCALE_ENV) == 'fsr' and not env.get(SHARPNESS_ENV):
        env[SHARPNESS_ENV] = FSR_DEFAULT_SHARPNESS


GPU_NAME_ENV = 'ANYPS5_GPU'
SHADOW_SCALE_ENV = 'KYTY_SHADOW_SCALE'
SHADOW_REASON_ENV = 'KYTY_SHADOW_SCALE_REASON'
TEXTURE_HEADROOM_ENV = 'KYTY_VRAM_REUSE_HEADROOM'
BUFFER_STEPS_ENV = 'KYTY_BUFFER_JOIN_LEAP'
SPREAD_LIGHTING_ENV = 'KYTY_SPREAD_STADIUM_LIGHTING'
# Half-size shadow maps by default at this much dedicated graphics memory or less. 8 GB cards report 8192 MB or a
# little less through DXGI, 10 GB cards about 10 GB. The launcher uses the same rule. On an 8 GB card the smaller
# maps also halve the second pause after a pitch; bigger cards get KYTY_VRAM_REUSE_HEADROOM for it.
SHADOW_AUTO_MAX_MB = 8192
SHADOW_VALUES = {'2': '2', 'on': '2', '0': '0', 'off': '0'}
DXGI_ADAPTER_FLAG_SOFTWARE = 2
DXGI_ERROR_NOT_FOUND = 0x887A0002
# {770aae78-f26f-4dba-a829-253c83d1b387}
IID_IDXGIFactory1 = (0x770AAE78, 0xF26F, 0x4DBA, (0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))


class _GUID(ctypes.Structure):
    _fields_ = [('Data1', ctypes.c_uint32), ('Data2', ctypes.c_uint16), ('Data3', ctypes.c_uint16),
                ('Data4', ctypes.c_ubyte * 8)]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ('Description', ctypes.c_wchar * 128), ('VendorId', ctypes.c_uint), ('DeviceId', ctypes.c_uint),
        ('SubSysId', ctypes.c_uint), ('Revision', ctypes.c_uint), ('DedicatedVideoMemory', ctypes.c_size_t),
        ('DedicatedSystemMemory', ctypes.c_size_t), ('SharedSystemMemory', ctypes.c_size_t),
        ('AdapterLuidLow', ctypes.c_uint32), ('AdapterLuidHigh', ctypes.c_int32), ('Flags', ctypes.c_uint),
    ]


def _com_method(pointer, index, *argtypes):
    """Method `index` of the COM interface at `pointer` (a c_void_p), with an HRESULT result kept as an integer."""
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return prototype(vtable[index])


def _com_release(pointer):
    if pointer:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
            ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(pointer)


def dxgi_adapters():
    """(name, dedicated bytes, vendor id, flags) for each DXGI adapter, in DXGI order. Raises OSError on failure."""
    if sys.platform != 'win32':
        raise OSError('DXGI needs Windows')
    dxgi = ctypes.WinDLL('dxgi')
    create = dxgi.CreateDXGIFactory1
    create.restype = ctypes.c_long
    create.argtypes = (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    iid = _GUID(IID_IDXGIFactory1[0], IID_IDXGIFactory1[1], IID_IDXGIFactory1[2], (ctypes.c_ubyte * 8)(*IID_IDXGIFactory1[3]))
    factory = ctypes.c_void_p()
    result = create(ctypes.byref(iid), ctypes.byref(factory))
    if result < 0 or not factory:
        raise OSError(f'CreateDXGIFactory1 failed (0x{result & 0xFFFFFFFF:08X})')
    adapters = []
    try:
        # IDXGIFactory1::EnumAdapters1 is vtable slot 12; IDXGIAdapter1::GetDesc1 is slot 10.
        enum_adapters = _com_method(factory, 12, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        for index in range(64):
            adapter = ctypes.c_void_p()
            result = enum_adapters(factory, index, ctypes.byref(adapter))
            if (result & 0xFFFFFFFF) == DXGI_ERROR_NOT_FOUND:
                break
            if result < 0 or not adapter:
                raise OSError(f'EnumAdapters1({index}) failed (0x{result & 0xFFFFFFFF:08X})')
            try:
                desc = _DXGI_ADAPTER_DESC1()
                result = _com_method(adapter, 10, ctypes.POINTER(_DXGI_ADAPTER_DESC1))(adapter, ctypes.byref(desc))
                if result < 0:
                    raise OSError(f'GetDesc1 failed (0x{result & 0xFFFFFFFF:08X})')
                adapters.append((desc.Description, int(desc.DedicatedVideoMemory), int(desc.VendorId), int(desc.Flags)))
            finally:
                _com_release(adapter)
    finally:
        _com_release(factory)
    return adapters


def gpu_info(adapters=None):
    """(info, None) for the graphics card the game will most likely use, or (None, short reason). Never raises.

    info is {'adapter', 'dedicated_mb', 'vendor_id', 'chosen_by'}. Software adapters are skipped. With ANYPS5_GPU set,
    the first adapter whose name contains it (any case) is chosen, as the runtime chooses its Vulkan device; otherwise
    the adapter with the most dedicated memory.
    """
    try:
        if adapters is None:
            adapters = dxgi_adapters()
        hardware = [adapter for adapter in adapters if not adapter[3] & DXGI_ADAPTER_FLAG_SOFTWARE]
        if not hardware:
            return None, 'no hardware graphics adapter found'
        requested = os.environ.get(GPU_NAME_ENV, '').strip()
        if requested:
            matching = [adapter for adapter in hardware if requested.lower() in adapter[0].lower()]
            if not matching:
                return None, f'{GPU_NAME_ENV} matches no graphics adapter'
            chosen, chosen_by = matching[0], GPU_NAME_ENV
        else:
            chosen, chosen_by = max(hardware, key=lambda adapter: adapter[1]), 'largest-dedicated'
        return {
            'adapter': chosen[0].strip(), 'dedicated_mb': chosen[1] // (1024 * 1024), 'vendor_id': chosen[2],
            'chosen_by': chosen_by,
        }, None
    except Exception as error:  # noqa: BLE001 - detection must never stop a launch
        return None, (str(error) or type(error).__name__)[:120]


_detected_gpu = None


def detected_gpu():
    """gpu_info() once per process."""
    global _detected_gpu
    if _detected_gpu is None:
        _detected_gpu = gpu_info()
    return _detected_gpu


def gpu_info_json():
    info, reason = gpu_info()
    return json.dumps({'schema': 1, **info} if info is not None else {'schema': 1, 'error': reason})


def apply_shadow_default(env):
    """Half-size shadow maps (KYTY_SHADOW_SCALE=2) by default on cards with SHADOW_AUTO_MAX_MB or less.

    A value the player or launcher set wins: 2/on and 0/off (any case) are normalised to 2 and 0, and a
    KYTY_SHADOW_SCALE_REASON they set is kept. Only an unset or empty KYTY_SHADOW_SCALE runs the automatic rule, which
    always writes both variables. Returns the line play26 prints.
    """
    value = env.get(SHADOW_SCALE_ENV, '').strip()
    if value:
        normalised = SHADOW_VALUES.get(value.lower())
        if normalised is not None:
            env[SHADOW_SCALE_ENV] = normalised
        if not env.get(SHADOW_REASON_ENV, '').strip():
            env[SHADOW_REASON_ENV] = 'set by the player or launcher'
        state = {'2': 'on', '0': 'off'}.get(normalised, f'{SHADOW_SCALE_ENV}={value} is not supported, off')
        return f'Half-size shadows: {state} ({env[SHADOW_REASON_ENV]})'
    info, failure = detected_gpu()
    if info is None:
        env[SHADOW_SCALE_ENV] = '0'
        env[SHADOW_REASON_ENV] = f'auto: GPU memory unknown ({failure})'
    else:
        small = info['dedicated_mb'] <= SHADOW_AUTO_MAX_MB
        env[SHADOW_SCALE_ENV] = '2' if small else '0'
        env[SHADOW_REASON_ENV] = (f"auto: {info['adapter']}, {info['dedicated_mb']} MB dedicated "
                                  f"{'<=' if small else '>'} {SHADOW_AUTO_MAX_MB} MB")
    return f"Half-size shadows: {'on' if env[SHADOW_SCALE_ENV] == '2' else 'off'} ({env[SHADOW_REASON_ENV]})"


_shadow_announced = set()


def announce_shadow(line):
    """Print each distinct shadow line once per process (a prewarm and the session share one environment rule)."""
    if line not in _shadow_announced:
        _shadow_announced.add(line)
        print(line, flush=True)


def game_environment(root, *, local, guarded, playgo_min_package_chunks=None, render_height=0):
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(('APS5_NET_', 'APS5_LOCAL_NP', 'APS5_SHOW26_', 'LAUNCH_', 'APS5_PAD_'))
        and key.upper() not in (SDL_MODE_FLAGS | {'APS5_NO_PAD_INPUT', SHADER_SELECTION, PLAYGO_MIN_PACKAGE_CHUNKS_ENV})
    }
    env.update(APS5_NET_LOOPBACK_ONLY='1', APS5_LOG_TIMESTAMPS='1')
    if playgo_min_package_chunks == PLAYGO_CHUNK_COUNT:
        env[PLAYGO_MIN_PACKAGE_CHUNKS_ENV] = str(PLAYGO_CHUNK_COUNT)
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
        if os.environ.get('SHOW26_TEST_RAM_WATCHDOG') == '1':
            env['LAUNCH_RAM_WATCHDOG'] = '1'
    else:
        env.setdefault('ANYPS5_DISPLAY_INDEX', '0')
        if 'ANYPS5_WINDOW_SIZE' not in env:
            size = default_window_size(env['ANYPS5_DISPLAY_INDEX'])
            if size is not None:
                env['ANYPS5_WINDOW_SIZE'] = f'{size[0]}x{size[1]}'
    apply_upscale_default(env, render_height)
    # Keeps textures longer to avoid a pause after each pitch. The runtime ignores it when it has under 8 GiB to use.
    if not env.get(TEXTURE_HEADROOM_ENV, '').strip():
        env[TEXTURE_HEADROOM_ENV] = '1'
    # While a stadium loads, one buffer grows in about 40 small steps and leaves a full copy at every step. Larger steps
    # lower the highest use of graphics memory in that moment.
    if not env.get(BUFFER_STEPS_ENV, '').strip():
        env[BUFFER_STEPS_ENV] = '1'
    # Experimental, off unless the player turns it on: the game's stadium lighting is computed over several frames instead of
    # in one long frame at each new batter. The runtime only accepts 1; anything else is off and isn't passed on.
    if env.get(SPREAD_LIGHTING_ENV, '').strip() == '1':
        env[SPREAD_LIGHTING_ENV] = '1'
    else:
        env.pop(SPREAD_LIGHTING_ENV, None)
    announce_shadow(apply_shadow_default(env))
    return env


PREFERRED_WINDOW_SIZE = (1920, 1080)
# The runtime's DisplayWindowMinimumWidth/Height.
MINIMUM_WINDOW_SIZE = (320, 180)
# What a resizable window adds around its client area at 100% scale (left+right, caption+bottom).
FALLBACK_WINDOW_FRAME = (16, 39)


def fitted_window_size(work_area, frame=FALLBACK_WINDOW_FRAME):
    """Largest 16:9 client size up to 1920x1080 whose framed window fits the work area, or None."""
    room_width, room_height = work_area[0] - frame[0], work_area[1] - frame[1]
    step = min(room_width // 16, room_height // 9, PREFERRED_WINDOW_SIZE[0] // 16)
    size = (16 * step, 9 * step)
    if size[0] < MINIMUM_WINDOW_SIZE[0] or size[1] < MINIMUM_WINDOW_SIZE[1]:
        return None
    return size


class MonitorInfo(ctypes.Structure):
    _fields_ = (('size', win.DWORD), ('monitor', win.RECT), ('work', win.RECT), ('flags', win.DWORD))


def display_work_area(index):
    """Work area and window frame, in physical pixels, of the runtime's display `index`, or None.

    The runtime is per-monitor DPI aware and numbers displays like SDL2 on Windows: the primary
    monitor first, then the others in EnumDisplayMonitors order.
    """
    user = ctypes.WinDLL('user32', use_last_error=True)
    set_context = user.SetThreadDpiAwarenessContext
    set_context.argtypes = (ctypes.c_void_p,)
    set_context.restype = ctypes.c_void_p
    previous = set_context(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    try:
        monitors = []
        callback_type = ctypes.WINFUNCTYPE(win.BOOL, win.HMONITOR, win.HDC, ctypes.POINTER(win.RECT), win.LPARAM)
        get_info = user.GetMonitorInfoW
        get_info.argtypes = (win.HMONITOR, ctypes.POINTER(MonitorInfo))
        get_info.restype = win.BOOL

        def collect(monitor, _dc, _rect, _data):
            info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
            if get_info(monitor, ctypes.byref(info)):
                monitors.append((bool(info.flags & 1), info.work, monitor))  # MONITORINFOF_PRIMARY
            return True

        enum = user.EnumDisplayMonitors
        enum.argtypes = (win.HDC, ctypes.POINTER(win.RECT), callback_type, win.LPARAM)
        enum.restype = win.BOOL
        if not enum(None, None, callback_type(collect), 0):
            return None
        ordered = [entry for entry in monitors if entry[0]] + [entry for entry in monitors if not entry[0]]
        if not 0 <= index < len(ordered):
            return None
        _, work, monitor = ordered[index]
        dpi_x, dpi_y = win.UINT(), win.UINT()
        get_dpi = ctypes.WinDLL('shcore').GetDpiForMonitor
        get_dpi.argtypes = (win.HMONITOR, ctypes.c_int, ctypes.POINTER(win.UINT), ctypes.POINTER(win.UINT))
        get_dpi.restype = ctypes.c_long
        frame = FALLBACK_WINDOW_FRAME
        if get_dpi(monitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:  # MDT_EFFECTIVE_DPI
            rect = win.RECT(0, 0, 0, 0)
            adjust = user.AdjustWindowRectExForDpi
            adjust.argtypes = (ctypes.POINTER(win.RECT), win.DWORD, win.BOOL, win.DWORD, win.UINT)
            adjust.restype = win.BOOL
            if adjust(ctypes.byref(rect), 0x00CF0000, False, 0, dpi_y.value):  # WS_OVERLAPPEDWINDOW, as SDL2
                frame = (rect.right - rect.left, rect.bottom - rect.top)
        return (work.right - work.left, work.bottom - work.top), frame
    finally:
        if previous:
            set_context(previous)


def default_window_size(display_index):
    """A window that fits the chosen display with its title bar on screen (show26-pc #11).

    None leaves ANYPS5_WINDOW_SIZE unset, so the runtime sizes the window to 60% of the display.
    """
    try:
        found = display_work_area(int(display_index))
    except (OSError, AttributeError, ValueError):
        return None
    return None if found is None else fitted_window_size(*found)


def read_setup(root):
    try:
        setup = json.loads((root / STAMP).read_text(encoding='utf-8'))['inputs']
        dump = Path(setup['dump'])
        if (setup['title'], setup['version']) != (TITLE, VERSION) or root.is_relative_to(dump):
            raise ValueError('run folder does not match this package')
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(f'run prepare26.py first for {root}') from None
    return setup


class GameExited(ValueError):
    """The game process ended with an error code."""


def file_problems(problems):
    shown = ', '.join(f'{name} ({problem})' for name, problem in problems[:5])
    return shown + (f', and {len(problems) - 5} more' if len(problems) > 5 else '')


def check_game_start(root, side, setup):
    junctions = json.loads((root / STAMP).read_text(encoding='utf-8'))['junctions'].values()
    dump = Path(setup['dump'])
    try:
        size = dict(listed_game_files(lane(root, side) / 'app0' / FILE_LIST)).get(START_FILE)
    except (OSError, ValueError):
        size = None  # the warning reports an unreadable list
    if problems := missing_at_start(dump, junctions, size):
        raise ValueError(f'The game files are incomplete or damaged: {file_problems(problems)}. Check that the drive is connected, '
                         f'or copy your complete PS5 app0 folder back to {dump}, then press Play again.')


def warn_about_game_files(root, side, setup):
    """Warn before Play without stopping it. A clean result is reused until a game folder changes or a week passes."""
    dump = Path(setup['dump'])
    record = root / GAME_FILES_CHECKED
    try:
        files = listed_game_files(lane(root, side) / 'app0' / FILE_LIST)
        state = game_folder_state(dump, files)
        now = time.time()
        try:
            last = json.loads(record.read_text(encoding='utf-8'))
            if last['state'] == state and 0 <= now - last['checked'] < GAME_FILES_DAYS * 86400:
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        problems = damaged_game_files(dump, files, read_shaders=False)
        if not problems:
            record.parent.mkdir(exist_ok=True)
            record.write_text(json.dumps({'state': state, 'checked': now}), encoding='utf-8')
            print(f'Checked {len(files):,} game files: none are missing or have the wrong size.', flush=True)
            return
    except (OSError, ValueError) as reason:
        print(f'The game files could not be checked: {reason}', file=sys.stderr, flush=True)
        return
    with suppress(OSError):
        record.unlink(missing_ok=True)
    print(f'Warning: some game files are missing or have the wrong size: {file_problems(problems)}. Parts of the game may '
          f'look wrong, or it may close. To fix this, copy your complete PS5 app0 folder back to {dump}.', flush=True)


def explain_game_exit(root, side, setup, error):
    """Name damaged game files after a crash. A failed check must not hide the original error."""
    dump = Path(setup['dump'])
    try:
        problems = damaged_game_files(dump, listed_game_files(lane(root, side) / 'app0' / FILE_LIST))
    except (OSError, ValueError) as reason:
        print(f'The game files could not be checked: {reason}', file=sys.stderr, flush=True)
        return error
    if not problems:
        print('Checked the game files after the error: none are missing or have the wrong size.', flush=True)
        return error
    return GameExited(f'Some game files are missing or damaged, which can make the game close: {file_problems(problems)}. '
                      f'Copy your complete PS5 app0 folder back to {dump}, then press Play again. ({error})')


def lane(root, side):
    return root if side == 'a' else root / 'peer'


def check_lane(root, side, image, guarded):
    folder = lane(root, side)
    local_names = (
        image, 'libs', 'app0/FRONTEND', 'app0/sce_module', '_sd', 'download0', 'data', '_trophy',
        'user', '_PipelineCache', 'ssl', 'certs', 'logs', 'dd-state.json', 'cpu-reports', '.play26.lock',
        SERVER_PID,
    )
    local_paths = (folder, *(folder / name for name in local_names))
    if any(not path.resolve().is_relative_to(root) for path in local_paths):
        raise ValueError(f'run folder has an unexpected link for side {side}')
    if not (folder / image).is_file():
        raise ValueError(f'run prepare26.py again to stage {image} for side {side}')
    if image == BASE_IMAGES[1] or any(image == render_height_name(BASE_IMAGES[1], height) for height in RENDER_SIZES):
        for name in ('app0/FRONTEND/SERVERS.XML', 'app0/FRONTEND/servers_local.xml'):
            if not (folder / name).is_file():
                raise ValueError(f'run prepare26.py again to stage {name} for side {side}')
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


class BasicJobLimits(ctypes.Structure):
    _fields_ = [
        ('process_time', ctypes.c_longlong), ('job_time', ctypes.c_longlong), ('flags', win.DWORD),
        ('min_working_set', ctypes.c_size_t), ('max_working_set', ctypes.c_size_t),
        ('active_processes', win.DWORD), ('affinity', ctypes.c_size_t),
        ('priority_class', win.DWORD), ('scheduling_class', win.DWORD),
    ]


class ExtendedJobLimits(ctypes.Structure):
    _fields_ = [
        ('basic', BasicJobLimits), ('io_counters', ctypes.c_ulonglong * 6),
        ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
        ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t),
    ]


def bind_play_lifetime():
    """Join a job before starting children so Windows enrolls them at creation."""
    import _winapi

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateJobObjectW
    create.argtypes = (win.LPVOID, win.LPCWSTR)
    create.restype = win.HANDLE
    job = create(None, None)  # Unnamed and non-inheritable.
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = ExtendedJobLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configure = kernel.SetInformationJobObject
        configure.argtypes = (win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD)
        configure.restype = win.BOOL
        if not configure(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):  # JobObjectExtendedLimitInformation
            raise ctypes.WinError(ctypes.get_last_error())
        assign = kernel.AssignProcessToJobObject
        assign.argtypes = (win.HANDLE, win.HANDLE)
        assign.restype = win.BOOL
        if not assign(job, _winapi.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    except Exception:
        _winapi.CloseHandle(job)
        raise
    # Play itself is now in the job. Keep the sole handle open until process exit.
    # The guard's own stop-file handling still runs during normal cleanup.


@contextmanager
def process_handle(pid, access):
    import _winapi

    handle = _winapi.OpenProcess(access, False, pid)
    try:
        yield handle
    finally:
        _winapi.CloseHandle(handle)


def process_created(handle):
    query = ctypes.WinDLL('kernel32', use_last_error=True).GetProcessTimes
    query.argtypes = (win.HANDLE, *(ctypes.POINTER(win.FILETIME),) * 4)
    query.restype = win.BOOL
    times = [win.FILETIME() for _ in range(4)]
    if not query(handle, *(ctypes.byref(value) for value in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def utc_timestamp(value):
    return value.isoformat(timespec='microseconds').replace('+00:00', 'Z')


class TitleMenu:
    def __init__(self, local):
        self.local = local
        self.states = (b'0', b'62') if local else (b'0', b'60')
        self.state = None
        self.candidate_at = None
        self.before_online_announcements = False
        self.login_dialog = False
        self.message = False
        self.offset = 0
        self.partial = b''

    def ready(self, log):
        with log.open('rb') as stream:
            stream.seek(self.offset)
            chunk = stream.read(65536)
            self.offset = stream.tell()
        # Only interpret complete records. A runtime thread can prefix a UI
        # event with its own text or append a second event on the same line.
        lines, _, self.partial = (self.partial + chunk).rpartition(b'\n')
        self.partial = self.partial[-512:]
        now = time.monotonic()
        for event in MENU_EVENTS.finditer(lines):
            source, screen, state = event.groups()
            if (self.local and self.candidate_at is not None and self.state == self.states[-1]
                    and screen in (b'Selection Box 2', b'Dialog')):
                # The login is over and the menu is up. Closing this message
                # writes nothing, so waiting for the next event could take forever.
                self.message = True
                continue
            if source is None:
                if self.state is not None and (self.candidate_at is None or self.message):
                    self.login_dialog = self.message = False
                    self.candidate_at = now
            elif screen == b'TitleLoadingScreen':
                self.state = self.candidate_at = None
                self.before_online_announcements = self.login_dialog = self.message = False
            elif source == b'TitleLoadingScreen' and screen == b'GameModesMain':
                if state in self.states and state != self.state:
                    self.state = state
                    self.candidate_at = None if self.login_dialog else now
            elif (self.local and self.state is not None and (self.candidate_at is None or self.message)
                  and source == b'TitleLoadingScreen' and screen == b'dd_Home' and state == b'3'):
                # Entering DD from the menu proves input worked even when the
                # player went straight there without opening a menu movie.
                self.login_dialog = self.message = False
                self.candidate_at = now
            elif screen == b'ol_Announcements':
                self.before_online_announcements = False
            elif screen in (b'Selection Box 2', b'Dialog', b'BootFlowConfig',
                             b'ol_RewardPopup', b'ol_DailyLogin', b'ol_LoginMisc') or (
                                 screen == b'ol_OnlineEntry' and state == b'0'):
                if self.local and screen == b'ol_OnlineEntry':
                    self.before_online_announcements = True
                if self.before_online_announcements and screen in (b'Selection Box 2', b'Dialog'):
                    # Login can advance to state 62 under an open network dialog.
                    self.login_dialog = True
                self.candidate_at = None
                self.message = False
        settle = MENU_MESSAGE_SETTLE_SECONDS if self.message else MENU_SETTLE_SECONDS
        return (len(chunk) < 65536 and b'uiEngine:' not in self.partial and self.candidate_at is not None
                and now - self.candidate_at >= settle)


class ReadinessReceipt:
    def __init__(self, path, root, mode):
        manifest = (ROOT / 'show26-package.json').read_bytes()
        sums = (ROOT / 'SHA256SUMS.txt').read_bytes()
        descriptor = json.loads(manifest)
        version = descriptor.get('version') if isinstance(descriptor, dict) else None
        if not isinstance(version, str) or not version:
            raise ValueError('the Show 26 package descriptor needs a version for --ready-receipt')
        self.path = path
        self.fields = {
            'schema': 1, 'set_version': version,
            'package_fingerprint': hashlib.sha256(manifest + sums).hexdigest(),
            'run': str(root.resolve(strict=True)), 'mode': mode,
            'milestone': 'interactive-title-menu',
        }

    def publish(self, game_pid, game_handle, server, ready):
        if not ready():
            return False
        started = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(
            microseconds=process_created(game_handle) // 10)
        value = {
            **self.fields, 'started_at': utc_timestamp(started), 'ready_at': utc_timestamp(datetime.now(timezone.utc)),
            'game_pid': game_pid, 'server_pid': server.pid if server is not None else None,
        }
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', suffix='.tmp',
                                         prefix='.ready-', dir=self.path.parent, delete=False) as stream:
            draft = Path(stream.name)
            try:
                json.dump(value, stream, ensure_ascii=False)
                stream.write('\n')
                stream.close()
                if not ready():
                    return False
                # Path.rename on Windows publishes atomically and refuses an
                # existing destination, including one created since preflight.
                draft.rename(self.path)
            finally:
                draft.unlink(missing_ok=True)
        print(f'Trial ready receipt {self.path}', flush=True)
        return True


def conflicting_ports():
    conflicts = {}
    for port in (PORT, HTTPS_PORT):
        with socket.socket() as probe:
            try:
                probe.bind((BIND, port))
            except OSError as error:
                if not is_port_conflict(error):
                    raise
                try:
                    conflicts[port] = port_owners(port)
                except OSError:
                    conflicts[port] = set()
    return conflicts


def stop_leftover(root, pid, record, conflicts, *, import_cache=None, art_key=None):
    import _winapi

    if not isinstance(record, dict) or record.get('pid') != pid:
        return False
    access = SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
    try:
        # Keep this handle open from identity check through termination.
        with process_handle(pid, access) as handle:
            if record.get('created') != process_created(handle):
                return False
            args = process_arguments(pid)
            expected = server_command(root, import_cache=import_cache, art_key=art_key)
            if len(args) < len(expected):
                return False
            actual = tuple(Path(arg) if isinstance(wanted, Path) else arg
                           for arg, wanted in zip(args, expected))
            flags = args[len(expected):]
            if actual != tuple(expected) or flags not in ((), ('--unlock-all-cards',), ('--no-unlock-all-cards',)):
                return False
            if conflicting_ports() != conflicts:
                return False
            _winapi.TerminateProcess(handle, 1)
            return _winapi.WaitForSingleObject(handle, 5000) == _winapi.WAIT_OBJECT_0
    except OSError:
        return False


def clear_server_ports(root, *, import_cache=None, art_key=None):
    pid_file = root / SERVER_PID
    conflicts = conflicting_ports()
    if conflicts:
        pids = {pid for owners in conflicts.values() for pid in owners}
        # A missing or ambiguous owner must never result in a termination.
        if len(pids) == 1 and all(conflicts.values()):
            pid = next(iter(pids))
            record = None
            with suppress(OSError, ValueError):
                record = json.loads(pid_file.read_text(encoding='ascii'))
            if stop_leftover(root, pid, record, conflicts, import_cache=import_cache, art_key=art_key):
                print(f'Stopped leftover Show 26 local server (PID {pid}, {root}).', flush=True)
        remaining = conflicting_ports()
        if remaining:
            pid = min((pid for owners in remaining.values() for pid in owners), default=None)
            raise ValueError(conflict_message(pid, run_folder(process_arguments(pid)) if pid else None))
    pid_file.unlink(missing_ok=True)


def server_command(root, unlock_all_cards=None, *, import_cache=None, art_key=None):
    command = [Path(sys.executable), '-E', '-s', '-B', '-X', 'utf8', SERVER / 'olserver.py', '--run-dir', root]
    if import_cache is not None:
        command.extend(('--import-cache', import_cache))
        if art_key is not None:
            command.extend(('--art-key', art_key))
    if unlock_all_cards is not None:
        command.append('--unlock-all-cards' if unlock_all_cards else '--no-unlock-all-cards')
    return command


SERVER_QUIET = 90
SERVER_CACHE_QUIET = 120
SERVER_START_LIMIT = 600


def start_server(root, env, log, unlock_all_cards=None, *, import_cache=None, art_key=None):
    clear_server_ports(root, import_cache=import_cache, art_key=art_key)
    pid_file = root / SERVER_PID
    server = spawn(server_command(root, unlock_all_cards, import_cache=import_cache, art_key=art_key), root, env, log)
    try:
        with process_handle(server.pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
            pid_file.write_text(json.dumps({'pid': server.pid, 'created': process_created(handle)}), encoding='ascii')
        # A large card catalogue can take well over 30 s to load on a cold disk. Keep waiting while the
        # server log grows (up to SERVER_START_LIMIT), and give up after SERVER_QUIET seconds without output.
        started = time.monotonic()
        deadline = started + SERVER_QUIET
        preparing_cache = False
        seen = 0
        while server.poll() is None and time.monotonic() < deadline:
            output = log.read_bytes()
            if b'listening on' in output:
                print(f'Local server PID {server.pid}', flush=True)
                return server
            if not preparing_cache and b'preparing local texture cache' in output:
                print('Preparing local card art cache...', flush=True)
                preparing_cache = True
            if len(output) > seen:
                seen = len(output)
                quiet = SERVER_CACHE_QUIET if preparing_cache else SERVER_QUIET
                deadline = min(time.monotonic() + quiet, started + SERVER_START_LIMIT)
            time.sleep(0.2)
        for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.startswith(CONFLICT_PREFIX):
                raise ValueError(line)
        raise ValueError(f'local server did not start. See {log}')
    except BaseException:
        stop_process(server)
        pid_file.unlink(missing_ok=True)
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
    if readback_requested():
        game_env[SHADER_SELECTION] = ','.join(COMPRESSOR_HASHES)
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


def dry_run(root, sides, mode, image, local, guarded, seconds, address, setup, unlock_all_cards=None, *,
            import_cache=None, art_key=None):
    check_existing(root, setup)
    stamp = json.loads((root / STAMP).read_bytes())
    dump = Path(setup['dump'])
    if any(not Path(target).is_relative_to(dump) for target in stamp['junctions'].values()):
        raise ValueError('an asset junction points outside the original dump')
    paths = [root]
    commands = []
    if local:
        commands.append(server_command(root, unlock_all_cards, import_cache=import_cache, art_key=art_key))
        paths.extend((SERVER / 'olserver.py', SERVER / 'ol-messages.csv', root / 'certs'))
    if guarded:
        paths.extend((PAD, LAUNCHER))
    for side in sides:
        folder = lane(root, side)
        paths.extend((folder / image, folder / 'libs'))
        commands.append(game_command(folder, mode, image, root / 'logs' / f'{side}-game.log',
                                     seconds, guarded, address))
    for path in paths:
        local_paths = (ROOT,) if import_cache is None else (ROOT, root)
        if not path.exists() or (PACKAGED and not any(path.resolve().is_relative_to(p) for p in local_paths)):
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
         unlock_all_cards=None, box_score_names=None, import_cache=None, ready_receipt=None,
         allow_test_ready_receipt=False, render_height=0, prewarm=False):
    if render_height not in (0, 720, 900) or (render_1080p and render_height):
        raise ValueError('choose one supported render height')
    if prewarm and mode not in ('offline', 'online'):
        raise ValueError('shader prewarm is available for offline and online Play')
    if mode == 'prewarm' and not guarded:
        raise ValueError('prewarm-only Play requires the input guard')
    if ready_receipt is not None:
        ready_receipt = ready_receipt.absolute()
        try:
            ready_receipt.lstat()
        except FileNotFoundError:
            if not ready_receipt.parent.is_dir():
                raise ValueError(f'trial ready receipt directory does not exist: {ready_receipt.parent}') from None
        else:
            raise ValueError(f'trial ready receipt path already exists: {ready_receipt}')
        if guarded and not allow_test_ready_receipt:
            raise ValueError('guarded Play needs --allow-test-ready-receipt to publish a receipt')
    if import_cache is None:
        lock = nullcontext(None)
    else:
        lock = selected_install(root, import_cache, dry)
    with lock as art_key:
        receipt = ReadinessReceipt(ready_receipt, root, mode) if ready_receipt is not None and not dry else None
        play_selected(root, mode, guarded, seconds, address, dry, 1080 if render_1080p else render_height, unlock_all_cards,
                      box_score_names, import_cache, art_key, receipt=receipt, prewarm=prewarm)


@contextmanager
def selected_install(root, cache, dry):
    from carry26 import read_record
    from install26 import Install, exists, file_matches, package_identity, package_matches

    install = Install(root, cache)
    with install.locked():
        if dry and exists(install.pending):
            raise ValueError('an interrupted switch needs recovery by Prepare or Play')
        if not dry:
            install.recover()
        selection = install.selection()
        version = (read_record(ROOT / 'show26-package.json')['version'] if PACKAGED
                   else selection['package'].get('version'))
        if not package_matches(selection['package'], package_identity(version)):
            raise ValueError('the supplied package is not the selected persistent runtime')
        if not file_matches(root / STAMP, selection['inventory_sha256']):
            raise ValueError('the persistent run needs verification or repair by Prepare')
        art_key = selection['art_key']
        if art_key is not None:
            textures = install.cache / 'textures' / art_key
            if not textures.is_dir() or textures.resolve() != textures:
                raise ValueError('the selected card textures are missing or linked')
        yield art_key


def play_selected(root, mode, guarded, seconds, address, dry, render_height, unlock_all_cards, box_score_names,
                  import_cache, art_key, *, receipt=None, prewarm=False):
    if PACKAGED and import_cache is None and not root.is_relative_to(ROOT):
        raise ValueError('choose a run directory inside the extracted package folder')
    setup = read_setup(root)
    local = mode in ('online', 'h2h')
    sides = ('a', 'b') if mode == 'h2h' else ('b',) if mode == 'h2h-join' else ('a',)
    image = {
        'offline': BASE_IMAGES[0], 'online': BASE_IMAGES[1], 'prewarm': BASE_IMAGES[0],
        'h2h-host': H2H_IMAGES[0], 'h2h-join': H2H_IMAGES[0], 'h2h': H2H_IMAGES[1],
    }[mode]
    if mode.startswith('h2h') and not setup.get('h2h'):
        raise ValueError('prepare a new run with prepare26.py --h2h first')
    if render_height:
        if prepared_render_height(setup) != render_height:
            flag = '--render-1080p' if render_height == 1080 else f'--render-height {render_height}'
            raise ValueError(f'run prepare26.py with {flag} first')
        image = render_height_name(image, render_height)
    for side in sides:
        check_lane(root, side, image, guarded)
        if 'pipeline_sha256' in setup:
            from install26 import entry, file_matches

            if (setup['pipeline_sha256'] != PIPELINE_SHA256
                    or not file_matches(entry(lane(root, side), PIPELINE_ASSET), PIPELINE_SHA256)):
                raise ValueError('run Prepare again to repair the packaged pipeline manifest')
    check_game_start(root, sides[0], setup)
    show_box_names = mode == 'online' and online_box_score_names(root, setup, box_score_names)
    if dry:
        dry_run(root, sides, 'offline' if mode == 'prewarm' else mode, image, local, guarded, seconds, address,
                setup, unlock_all_cards, import_cache=import_cache, art_key=art_key)
        return
    with ExitStack() as locks:
        for side in sides:
            locks.enter_context(lock_lane(lane(root, side)))
        bind_play_lifetime()
        warn_about_game_files(root, sides[0], setup)
        if readback_requested():
            folders = [lane(root, side) for side in sides]
            if all(readback_supported(folder) for folder in folders):
                for folder in folders:
                    repair_blank_uniforms(folder)
            elif readback_forced():
                raise ValueError(f'{READBACK_SWITCH} needs a runtime with storage-image read-back support')
            else:
                # An older prepared runtime: leave its caches alone and skip the switch.
                print('Custom uniform read-back is not in this runtime; prepare again to get it.', flush=True)
                os.environ[READBACK_SWITCH] = '0'
        playgo = setup.get('dump_metadata', {}).get(PLAYGO, {})
        if (prewarm or mode == 'prewarm') and 'pipeline_sha256' in setup:
            print('Shader prewarm skipped because the packaged pipeline manifest is staged.', flush=True)
            if mode == 'prewarm':
                return
        elif prewarm or mode == 'prewarm':
            offline = render_height_name(BASE_IMAGES[0], render_height) if render_height else BASE_IMAGES[0]
            try:
                prewarm_shaders(root, offline, Path(setup['dump']), playgo.get('min_package_chunks'), render_height)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if mode == 'prewarm':
                    raise
                print(f'Shader prewarm skipped: {error}', file=sys.stderr, flush=True)
            if mode == 'prewarm':
                return
        try:
            launch_session(root, sides, mode, image, local, guarded, seconds, address,
                           unlock_all_cards=unlock_all_cards, show_box_names=show_box_names,
                           import_cache=import_cache, art_key=art_key, receipt=receipt,
                           playgo_min_package_chunks=playgo.get('min_package_chunks'), render_height=render_height)
        except GameExited as error:
            raise explain_game_exit(root, sides[0], setup, error) from None


def require_free_test_port():
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((BIND, PORT))
        except OSError:
            raise ValueError(f'{BIND}:{PORT} is busy') from None


def prewarm_shaders(root, image, dump, min_chunks, render_height=0):
    from prewarm26 import CACHE, RECIPE_LIMIT, field_route, promote_cache, stage_offline_run

    if os.path.lexists(root / CACHE):
        print('Shader prewarm skipped because this install already has a cache directory.', flush=True)
        return

    def progress(message):
        print(f'Shader prewarm: {message}', flush=True)

    begin = time.monotonic()
    progress('Preparing an isolated offline session')
    (root / 'logs').mkdir(exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix='prewarm-', dir=root / 'logs'))
    print(f'Run logs {logs}', flush=True)
    with tempfile.TemporaryDirectory(prefix='.prewarm-', dir=root) as scratch:
        sandbox = Path(scratch)
        stage_offline_run(root, sandbox, image, dump)
        check_lane(sandbox, 'a', image, True)
        env = game_environment(sandbox, local=False, guarded=True, playgo_min_package_chunks=min_chunks,
                               render_height=render_height)
        env.update(LAUNCH_RAM_WATCHDOG='1', **{LOCAL_NAME_ENV: 'Player'})
        require_free_test_port()
        guard = start_game(sandbox, 'a', 'offline', image, env, logs, RECIPE_LIMIT, True, None)
        pid_printed = False

        def check():
            nonlocal pid_printed
            if guard.poll() is not None:
                raise ValueError(f'the prewarm guard exited early (code {guard.returncode}). See {logs}')
            if not pid_printed:
                with suppress(OSError, ValueError):
                    pid = int((sandbox / 'launch.pid').read_text(encoding='ascii'))
                    print(f'Side a game PID {pid}', flush=True)
                    pid_printed = True

        try:
            field_route(logs / 'a-game.log', check, lambda button, hold: pad(sandbox, button, hold), progress)
        finally:
            if guard.poll() is None:
                (sandbox / 'launch.stop').touch()
            guard.wait()
        guard_log = (logs / 'a-launcher.log').read_bytes()
        if guard.returncode != 0 or b'INPUT GUARD SELF-TEST PASS:' not in guard_log or b'FOREGROUND event:' in guard_log:
            raise ValueError(f'prewarm did not pass the input guard. See {logs}')
        promote_cache(sandbox, root)
    progress(f'Cache ready in {time.monotonic() - begin:.1f} s')


def readback_supported(folder):
    try:
        return SHADER_SELECTION.encode('ascii') in (folder / 'libs' / 'libSceAgcDriver.prx').read_bytes()
    except OSError:
        return False


def launch_session(root, sides, mode, image, local, guarded, seconds, address, *,
                   unlock_all_cards=None, show_box_names=False, import_cache=None, art_key=None, receipt=None,
                   playgo_min_package_chunks=None, render_height=0):
    env = game_environment(root, local=local, guarded=guarded, playgo_min_package_chunks=playgo_min_package_chunks,
                           render_height=render_height)
    if mode in ('online', 'offline'):
        chosen = os.environ.get('BB_USER_NAME', '').strip()
        env[LOCAL_NAME_ENV] = validated_player_name(chosen) or 'Player'
    if mode == 'online':
        env['APS5_SHOW26_POSTGAME_REWARDS'] = '1'
    if show_box_names:
        env['APS5_SHOW26_BOX_SCORE_NAMES'] = '1'
    log_root = root / 'logs'
    log_root.mkdir(exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix=datetime.now().strftime('%Y%m%d-%H%M%S-') + mode + '-', dir=log_root))
    print(f'Run logs {logs}', flush=True)
    server = None
    active = []
    marker = root / TEST_ACTIVE
    receipt_handles = ExitStack()
    try:
        if local:
            server = start_server(root, env, logs / 'server.log', unlock_all_cards,
                                  import_cache=import_cache, art_key=art_key)
        for side in sides:
            started = start_game(root, side, mode, image, env, logs, seconds, guarded, address)
            active.append((side, started))
        receipt_side = sides[0]
        pids = {}
        if guarded:
            deadline = time.monotonic() + 25
            while len(pids) < len(sides):
                for side in sides:
                    if side not in pids:
                        with suppress(FileNotFoundError, ValueError):
                            pid = int((lane(root, side) / 'launch.pid').read_text(encoding='ascii'))
                            if pid > 0:
                                pids[side] = pid
                if len(pids) == len(sides):
                    break
                if any(process.poll() is not None for _, process in active) or time.monotonic() >= deadline:
                    raise ValueError(f'an input guard did not start. See {logs}')
                time.sleep(0.1)
            for side, pid in pids.items():
                print(f'Side {side} game PID {pid}', flush=True)
            marker.write_text(json.dumps(sides), encoding='utf-8')
        elif receipt is not None:
            pids = {side: process.pid for side, process in active}
        game_handles = {}
        game_log = logs / f'{receipt_side}-game.log'
        menu = TitleMenu(local) if receipt is not None else None
        if receipt is not None:
            try:
                for side, pid in pids.items():
                    game_handles[side] = receipt_handles.enter_context(process_handle(
                        pid, PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE))
            except OSError as error:
                print(f'Could not monitor trial ready receipt: {error}', file=sys.stderr, flush=True)
                receipt = None
                receipt_handles.close()

        def ready_to_publish():
            import _winapi

            if not menu.ready(game_log):
                return False
            if server is not None and (server.poll() is not None
                                       or not all(server.pid in port_owners(port) for port in (PORT, HTTPS_PORT))):
                return False
            if guarded and any((lane(root, side) / name).exists()
                               for side in sides for name in ('launch.stop', 'launch.capture')):
                return False
            return (all(process.poll() is None for _, process in active)
                    and all(_winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
                            for handle in game_handles.values())
                    and (server is None or server.poll() is None))

        while True:
            if server is not None and server.poll() is not None:
                raise ValueError(f'local server exited. See {logs / "server.log"}')
            for side, process in active:
                if process.poll() not in (None, 0):
                    raise GameExited(f'side {side} exited with code {process.returncode}. See {logs}')
            if all(process.poll() == 0 for _, process in active):
                return
            if receipt is not None:
                try:
                    if receipt.publish(pids[receipt_side], game_handles[receipt_side], server, ready_to_publish):
                        receipt = None
                        receipt_handles.close()
                except OSError as error:
                    print(f'Could not publish trial ready receipt: {error}', file=sys.stderr, flush=True)
                    receipt = None
                    receipt_handles.close()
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
            try:
                receipt_handles.close()
            finally:
                if server is not None:
                    stop_process(server)
                    (root / SERVER_PID).unlink(missing_ok=True)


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


# Read by launchers to decide which settings this package supports (play26.py --capabilities).
# Packages before 0.1.9 reject the option, so a launcher falls back to the package version.
CAPABILITIES = {
    'schema': 1, 'render_sizes': ['full', '1080p', '900p', '720p'], 'experimental_render_sizes': ['900p', '720p'],
    'shadow_scale': ['auto', 'on', 'off'], 'gpu_info': 1,
    'capabilities': ['mod-overlay-v1', 'card-checks-v1', 'switch-careers-v1', 'spread-lighting-v1',
                     'save-keeper-v1'],
}


def main():
    if sys.argv[1:] == ['--capabilities']:
        print(json.dumps(CAPABILITIES, sort_keys=True))
        return 0
    if sys.argv[1:] == ['--gpu-info']:
        print(gpu_info_json(), flush=True)
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=DEFAULT_RUN,
                        help=f'prepared directory (default {DEFAULT_RUN.relative_to(ROOT)})')
    parser.add_argument('--import-cache', type=Path, help='persistent Show 26 card import cache')
    parser.add_argument('--dry-run', action='store_true', help='verify paths without launching any processes')
    parser.add_argument('--ready-receipt', type=Path, help='publish trial readiness to this fresh path')
    parser.add_argument('--allow-test-ready-receipt', action='store_true',
                        help='allow --ready-receipt for a guarded test launch')
    parser.add_argument('--prewarm', action='store_true', help='warm a cold shader cache before opening Play')
    render = parser.add_mutually_exclusive_group()
    render.add_argument('--render-1080p', action='store_true', help='use the prepared 1080p render table')
    render.add_argument('--render-height', type=int, choices=(720, 900), default=0,
                        help='use the prepared lower render table')
    parser.add_argument('--unlock-all-cards', action=argparse.BooleanOptionalAction, default=None,
                        help='override the prepared run\'s unlock-all-cards.json for this Play')
    parser.add_argument('--box-score-names', action=argparse.BooleanOptionalAction, default=None,
                        help='override the prepared DD box-score and line-score setting for this session (on for new runs)')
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
    actions.add_parser('prewarm', help='run only the guarded offline shader warm-up')
    pad_cmd = actions.add_parser('pad')
    pad_cmd.add_argument('button')
    pad_cmd.add_argument('--side', choices=('a', 'b'), default='a')
    pad_cmd.add_argument('--hold-ms', type=int, default=300)
    actions.add_parser('stop')
    args = parser.parse_args()
    try:
        if sys.platform != 'win32':
            raise ValueError('this launcher requires Windows')
        root = args.run.absolute() if args.import_cache is not None else args.run.resolve()
        import_cache = args.import_cache.absolute() if args.import_cache is not None else None
        test_launch = args.mode == 'test' and args.action not in ('stop', 'pad')
        if args.allow_test_ready_receipt and (not test_launch or args.ready_receipt is None):
            raise ValueError('--allow-test-ready-receipt needs --ready-receipt and a guarded test launch')
        if args.mode != 'test':
            address = join_address(args.address) if args.mode == 'h2h-join' else None
            play(root, args.mode, address=address, dry=args.dry_run, render_1080p=args.render_1080p,
                 render_height=args.render_height,
                 unlock_all_cards=args.unlock_all_cards, box_score_names=args.box_score_names,
                 import_cache=import_cache, ready_receipt=args.ready_receipt, prewarm=args.prewarm)
        elif args.action in ('stop', 'pad'):
            if args.dry_run:
                raise ValueError('--dry-run needs a play mode')
            if args.ready_receipt is not None:
                raise ValueError('--ready-receipt needs a play mode')
            control(root, args.action, getattr(args, 'side', None), getattr(args, 'button', None),
                    getattr(args, 'hold_ms', 300))
        else:
            if args.action == 'prewarm':
                if args.ready_receipt is not None:
                    raise ValueError('a prewarm-only test does not publish a Play ready receipt')
                from prewarm26 import RECIPE_LIMIT

                args.seconds = RECIPE_LIMIT
            elif args.seconds < 65:
                raise ValueError('allow at least 65 seconds for the input guard check')
            play(root, args.action, guarded=True, seconds=args.seconds, dry=args.dry_run,
                 render_height=args.render_height,
                 render_1080p=args.render_1080p, unlock_all_cards=args.unlock_all_cards,
                 box_score_names=args.box_score_names, import_cache=import_cache, ready_receipt=args.ready_receipt,
                 allow_test_ready_receipt=args.allow_test_ready_receipt, prewarm=args.prewarm)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Play failed: {error}\n')
    except KeyboardInterrupt:
        parser.exit(130)


if __name__ == '__main__':
    main()
