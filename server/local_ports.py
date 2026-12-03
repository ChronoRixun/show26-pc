"""Loopback port ownership and shared Show 26 bind diagnostics."""

import ctypes
from ctypes import wintypes as win
import errno
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

BIND = '127.0.0.1'
PORT = 10026
HTTPS_PORT = 10443
CONFLICT_PREFIX = 'Another Show 26 local server is already running'


class Tcp4Row(ctypes.Structure):
    _fields_ = [
        ('state', win.DWORD), ('local_address', ctypes.c_ubyte * 4), ('local_port', win.DWORD),
        ('remote_address', ctypes.c_ubyte * 4), ('remote_port', win.DWORD), ('pid', win.DWORD),
    ]


class Tcp6Row(ctypes.Structure):
    _fields_ = [
        ('local_address', ctypes.c_ubyte * 16), ('local_scope', win.DWORD), ('local_port', win.DWORD),
        ('remote_address', ctypes.c_ubyte * 16), ('remote_scope', win.DWORD), ('remote_port', win.DWORD),
        ('state', win.DWORD), ('pid', win.DWORD),
    ]


def tcp_listeners(family, row_type):
    query = ctypes.WinDLL('iphlpapi').GetExtendedTcpTable
    query.argtypes = (win.LPVOID, win.LPDWORD, win.BOOL, win.ULONG, ctypes.c_int, win.ULONG)
    query.restype = win.DWORD
    size = win.DWORD()
    table = None
    for _ in range(4):
        result = query(table, ctypes.byref(size), False, family, 3, 0)  # TCP_TABLE_OWNER_PID_LISTENER
        if result == 0:
            count = win.DWORD.from_buffer(table).value
            return (row_type * count).from_buffer(table, ctypes.sizeof(win.DWORD))
        if result != 122:  # ERROR_INSUFFICIENT_BUFFER
            break
        table = ctypes.create_string_buffer(size.value)
    raise ctypes.WinError(result)


def port_owners(port):
    """Find IPv4 listeners, including wildcard listeners, on a conflicting port."""
    if sys.platform != 'win32':
        return set()
    owners = {
        row.pid for row in tcp_listeners(socket.AF_INET, Tcp4Row)
        if socket.ntohs(row.local_port & 0xffff) == port
        and socket.inet_ntop(socket.AF_INET, bytes(row.local_address)) in (BIND, '0.0.0.0')
    }
    if owners:
        return owners
    # An IPv6 dual-stack wildcard can also block an IPv4 bind.
    return {
        row.pid for row in tcp_listeners(socket.AF_INET6, Tcp6Row)
        if socket.ntohs(row.local_port & 0xffff) == port
        and socket.inet_ntop(socket.AF_INET6, bytes(row.local_address)) in ('::', f'::ffff:{BIND}')
    }


def is_port_conflict(error):
    return (getattr(error, 'winerror', None) in (10013, 10048)
            or error.errno in (errno.EADDRINUSE, 10013, 10048))


def process_arguments(pid):
    """Read the command line of a Windows listener, if the OS exposes it."""
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        result = subprocess.run(
            [powershell, '-NoProfile', '-NonInteractive', '-Command',
             '[Console]::OutputEncoding = [Text.Encoding]::UTF8; '
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine | ConvertTo-Json -Compress"],
            capture_output=True, check=True, encoding='utf-8', timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        command = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return ()
    if not command:
        return ()
    split = ctypes.WinDLL('shell32').CommandLineToArgvW
    split.argtypes = (win.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(win.LPWSTR)
    count = ctypes.c_int()
    args = split(command, ctypes.byref(count))
    if not args:
        return ()
    try:
        return tuple(args[:count.value])
    finally:
        free = ctypes.WinDLL('kernel32').LocalFree
        free.argtypes = (win.HLOCAL,)
        free.restype = win.HLOCAL
        free(args)


def run_folder(args):
    try:
        flag = args.index('--run-dir')
        script, folder = Path(args[flag - 1]), Path(args[flag + 1])
        if flag >= 2 and script.name.lower() == 'olserver.py' and folder.is_absolute():
            return folder
    except (ValueError, IndexError):
        pass
    return None


def conflict_message(pid, folder):
    return (f'{CONFLICT_PREFIX} (PID {pid or "unknown"}, {folder or "run folder unknown"}). '
            'Close it, or end that process, then press Play again.')


def bind_conflict_message(port):
    try:
        pid = min(port_owners(port), default=None)
    except OSError:
        pid = None
    return conflict_message(pid, run_folder(process_arguments(pid)) if pid else None)
