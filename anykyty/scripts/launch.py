"""Launch the relinked app.exe without taking focus, watch it, and kill it by PID.

usage: python launch.py <run_dir> <log_path> <max_seconds> [KEY=VALUE ...]

- Starts <run_dir>\\app.exe with cwd <run_dir>, SW_SHOWNOACTIVATE, no console window,
  stdout+stderr to <log_path>.
- Every game window that appears is pushed to the bottom of the z-order without activation.
- Logs a FOCUS line if the game window ever becomes the foreground window.
- Writes <run_dir>\\launch.pid. Kills only that PID (TerminateProcess) at max_seconds
  or when <run_dir>\\launch.stop appears.
"""
import ctypes
import ctypes.wintypes as wt
import os
from pathlib import Path
import subprocess
import sys
import time

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
SW_SHOWNOACTIVATE = 4
SW_MINIMIZE = 6
SW_SHOWMINNOACTIVE = 7
STARTF_USESHOWWINDOW = 0x1
CREATE_NO_WINDOW = 0x08000000
HWND_BOTTOM = 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10

EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def windows_of(pid):
    found = []

    def cb(hwnd, _):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and u32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    u32.EnumWindows(EnumProc(cb), 0)
    return found


SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW",
                 "XamlExplorerHostIslandWindow", "Windows.UI.Core.CoreWindow"}


def wclass(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def normal_window(hwnd, ours):
    if not hwnd or hwnd in ours or not u32.IsWindow(hwnd) or not u32.IsWindowVisible(hwnd):
        return False
    if not u32.IsWindowEnabled(hwnd) or u32.IsIconic(hwnd) or wclass(hwnd) in SHELL_CLASSES or not title(hwnd):
        return False
    ex = u32.GetWindowLongW(hwnd, -20)
    return not (ex & (0x08000000 | 0x80))


def topmost_normal(ours):
    found = []

    def cb(hwnd, _):
        if not found and normal_window(hwnd, ours):
            found.append(hwnd)
        return True

    u32.EnumWindows(EnumProc(cb), 0)
    return found[0] if found else 0


WinEventProc = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW = 0x0003, 0x8000, 0x8002
u32.SetWinEventHook.restype = wt.HANDLE
u32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, WinEventProc, wt.DWORD, wt.DWORD, wt.DWORD]


SWP_ASYNCWINDOWPOS = 0x4000
INPUT_GUARD_READY = b"[input-guard] native pad-file-only ready:"
INPUT_GUARD_FAILURE = b"INPUT CAPTURE:"


class CursorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD),
                ("cursor", wt.HANDLE), ("point", wt.POINT)]


class ThreadInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND),
                ("focus", wt.HWND), ("capture", wt.HWND), ("menu", wt.HWND),
                ("move_size", wt.HWND), ("caret", wt.HWND), ("caret_rect", wt.RECT)]


u32.WindowFromPoint.argtypes = [wt.POINT]
u32.WindowFromPoint.restype = wt.HWND
u32.GetForegroundWindow.restype = wt.HWND
u32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
u32.GetAncestor.restype = wt.HWND
u32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
u32.GetWindowThreadProcessId.restype = wt.DWORD
u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p


def use_physical_screen_coordinates():
    if not u32.SetThreadDpiAwarenessContext(-4):  # PER_MONITOR_AWARE_V2
        raise ctypes.WinError(ctypes.get_last_error())


def window_owner(hwnd):
    pid = wt.DWORD()
    thread = u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) if hwnd else 0
    return pid.value, thread


def rect_bounds(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def cursor_state():
    clip = wt.RECT()
    info = CursorInfo(size=ctypes.sizeof(CursorInfo))
    if not u32.GetClipCursor(ctypes.byref(clip)) or not u32.GetCursorInfo(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    left, top, width, height = (u32.GetSystemMetrics(metric) for metric in (76, 77, 78, 79))
    return rect_bounds(clip), (left, top, left + width, top + height), info


def capture_reason(pid, windows, cursor):
    clip, desktop, info = cursor
    if clip != desktop:
        for hwnd in windows:
            bounds = wt.RECT()
            if u32.GetWindowRect(hwnd, ctypes.byref(bounds)) and contains(rect_bounds(bounds), clip):
                return f"cursor confined to game window 0x{hwnd:x}: {clip}"
        return f"cursor confinement appeared during run: clip={clip}, desktop={desktop}"
    threads = {window_owner(hwnd)[1] for hwnd in windows}
    for thread in threads - {0}:
        state = ThreadInfo(size=ctypes.sizeof(ThreadInfo))
        if u32.GetGUIThreadInfo(thread, ctypes.byref(state)) and window_owner(state.capture)[0] == pid:
            return f"game owns Win32 mouse capture on 0x{state.capture:x}"
    # Windows also reports touch/pen suppression in the cursor flags.
    if not info.flags & 3:
        if pid in (window_owner(u32.GetForegroundWindow())[0], window_owner(u32.WindowFromPoint(info.point))[0]):
            return "cursor hidden at a game-owned window"
    return None


def move_guarded_window(hwnd):
    u32.EnableWindow(hwnd, False)
    hide_away(hwnd, tool_window=True)


class MemoryStatus(ctypes.Structure):
    _fields_ = [('length', wt.DWORD), ('load', wt.DWORD), ('total_phys', ctypes.c_uint64),
                ('avail_phys', ctypes.c_uint64), ('total_page', ctypes.c_uint64), ('avail_page', ctypes.c_uint64),
                ('total_virtual', ctypes.c_uint64), ('avail_virtual', ctypes.c_uint64),
                ('avail_extended', ctypes.c_uint64)]


query_memory = k32.GlobalMemoryStatusEx
query_memory.argtypes = (ctypes.POINTER(MemoryStatus),)
query_memory.restype = wt.BOOL


def available_ram():
    status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    if not query_memory(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    return status.avail_phys


def monitor_input_run(proc, run_dir, log_path, started, max_s, minimized, self_test, ram_watchdog):
    events = []

    def on_event(hook, event, hwnd, id_object, id_child, thread, ms):
        if id_object == 0 and hwnd and u32.GetAncestor(hwnd, 2) == hwnd and window_owner(hwnd)[0] == proc.pid:
            events.append((event, hwnd, time.monotonic() - started))

    callback = WinEventProc(on_event)
    hooks = [u32.SetWinEventHook(first, last, None, callback, proc.pid, 0, 0) for first, last in (
        (EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW), (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND))]
    ready_at = None
    seen = set()
    samples = 0
    passed = False
    observed = b""
    last_title = 0.0
    try:
        if not all(hooks):
            raise RuntimeError("could not install both guarded-window hooks")
        (run_dir / "launch.pid").write_text(str(proc.pid))
        print(f"started pid={proc.pid} with input capture guard", flush=True)
        with open(log_path, "rb") as guest_log:
            while True:
                elapsed = time.monotonic() - started
                chunk = guest_log.read()
                observed = observed[-256:] + chunk
                if INPUT_GUARD_FAILURE in observed:
                    raise RuntimeError("native input monitor reported capture, see game log")
                if ready_at is None and INPUT_GUARD_READY in observed:
                    ready_at = time.monotonic()
                    print("[input-guard] native pad-file-only attested", flush=True)
                observed = observed[-256:]
                if ram_watchdog and available_ram() < 3 * (1 << 30):
                    raise RuntimeError('RAM watchdog: less than 3 GiB available')
                if proc.poll() is not None:
                    raise RuntimeError(f"owned game exited with code {proc.returncode} at {elapsed:.2f}s")
                if ready_at is None and elapsed > 20:
                    raise RuntimeError("native pad-file-only mode did not attest")
                windows = windows_of(proc.pid)
                reason = capture_reason(proc.pid, windows, cursor_state())
                if reason:
                    raise RuntimeError(reason)
                samples += 1
                for hwnd in windows:
                    # The game can reset its extended style (dropping WS_EX_NOACTIVATE) while the window stays
                    # disabled; then Windows may activate it when the user's foreground window closes. Re-apply.
                    restyle = hwnd in seen and not u32.GetWindowLongW(hwnd, -20) & 0x08000000
                    if hwnd not in seen or u32.IsWindowEnabled(hwnd) or restyle:
                        move_guarded_window(hwnd)
                        if restyle:
                            print(f"window 0x{hwnd:x}: no-activate style re-applied", flush=True)
                    if hwnd not in seen:
                        seen.add(hwnd)
                        if minimized:
                            u32.ShowWindowAsync(hwnd, SW_SHOWMINNOACTIVE)
                        print(f"window 0x{hwnd:x}: disabled={not u32.IsWindowEnabled(hwnd)}", flush=True)
                for event, hwnd, timestamp in events:
                    if not u32.IsWindow(hwnd):
                        continue
                    if event == EVENT_SYSTEM_FOREGROUND:
                        print(f"FOREGROUND event: owned window 0x{hwnd:x} at {timestamp:.2f}s", flush=True)
                events.clear()
                if self_test and not passed and ready_at and time.monotonic() - ready_at >= 60:
                    passed = True
                    print(f"INPUT GUARD SELF-TEST PASS: 60 s after native attestation, {samples} cursor samples", flush=True)
                if windows and elapsed - last_title >= 5:
                    last_title = elapsed
                    print(f"title {elapsed:.0f}s {title(windows[0])}", flush=True)
                if elapsed >= max_s or (run_dir / "launch.stop").exists():
                    print(f"stopping owned pid={proc.pid} at {elapsed:.2f}s", flush=True)
                    if self_test and not passed:
                        raise RuntimeError("60-second input guard self-test did not finish")
                    return 0
                pump(0.05)
    except (OSError, RuntimeError) as exc:
        if proc.poll() is None:
            proc.kill()
        print(f"INPUT GUARD ABORT: owned pid={proc.pid}: {exc}", flush=True)
        (run_dir / "launch.capture").write_text(str(exc))
        return 2
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(30)
        for hook in hooks:
            if hook:
                u32.UnhookWinEvent(hook)


def hide_away(hwnd, style=True, tool_window=False):
    """Off-screen past the right edge of the virtual desktop, bottom of the z-order, never activated.
    Asynchronous: never waits for the game's thread (a window of a thread that does not pump would hang us)."""
    vx = u32.GetSystemMetrics(76) + u32.GetSystemMetrics(78) + 200
    u32.SetWindowPos(hwnd, HWND_BOTTOM, vx, 100, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS)
    if style:
        flags = 0x08000000 | (0x80 if tool_window else 0)
        u32.SetWindowLongW(hwnd, -20, u32.GetWindowLongW(hwnd, -20) | flags)


def pump(seconds):
    msg = wt.MSG()
    end = time.time() + seconds
    while True:
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        if time.time() >= end:
            return
        time.sleep(0.005)


def title(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    u32.InternalGetWindowText(hwnd, buf, 256)
    return buf.value


def main():
    run_dir, log_path, max_s = sys.argv[1], sys.argv[2], float(sys.argv[3])
    env = dict(os.environ)
    options = sys.argv[4:]
    guest_args = []
    if "--" in options:
        separator = options.index("--")
        options, guest_args = options[:separator], options[separator + 1:]
    for kv in options:
        k, v = kv.split("=", 1)
        env[k] = v
    strict_focus = env.get("LAUNCH_STRICT_NO_FOCUS") == "1"
    input_guard = env.get("LAUNCH_INPUT_GUARD") == "1"
    ram_watchdog = input_guard and env.get('LAUNCH_RAM_WATCHDOG') == '1'
    minimized = env.get("LAUNCH_MINIMIZED") == "1"
    if strict_focus:
        env["SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN"] = "1"
    si = subprocess.STARTUPINFO()
    si.dwFlags |= STARTF_USESHOWWINDOW
    si.wShowWindow = SW_SHOWMINNOACTIVE if minimized else SW_SHOWNOACTIVATE
    if input_guard:
        if env.get("APS5_PAD_FILE_ONLY") != "1" or not env.get("APS5_PAD_INPUT_FILE"):
            raise RuntimeError("input guard requires native pad-file-only mode and a pad command file")
        use_physical_screen_coordinates()
        clip, desktop, _ = cursor_state()
        if clip != desktop:
            raise RuntimeError(f"cursor is already confined before launch: {clip}")
    stop_file = os.path.join(run_dir, "launch.stop")
    if os.path.exists(stop_file):
        os.remove(stop_file)
    log = open(log_path, "wb")
    t0 = time.time()
    started = time.monotonic()
    creation_flags = CREATE_NO_WINDOW
    if env.get("LAUNCH_LOW_PRIORITY") == "1":
        creation_flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
    command = [os.path.join(run_dir, env.get("LAUNCH_EXE", "app.exe")), *guest_args]
    try:
        if ram_watchdog and available_ram() < 16 * (1 << 30):
            raise RuntimeError('RAM watchdog: prelaunch requires at least 16 GiB available')
        proc = subprocess.Popen(command, cwd=run_dir, env=env,
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                startupinfo=si, creationflags=creation_flags)
    except BaseException:
        log.close()
        raise
    if input_guard:
        with log:
            return monitor_input_run(proc, Path(run_dir), log_path, started, max_s, minimized,
                                     env.get("LAUNCH_INPUT_SELF_TEST") == "1", ram_watchdog)
    early = []
    focus_abort = False

    def abort_for_focus(hwnd, source):
        nonlocal focus_abort
        if focus_abort:
            return
        focus_abort = True
        print(f"FOREGROUND event: aborting owned pid={proc.pid} hwnd=0x{hwnd:x} "
              f"at {time.time() - t0:.2f}s ({source}, class={wclass(hwnd)!r}, "
              f"enabled={bool(u32.IsWindowEnabled(hwnd))}, minimized={bool(u32.IsIconic(hwnd))}, "
              f"exstyle=0x{u32.GetWindowLongW(hwnd, -20):08x})", flush=True)
        with open(os.path.join(run_dir, "launch.focus"), "w") as marker:
            marker.write(str(proc.pid))
        try:
            proc.kill()
        except ProcessLookupError:
            pass

    def on_event(hook, event, hwnd, id_object, id_child, thread, ms):
        if id_object != 0 or not hwnd or u32.GetAncestor(hwnd, 2) != hwnd:
            return
        if event in (EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW):
            if (strict_focus or not minimized) and wclass(hwnd) == "SDL_app":
                hide_away(hwnd, style=strict_focus, tool_window=strict_focus)
                early.append((event, hwnd, time.time() - t0))
        elif event == EVENT_SYSTEM_FOREGROUND:
            owner = wt.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == proc.pid:
                if strict_focus:
                    abort_for_focus(hwnd, "hook")
                else:
                    early.append((event, hwnd, time.time() - t0))

    on_event_cb = WinEventProc(on_event)
    window_event_start = EVENT_OBJECT_CREATE if strict_focus else EVENT_OBJECT_SHOW
    hooks = [u32.SetWinEventHook(window_event_start, EVENT_OBJECT_SHOW, None, on_event_cb, proc.pid, 0, 0),
             u32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, on_event_cb, proc.pid, 0, 0)]
    if strict_focus and not all(hooks):
        proc.kill()
        proc.wait(float(env.get("LAUNCH_STOP_GRACE", "30")))
        raise RuntimeError("could not install both no-focus window hooks")
    with open(os.path.join(run_dir, "launch.pid"), "w") as f:
        f.write(str(proc.pid))
    print(f"started pid={proc.pid}", flush=True)
    seen = set()
    grabs = []
    prev_fg = u32.GetForegroundWindow()
    last_title = 0.0
    while True:
        rc = proc.poll()
        el = time.time() - t0
        if rc is not None:
            print(f"exited rc={rc} (0x{rc & 0xffffffff:08x}) after {el:.1f}s", flush=True)
            break
        for h in windows_of(proc.pid):
            if h not in seen:
                seen.add(h)
                if strict_focus or not minimized:
                    hide_away(h, tool_window=strict_focus)
                if not minimized or strict_focus:
                    if wclass(h) == "SDL_app":
                        # A disabled window cannot be activated; input comes from the pad file.
                        u32.EnableWindow(h, False)
                        print(f"window 0x{h:x} disabled: {not u32.IsWindowEnabled(h)}", flush=True)
                if minimized:
                    u32.ShowWindowAsync(h, SW_SHOWMINNOACTIVE)
                placement = "minimized without activation" if minimized else "sent off-screen, bottom"
                print(f"window hwnd=0x{h:x} title={title(h)!r} at {el:.1f}s ({placement})", flush=True)
        fg = u32.GetForegroundWindow()
        if strict_focus and fg:
            owner = wt.DWORD()
            u32.GetWindowThreadProcessId(fg, ctypes.byref(owner))
            if owner.value == proc.pid:
                abort_for_focus(fg, "poll")
        if focus_abort:
            proc.wait(float(env.get("LAUNCH_STOP_GRACE", "30")))
            print(f"killed rc={proc.returncode} after foreground event", flush=True)
            break
        if fg and fg not in seen and normal_window(fg, seen):
            prev_fg = fg
        elif fg in seen:
            grabs.append(el)
            recent = [g for g in grabs if el - g < 60]
            handed = False
            if not normal_window(prev_fg, seen):
                prev_fg = topmost_normal(seen)  # the owner's top window, so the game is not left in front
            if prev_fg and len(recent) <= 6 and u32.IsWindow(prev_fg):
                # Give focus back to the owner's previous window without minimizing the game.
                cur = k32.GetCurrentThreadId()
                tgt = u32.GetWindowThreadProcessId(fg, None)
                u32.AttachThreadInput(cur, tgt, True)
                u32.SetForegroundWindow(prev_fg)
                u32.AttachThreadInput(cur, tgt, False)
                u32.SetWindowPos(fg, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
                pump(0.2)
                handed = u32.GetForegroundWindow() == prev_fg
            print(f"FOCUS: game window became foreground at {el:.1f}s; handed back to 0x{prev_fg or 0:x}: {handed} (grabs in last 60s: {len(recent)})", flush=True)
            if not handed:
                pump(0.5)
        if seen and el - last_title >= 5:
            last_title = el
            print(f"title {el:.0f}s {title(next(iter(seen)))}", flush=True)
        if el > max_s or os.path.exists(stop_file):
            print(f"stopping pid={proc.pid} at {el:.1f}s", flush=True)
            proc.kill()  # TerminateProcess on this PID only
            proc.wait(float(env.get("LAUNCH_STOP_GRACE", "30")))
            print(f"killed rc={proc.returncode}", flush=True)
            break
        while early:
            ev, hw, at = early.pop(0)
            if ev == EVENT_SYSTEM_FOREGROUND:
                p = wt.DWORD(); u32.GetWindowThreadProcessId(hw, ctypes.byref(p))
                if p.value == proc.pid:
                    print(f"FOREGROUND event: our window 0x{hw:x} at {at:.2f}s", flush=True)
            else:
                print(f"window event 0x{ev:x} hwnd=0x{hw:x} at {at:.2f}s: moved off-screen", flush=True)
        pump(0.25)
    for h in hooks:
        u32.UnhookWinEvent(h)
    log.close()


if __name__ == "__main__":
    sys.exit(main())
