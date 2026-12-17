"""Fill a cold shader cache by playing an isolated local Exhibition."""

from pathlib import Path
import re
import shutil
import time

from carry26 import read_record
from install26 import entry, file_matches, is_reparse, junction, junction_matches
from prepare26 import STAMP, TITLE, VERSION

CACHE = '_PipelineCache'
RECIPE_LIMIT = 720
FIELD_SECONDS = 120
SCREEN_EVENT = re.compile(rb'uiEngine: Entering screen: \[[^\]\r\n]*?->([^\]\r\n]+?) \((\d+)\)\]')


def stage_offline_run(run, sandbox, image, dump):
    stamp = read_record(run / STAMP)
    if image not in stamp['files']:
        raise ValueError('Prepare must record the offline executable before prewarm')
    for name, digest in stamp['files'].items():
        if name != image and not name.startswith(('app0/', 'libs/')):
            continue
        source = entry(run, name)
        if not file_matches(source, digest):
            raise ValueError(f'Prepare must verify or repair {name} before prewarm')
        target = entry(sandbox, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for name, recorded in stamp['junctions'].items():
        if not name.startswith('app0/'):
            continue
        asset = entry(dump, name.removeprefix('app0/'))
        if asset != Path(recorded) or not junction_matches(entry(run, name), asset):
            raise ValueError(f'Prepare must verify the asset junction {name} before prewarm')
        target = entry(sandbox, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        junction(asset, target)
    for name in ('app0/FRONTEND', 'app0/sce_module'):
        entry(sandbox, name).mkdir(parents=True, exist_ok=True)


def promote_cache(sandbox, run):
    cache = sandbox / CACHE
    expected = {f'{TITLE}.bin', f'{TITLE}.shaders', f'{TITLE}_{VERSION}.kpm', f'{TITLE}_{VERSION}.code'}
    allowed = expected | {f'{TITLE}_{VERSION}.use'}
    if not cache.is_dir() or is_reparse(cache):
        raise ValueError('the game produced no prewarm cache')
    paths = list(cache.iterdir())
    names = {path.name for path in paths}
    if (not expected <= names <= allowed
            or any(is_reparse(path) or not path.is_file() or not path.stat().st_size for path in paths)):
        raise ValueError('the game produced an incomplete prewarm cache')
    # Windows rename refuses an existing destination, preserving any cache made concurrently.
    cache.rename(run / CACHE)


class ScreenLog:
    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.events = []

    def poll(self, screen, state=None):
        return self.take((screen, state)) is not None

    def take(self, *choices):
        try:
            with self.path.open('rb') as file:
                file.seek(self.offset)
                # Limit each poll even when Vulkan diagnostics are enabled.
                data = file.read(1 << 20)
        except FileNotFoundError:
            return None
        lines, newline, _ = data.rpartition(b'\n')
        if newline:
            self.offset += len(lines) + 1
            for found, current_state in SCREEN_EVENT.findall(lines):
                if found == b'OnRamp_Panels' or (found, current_state) == (b'StadiumSelect', b'11'):
                    raise ValueError('prewarm entered the Options Explorer tutorial '
                                     f'({found.decode()} state {current_state.decode()})')
                self.events.append((found, current_state))
            self.events = self.events[-256:]
        for index, (found, current_state) in enumerate(self.events):
            if (found, None) in choices or (found, current_state) in choices:
                del self.events[:index + 1]
                return found, current_state
        return None


def field_route(game_log, check, press, progress):
    screens = ScreenLog(game_log)

    def wait_for(screen, timeout, state=None, *, also=(), advance=0):
        deadline = time.monotonic() + timeout
        next_press = time.monotonic() + advance
        while time.monotonic() < deadline:
            check()
            if event := screens.take((screen, state), *also):
                return event
            if advance and time.monotonic() >= next_press:
                press('cross', 600)
                next_press = time.monotonic() + advance
            time.sleep(.2)
        raise ValueError(f'prewarm timed out waiting for {screen.decode("ascii")}')

    def wait(seconds, *, pitch=False):
        deadline = time.monotonic() + seconds
        next_press = time.monotonic() + 2
        while time.monotonic() < deadline:
            check()
            if pitch and time.monotonic() >= next_press:
                press('cross', 550)
                next_press = time.monotonic() + 2.5
            time.sleep(.2)

    progress('Opening Exhibition Classic')
    wait_for(b'TitleLoadingScreen', 240, advance=5)
    setup = (b'BootFlowConfig', b'1')
    # State 4 is Options Explorer underneath the offline network error.
    # Dismissing the overlay need not re-enter the screen as state 8.
    network = (b'BootFlowConfig', b'4')
    explorer = (b'BootFlowConfig', b'8')
    dialog = (b'Selection Box 2', b'0')
    main = (b'GameModesMain', None)
    menus = (main, explorer)
    first = wait_for(b'ol_OnlineEntry', 110, b'0', also=(setup, network, *menus), advance=7)

    def dismiss_dialog(*interrupts):
        wait(3)
        event = screens.take(dialog, *interrupts)
        if event != dialog:
            return event
        if interrupts and (menu := screens.take(*interrupts)):
            return menu
        press('cross', 350)
        wait(4)
        if interrupts:
            return screens.take(*interrupts)

    if first == setup:
        wait(2)
        press('cross', 180)
        wait(3)
        for _ in range(5):
            press('down', 180)
            wait(1)
        press('cross', 180)
        first = wait_for(b'ol_OnlineEntry', 90, b'0', also=(network, *menus))
    menu = first
    if menu[0] == b'ol_OnlineEntry':
        menu = wait_for(b'GameModesMain', 90, also=(explorer, network))
    if menu == network:
        menu = wait_for(dialog[0], 90, dialog[1], also=menus)
        if menu == dialog:
            wait(3)
            menu = screens.take(*menus)
            if menu is None:
                press('cross', 350)
                wait(4)
                # No re-entry means the same Explorer screen is still open.
                # Never dismiss the state 4 overlay twice.
                menu = screens.take(*menus)
    if menu == explorer:
        menu = dismiss_dialog(main)
    if menu is None:
        press('down', 180)
        wait(1)
        menu = screens.take(main)
        if menu is None:
            press('cross', 180)
    # A transitional menu (e.g. 59) stops setup input before it is navigable.
    if menu is None or menu[1] not in (b'0', b'60'):
        wait_for(b'GameModesMain', 45, b'0', also=((b'GameModesMain', b'60'),))
    dismiss_dialog()
    for _ in range(2):
        press('down', 180)
        wait(2)
    press('cross', 450)
    wait_for(b'TeamSelect', 45)
    wait(4)
    press('cross', 350)
    wait_for(b'StadiumSelect', 45, advance=4)
    wait(5)
    press('r1', 180)
    wait(2)
    press('cross', 350)
    wait(5)
    press('left', 180)
    wait(.6)
    for _ in range(4):
        press('down', 180)
        wait(.6)
    press('right', 180)
    wait(2)
    progress('Loading the lineups and field')
    press('cross', 350)
    confirm = ((b'SelectStarter', None), (b'PreGameLineup', None))
    panel = wait_for(b'StartingLineup', 140, also=confirm)
    for index, (screen, _) in enumerate(confirm):
        if panel[0] == screen:
            wait(3)
            press('cross', 350)
            panel = wait_for(b'StartingLineup', 140, also=confirm[index + 1:])
    wait_for(b'PresSkip', 110)
    wait_for(b'Scorebar', 140, advance=5)
    progress('Compiling field shaders through the first two minutes')
    wait(FIELD_SECONDS, pitch=True)
