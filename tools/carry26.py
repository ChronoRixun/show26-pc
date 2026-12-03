"""Copy player state between stopped, compatible Show 26 runs on Windows."""

from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct


# Hash of the relinker hash and runtime library hash map in the final 0.1.4
# preparation stamp. Repository runs from that build have no package manifest.
LEGACY_BUILD = '6dc1339e7d5644901df2c3238640adbb0aa4a0a1b8c3518152d3eb36371117e6'
VERSION_PATTERN = r'([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?'
LOCK = '.play26.lock'
RECEIPT = 'carry-over.json'
RECEIPT_LIMIT = 1024 * 1024  # Launcher 1.2.1 receipt reader limit.
SAVE_DIRS = {'_sd', '_sd_mem', '_sd_backup', '_trophy'}
RUN_DIRS = SAVE_DIRS | {'download0', 'data', 'user'}
RUN_FILES = {'dd-state.json', 'unlock-all-cards.json'}
RECOVERY = {'_sd_backup_tmp', '_sd_backup_old', '_sd_restore_tmp', '_sd_restore_old'}
DOWNLOAD_SKIP = {'ui_download', 'player_default_rosters.zip', 'player_live_rosters.zip',
                 'texture_cache.xml', 'debug'}
DOWNLOAD_PLAYER = {'pa_save.bin', 'pxp_save.bin', 'pxp_rf_save.bin', 'player_accountid.dat', 'lg.dat',
                   'arenalogocache', 'arenauniforms'}
DOWNLOAD_ACCOUNT = re.compile(r'(?:\d+_[0-9a-f]+_\d+|grant_[0-9a-f]+_\d+|inv_[0-9a-f]+|'
                              r'audiounlockables_[0-9a-f]+\.dat)')
FORBIDDEN = {'app0', 'dump', 'snapshots'}
PARAM_SIZE = 1328
CHUNK = 1024 * 1024

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
DELETE = 0x00010000
SHARE_READ = 1
SHARE_WRITE = 2
SHARE_DELETE = 4
CREATE_NEW = 1
OPEN_EXISTING = 3
NO_FOLLOW = 0x00200000
BACKUP_SEMANTICS = 0x02000000
DELETE_ON_CLOSE = 0x04000000


class Refused(ValueError):
    """The source, destination or player state is incompatible or unsafe."""


class FileInfo(ctypes.Structure):
    _fields_ = [
        ('attributes', wintypes.DWORD), ('created', wintypes.FILETIME),
        ('accessed', wintypes.FILETIME), ('written', wintypes.FILETIME),
        ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD), ('size_low', wintypes.DWORD),
        ('links', wintypes.DWORD), ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD),
    ]


def version_key(version):
    match = re.fullmatch(VERSION_PATTERN, version) if isinstance(version, str) else None
    if match is None or len(version) > 80:
        raise Refused('invalid Show 26 package version')
    major, minor, patch, suffix = match.groups()
    identifiers = tuple((0, int(part)) if part.isdigit() else (1, part)
                        for part in suffix.split('.')) if suffix else ()
    return int(major), int(minor), int(patch), suffix is None, identifiers


def absolute(path):
    result = Path(os.path.abspath(path))
    if any(part.casefold() in FORBIDDEN or ':' in part or part.endswith((' ', '.'))
           for part in result.parts[1:]):
        raise Refused(f'player transfer cannot access {result}')
    return result


@contextmanager
def disk_handle(path, *, directory=False, access=GENERIC_READ, share=SHARE_READ,
                disposition=OPEN_EXISTING, flags=0, allow_hardlinks=False):
    import _winapi

    # Extended paths preserve literal names and support paths over MAX_PATH.
    name = str(path)
    if not name.startswith('\\\\?\\'):
        name = '\\\\?\\UNC\\' + name[2:] if name.startswith('\\\\') else '\\\\?\\' + name
    handle = _winapi.CreateFile(name, access, share, 0, disposition,
                                flags | NO_FOLLOW | BACKUP_SEMANTICS, 0)
    try:
        info = FileInfo()
        query = ctypes.WinDLL('kernel32', use_last_error=True).GetFileInformationByHandle
        if not query(wintypes.HANDLE(handle), ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Refused(f'reparse point in carry-over path: {path}')
        is_directory = bool(info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY)
        if ((directory is not None and is_directory != directory)
                or _winapi.GetFileType(handle) != _winapi.FILE_TYPE_DISK):
            raise Refused(f'unexpected file type in carry-over path: {path}')
        if not is_directory and info.links != 1 and not allow_hardlinks:
            raise Refused(f'multiply linked file in carry-over path: {path}')
        yield handle, info
    finally:
        _winapi.CloseHandle(handle)


@contextmanager
def stream(path, *, creating=False, **open_args):
    import _winapi
    import msvcrt

    if creating:
        open_args.update(access=GENERIC_WRITE, disposition=CREATE_NEW)
    with disk_handle(path, **open_args) as (handle, info):
        current = _winapi.GetCurrentProcess()
        duplicate = _winapi.DuplicateHandle(current, handle, current, 0, False, 2)
        try:
            fd = msvcrt.open_osfhandle(duplicate, os.O_BINARY | (os.O_WRONLY if creating else os.O_RDONLY))
        except OSError:
            _winapi.CloseHandle(duplicate)
            raise
        with os.fdopen(fd, 'wb' if creating else 'rb') as file:
            yield file, info


def pin_directory(stack, path):
    # Omitting FILE_SHARE_DELETE keeps the path component in place while in use.
    return stack.enter_context(disk_handle(path, directory=True, access=0, share=SHARE_READ | SHARE_WRITE))[1]


def pin_path(stack, path, *, create=False, allow_absent=False):
    for part in (*reversed(path.parents), path):
        try:
            pin_directory(stack, part)
        except FileNotFoundError:
            if create:
                try:
                    part.mkdir()
                except FileExistsError:
                    pass
                pin_directory(stack, part)
            elif allow_absent:
                return part.parent
            else:
                raise
    return path


def empty_destination(path):
    with ExitStack() as stack:
        try:
            pin_directory(stack, path)
        except FileNotFoundError:
            return False
        if any(path.iterdir()):
            raise Refused('carry-over requires a new or empty destination run')
    return True


@contextmanager
def source_lock(root, *, check=False, lock_name=LOCK):
    import msvcrt

    lock = root / lock_name
    with ExitStack() as handles:
        transient = False
        try:
            file, _ = handles.enter_context(stream(lock, share=SHARE_READ | SHARE_WRITE))
        except FileNotFoundError:
            if check:
                yield False
                # A first Play can create the lock while an advisory check is running.
                if os.path.lexists(lock):
                    raise Refused('source activity changed during carry-over check')
                return
            try:
                file, _ = handles.enter_context(stream(
                    lock, access=GENERIC_READ | DELETE, share=SHARE_READ | SHARE_WRITE | SHARE_DELETE,
                    disposition=CREATE_NEW, flags=DELETE_ON_CLOSE,
                ))
                transient = True
            except FileExistsError:
                file, _ = handles.enter_context(stream(lock, share=SHARE_READ | SHARE_WRITE))
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Refused(f'already playing in {root}') from None
        yield transient


def read_record(path):
    with stream(path) as (file, _):
        raw = file.read(RECEIPT_LIMIT + 1)
    try:
        if len(raw) <= RECEIPT_LIMIT:
            record = json.loads(raw)
            if isinstance(record, dict):
                return record
    except (ValueError, RecursionError):
        pass
    raise Refused(f'invalid carry-over metadata in {path.name}')


def source_version(source, *, title, title_version, eboot):
    stamp = read_record(source / 'preview26.json').get('inputs')
    if not isinstance(stamp, dict) or (stamp.get('title'), stamp.get('version'), stamp.get('eboot_sha256')) != (
            title, title_version, eboot):
        raise Refused('source run does not match the supported title, version and eboot')
    stamped = stamp.get('package_version')
    package = None
    for parent in source.parents:
        try:
            manifest = read_record(parent / 'show26-package.json')
        except FileNotFoundError:
            continue
        if type(manifest.get('format')) is not int or manifest['format'] != 1:
            raise Refused('invalid source package manifest format')
        installed = manifest.get('version')
        version_key(installed)
        if stamped is not None and stamped != installed:
            raise Refused('source package and run versions disagree')
        if stamped is None and installed != '0.1.4':
            raise Refused('source run has no package version stamp')
        package = parent
        break
    if stamped is not None:
        version_key(stamped)
        return stamped, package
    build = {key: stamp.get(key) for key in ('relinker_sha256', 'runtime')}
    payload = json.dumps(build, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(payload).hexdigest() != LEGACY_BUILD:
        raise Refused('unmarked source does not match the verified 0.1.4 build')
    return '0.1.4', package


def validate_native(file, path, size, sizes):
    parts = tuple(part.casefold() for part in path.parts)
    root, name = parts[0], parts[-1]
    sidecar = ((root == '_sd' and len(parts) == 2)
               or (root == '_sd_backup' and len(parts) == 3 and name.startswith('save.'))
               or (root == '_sd_mem' and len(parts) == 3 and re.fullmatch(r'slot\d+\..+', name)))
    if sidecar and name.endswith('.param') and size != PARAM_SIZE:
        raise Refused(f'invalid native save parameter size: {path}')
    if sidecar and name.endswith('.blocks'):
        blocks = file.read(32)
        if len(blocks) != size or not re.fullmatch(rb'[1-9][0-9]{0,19}\n?', blocks):
            raise Refused(f'invalid native save block count: {path}')
    if root == '_sd_mem' and sidecar and name.endswith('.journal'):
        blob = sizes.get(path.with_suffix('.bin'))
        magic = file.read(8)
        if blob is None or magic not in (b'APS5MJN1', b'APS5MJN2'):
            raise Refused(f'invalid native save memory journal: {path}')
        if magic == b'APS5MJN2':
            file.seek(PARAM_SIZE, os.SEEK_CUR)
        while file.tell() < size:
            header = file.read(16)
            if len(header) != 16:
                break
            offset, length = struct.unpack('<QQ', header)
            if offset + length > blob or length > size - file.tell():
                break
            file.seek(length, os.SEEK_CUR)
        else:
            if file.tell() == size:
                return
        raise Refused(f'invalid native save memory journal: {path}')
    if root == '_trophy' and len(parts) == 2 and re.fullmatch(r'-?\d+_\d+(?:\.stats)?\.txt', name):
        keys = set()
        key_limit = 2**64 if name.endswith('.stats.txt') else 2**31
        while line := file.readline(43):
            match = re.fullmatch(rb'([0-9]{1,20}) ([0-9]{1,20})\n?', line)
            if (match is None or (key := int(match[1])) >= key_limit
                    or int(match[2]) >= 2**64 or key in keys):
                raise Refused(f'invalid native trophy or stat record: {path}')
            keys.add(key)
    if parts == ('unlock-all-cards.json',):
        raw = file.read(4097)
        try:
            setting = json.loads(raw, object_pairs_hook=tuple) if len(raw) <= 4096 else None
            if (isinstance(setting, tuple) and len(setting) == 1 and setting[0][0] == 'unlock_all_cards'
                    and type(setting[0][1]) is bool):
                return
        except (ValueError, RecursionError):
            pass
        raise Refused('invalid unlock-all-cards.json preference')


def validate_dd(path, roster_source, *, imported_path=None):
    from dd import DiamondDynasty, load_catalogue, load_clubs, load_players

    # Use the same catalogue, roster and loader as online Play, with no service
    # startup, art preparation or state writes.
    players = load_players(roster_source)
    options = {} if imported_path is None else {'imported_path': imported_path}
    catalogue = load_catalogue(roster_source, players=players, **options)
    clubs = load_clubs(roster_source, players)
    try:
        dd = DiamondDynasty(path, catalogue, clubs, read_only=True)
        if dd.state is None or type(dd.state['version']) is not int or dd.state['version'] != 1:
            raise ValueError('unknown local Diamond Dynasty save version')
        return dd
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError) as error:
        # Loader errors may contain values from a corrupt save. Only surface its
        # explicit validation messages and JSON decoder locations.
        reason = str(error) if type(error) is ValueError and str(error).startswith((
            'unknown local Diamond Dynasty', 'invalid local Diamond Dynasty',
            'invalid imported card ID', 'different cards share item ID',
        )) else type(error).__name__
        raise Refused(f'Diamond Dynasty save could not be loaded: {reason}') from None


def file_signature(info):
    return (info.volume, info.index_high, info.index_low, info.size_high, info.size_low,
            info.written.dwHighDateTime, info.written.dwLowDateTime)


def data_path(root, relative, stack):
    for parent in reversed(relative.parents):
        if parent.parts:
            pin_directory(stack, root / parent)
    return root / relative


@dataclass
class Transfer:
    source: Path
    from_version: str | None
    to_version: str | None
    roster_source: Path
    files: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    transient_lock: bool = False
    original: dict = field(default_factory=dict)
    source_package: Path | None = None
    card_cache: dict | None = None
    imported_path: Path | None = None
    legacy_cleanup: dict | None = None

    def inventory(self):
        entries = {}

        def walk(folder, relative):
            parts = tuple(part.casefold() for part in relative.parts)
            for child in sorted(folder.iterdir()):
                name = child.name.casefold()
                if not parts and name not in RUN_DIRS | RUN_FILES:
                    continue
                if ((parts == ('download0',) and name in DOWNLOAD_SKIP)
                        or (parts == ('user', 'av_contents') and name == 'content_tmp')):
                    continue
                path = relative / child.name
                if name.rstrip(' .') in FORBIDDEN or ':' in name or name.endswith((' ', '.')):
                    raise Refused(f'unsupported player data path: {path}')
                if parts and parts[0] in SAVE_DIRS and (
                        re.search(r'\.tmp\.\d+\.\d+$', name) or (parts[0] == '_trophy' and name.endswith('.txt.tmp'))):
                    raise Refused(f'interrupted native save transaction: {path}')
                with disk_handle(child, directory=None, access=0, share=SHARE_READ | SHARE_WRITE) as (_, info):
                    if info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
                        if not parts and name in RUN_FILES:
                            raise Refused(f'expected a player data file: {path}')
                        entries[path] = (None, file_signature(info))
                        walk(child, path)
                    else:
                        if not parts and name in RUN_DIRS:
                            raise Refused(f'expected a player data directory: {path}')
                        entries[path] = ((info.size_high << 32) | info.size_low, file_signature(info))

        names = {child.name.casefold() for child in self.source.iterdir()}
        if pending := sorted(names & RECOVERY):
            raise Refused(f'interrupted native save transaction: {pending[0]}')
        if 'dd-state.json' not in names and any(name.startswith('.dd-state-') for name in names):
            raise Refused('Diamond Dynasty has only a temporary save and needs recovery')
        walk(self.source, Path())
        return entries

    def collect(self, stage=None):
        self.original = self.inventory()
        sizes = {path: size for path, (size, _) in self.original.items() if size is not None}
        if stage is not None and sum(sizes.values()) > shutil.disk_usage(stage).free:
            raise Refused('insufficient space for the player data')
        for relative, (size, signature) in self.original.items():
            parts = [part.casefold() for part in relative.parts]
            if size is None:
                if stage is not None:
                    with ExitStack() as handles:
                        data_path(stage, relative, handles).mkdir()
                continue
            with ExitStack() as handles:
                source = data_path(self.source, relative, handles)
                file, info = handles.enter_context(stream(source))
                if file_signature(info) != signature:
                    raise Refused(f'player data changed during carry-over: {relative}')
                validate_native(file, relative, size, sizes)
                file.seek(0)
                if stage is None:
                    digest = hashlib.file_digest(file, 'sha256').hexdigest()
                else:
                    target = data_path(stage, relative, handles)
                    copied = hashlib.sha256()
                    with stream(target, creating=True) as (dest, _):
                        while block := file.read(CHUNK):
                            dest.write(block)
                            copied.update(block)
                        dest.flush()
                        os.fsync(dest.fileno())
                    digest = copied.hexdigest()
                    with stream(target) as (dest, info):
                        if ((info.size_high << 32) | info.size_low) != size or (
                                hashlib.file_digest(dest, 'sha256').hexdigest() != digest):
                            raise Refused(f'player data copy did not verify: {relative}')
                if parts == ['dd-state.json']:
                    options = {} if self.imported_path is None else {'imported_path': self.imported_path}
                    validate_dd(source if stage is None else target, self.roster_source, **options)
            self.files.append({'path': relative.as_posix(), 'size': size, 'sha256': digest})
            if parts[0] == 'download0' and parts[1] not in DOWNLOAD_PLAYER and not (
                    len(parts) == 2 and DOWNLOAD_ACCOUNT.fullmatch(parts[1])):
                self.unknown.append(relative.as_posix())
        self.files.sort(key=lambda entry: entry['path'])
        self.unknown.sort()

    def check_unchanged(self):
        if self.inventory() != self.original:
            raise Refused('player data changed during carry-over')

    def receipt(self, reason=None):
        result = {
            'schema': 1, 'from_run': str(self.source), 'from_package_version': self.from_version,
            'to_package_version': self.to_version, 'files': self.files, 'unclassified_download0': self.unknown,
            'total_bytes': sum(entry['size'] for entry in self.files), 'reason': reason,
            'transient_source_lock': self.transient_lock, 'result': 'refused' if reason else 'ok',
        }
        if self.card_cache is not None:
            result['card_cache'] = self.card_cache
        if self.legacy_cleanup is not None:
            result['legacy_cleanup'] = self.legacy_cleanup
        return result

    def receipt_payload(self):
        payload = (json.dumps(self.receipt(), separators=(',', ':')) + '\n').encode()
        if len(payload) > RECEIPT_LIMIT:
            raise Refused('carry-over inventory exceeds the launcher receipt size limit')
        return payload

    def write_receipt(self, stage):
        with stream(stage / RECEIPT, creating=True) as (file, _):
            file.write(self.receipt_payload())
            file.flush()
            os.fsync(file.fileno())
