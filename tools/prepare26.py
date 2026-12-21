"""Prepare a local Windows run from an extracted Show 26 app0."""

import argparse
import atexit
from contextlib import ExitStack, suppress
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import tomllib

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.modules['prepare26'] = sys.modules[__name__]

import filelist26
from pkg_metadata26 import (
    AMPR_INDEX, METADATA_LIMITS, PARAM, PLAYGO, PLAYGO_CHUNK_COUNT, UNREAD_METADATA, VALIDATORS,
    ParamError, param_identity, playgo_chunk_count,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGED = (ROOT / 'show26-package.json').is_file()
RUNTIME = ROOT / ('runtime' if PACKAGED else 'anykyty/AnyKyty-26')
BUILD = RUNTIME / 'build'
SERVER = ROOT / 'server'
PATCHES = ROOT / ('patches' if PACKAGED else 'anykyty/patches')
DEFAULT_RUN = ROOT / ('game' if PACKAGED else 'out/preview1')
WINLIBS = Path(os.environ.get('SHOW26_WINLIBS', ROOT / 'toolchain' / 'winlibs' / 'bin'))
TITLE = 'PPSA30630'
VERSION = '01.018.000'
EBOOT_SHA256 = 'ccdda27a7f925de7da216c440b9eb2fbbd1b76f841b4d2a947a71148e5590f2e'
PIPELINE_TITLE = 'PPSA30630'
PIPELINE_VERSION = '01.018.000'
PIPELINE_NAME = f'{PIPELINE_TITLE}_{PIPELINE_VERSION}.kpm'
PIPELINE_MEMBER = f'content/{PIPELINE_TITLE}/pipelines/{PIPELINE_NAME}'
PIPELINE_ASSET = f'assets/pipelines/{PIPELINE_NAME}'
PIPELINE_SHA256 = '1e59c397e34752513e2bcaf388f378c54698271d60cb897dfb0fc9ebd7e03c49'
UNWRAPPED_EBOOT_SHA256 = '9a5adad30c5b7af4e90bde05a28b46cfaebf6697d94bf64d757559e6baeea0e7'
UNWRAPPED_LIBC_SHA256 = '1f440564a488e0c735c87e6513c71c3ada6d1a23809df9f581c797ceb7463faa'
DUMP_LIBC = 'sce_module/libc.prx'
GUEST_LIBC = 'app0/sce_module/libc.prx.guest.prx'
STAMP = 'preview26.json'
BOX_SCORE_HOOK = b'Show 26 box-score names installed'
BASE_IMAGES = ('app.exe', 'app-online.exe')
H2H_IMAGES = ('app-h2h.exe', 'app-h2h-menu.exe')
ONLINE_PATCHES = ('show26-online-cache-budget.toml',)
RESOLUTION_TABLE_OFFSET = 0x2D42C70
RESOLUTION_TABLE = struct.pack(
    '<18I', 1920, 1080, 2240, 1260, 2560, 1440, 2880, 1620, 3200, 1800,
    3360, 1890, 3520, 1980, 3680, 2070, 3840, 2160,
)
RENDER_SIZES = {1080: (1920, 1080), 900: (1600, 900), 720: (1280, 720)}
DIRECT_PATCHES = tuple(f'show26-h2h-{name}.toml' for name in (
    'listener', 'waits', 'startup-disconnect', 'ping-ownership', 'rematch-connected',
))
MENU_PATCHES = (*DIRECT_PATCHES, 'show26-h2h-online-bypass.toml')
ASSET_DIRS = ('BOOT', 'CROSS', 'FLUX', 'PS4', 'PS5', 'sce_sys')
OPTIONAL_ASSET_DIRS = ('_DUPLEX_', 'fakelib')
ASSET_FILES = (AMPR_INDEX, 'eboot.bin', 'FILELIST_PS5.BIN')
FRONTEND_OVERLAY = 'servers_local.xml'
CERT_FILES = ('ca.pem', 'ca.key', 'server.pem', 'server.key')
# The game loads this shader bank first and crashes without a message when it is not there.
START_FILE = 'PS5/SHADERS/BANK_STANDARD/ENGINESHADERS.FXBPS5'
FILE_LIST = 'FILELIST_PS5.BIN'
RUN_SUPPORT = ('ssl/cert.pem', 'app0/FRONTEND/servers_local.xml')
TOOLCHAIN_DLLS = ('libgcc_s_seh-1.dll', 'libstdc++-6.dll', 'libwinpthread-1.dll')
RUNTIME_DLLS = ('mimalloc.dll', 'mimalloc-redirect.dll')
CERTGEN = {name: f'runtime/tools/{name}.exe' for name in ('gen_key', 'cert_write')}
HOSTS = (
    'config.mlb.mlbtheshow.net',
    'production.mlb.mlbtheshow.net',
    'production.mlb26.mlbtheshow.net',
    'devaccount.mlb.mlbtheshow.net',
    'qa1.mlb26.mlbtheshow.net',
    's3.amazonaws.com',
    'theshow-shared.s3.us-east-2.amazonaws.com',
)

DUMP_SHA256 = {
    DUMP_LIBC: '96898077db1f2f8ebdfb9eca9ff9f0ebfe462edfb96f952df5e9a6e70dde8398',
    # Top-level files copied to app0.
    AMPR_INDEX: '1462f31659e8f1361fa3e25a829326c7fa54a86aa55674b417b3873da962ff44',
    'eboot.bin': EBOOT_SHA256,
    'FILELIST_PS5.BIN': '719bba3be520e9c47f5504dc83dc03ad010552a628e8b3cedb640bf1de0b05f1',
    # Loose FRONTEND files copied by stage_assets.
    'FRONTEND/CUSTOMTEAMLOCATIONS.TDT': 'd91031c5b73134fa481b42305f73609d8ac75bffda8bd27303291e456dafed97',
    'FRONTEND/CUSTOMTEAMNAMES.TDT': '28b37a7ca2faff7bbf74f1289ce81926881a98bd56f005f2bdea6d15b7505a76',
    'FRONTEND/FACE.DAT': 'f2b398ebeed70ac889f4a488078fe4abdb0d7f6378eb208d666f295e008480bb',
    'FRONTEND/MLB13V1.TSD': 'b9c11c65343bda17ca982e26a9f0f970d09f0010d7ace11f6ca011d881385424',
    'FRONTEND/PERSONALITY_TABLE.XML': '3549374a5cc058423755d11ec8abf9382ac6c1d672228d93346df83c85b85586',
    'FRONTEND/PROFILE_ACHIEVEMENTS.XML': '07a0d4f434216427b20493d0275aba139d69dff1aceddaa52547b351c858dde3',
    'FRONTEND/SAVEDATA_KEY.BIN': '595918ea3dc4bfc6b1ea3c7cc1e25f41c3d7f05318b8d3d896e6b7b7a0de2d5c',
    'FRONTEND/SERVERS.XML': '316b51e9bd01af08283603035435a32d0f01b5c375f24bff15f8ff86ffa9d142',
    'FRONTEND/VF_PATTERNS.XML': 'de69197377833876787aba7a86bcc9aaf55bf2ba642672c18d6e209bfb5153a9',
    # Default and live roster inputs read by the local server.
    'FRONTEND/STATS/PLAYERS.BIN': 'e9c98bc79afbb5e0f148aa55bb794c9cea535b512ad374915ac8bbdd745f91c9',
    'FRONTEND/STATS/PLAYERS_LIVE.BIN': 'e0ba1f1a64f2878f4335c23e4f7e96eda29b427645a8f3933c5523c84b64a740',
    'FRONTEND/STATS/ROSTERS.BIN': 'd83a6974d28e009d295329d8f4284f73ded2e78f0b540d7f927449deffa5630b',
    'FRONTEND/STATS/ROSTERS_LIVE.BIN': 'd83a6974d28e009d295329d8f4284f73ded2e78f0b540d7f927449deffa5630b',
    'FRONTEND/STATS/STATS.BIN': '0d89a714ae788fea593a58ffa8e74c97f3b53316aafb4fe61e1eb15e8cc16792',
    'FRONTEND/STATS/STATS_LIVE.BIN': '0d89a714ae788fea593a58ffa8e74c97f3b53316aafb4fe61e1eb15e8cc16792',
    # Title metadata, PlayGo and trophy data read through the sce_sys junction.
    'sce_sys/icon0.png': '50d0e9d747ee7249dbf3fe0a1b51f200878b8c0de9e5915039e57abee482418a',
    'sce_sys/param.json': 'c5e0122c68637078b860b6a4cf202ff7ba86cdd925d383c50bf24ff19f542a93',
    'sce_sys/playgo-chunk.dat': 'b142cb39e1f6c6baa5198d9958c48d92d125df22b845d535fbb7b5ede989d0dc',
    'sce_sys/trophy2/trophy00.ucp': 'f20bbf18596fa82e42ec28c9b5f0f137167c59e178cf1c4dbaaee5fdb515564a',
    'sce_sys/uds/uds00.ucp': '09874bb61f6bf4009a86062e7cb44edb6c3b8b7ad8695f5893127fcd3f9e3867',
}


DIAGNOSTIC_FILES = tuple(DUMP_SHA256)
REQUIRED_DUMP_DIRS = (*ASSET_DIRS, 'FRONTEND', 'FRONTEND/STATS')
DIAGNOSTIC_DIRS = (*REQUIRED_DUMP_DIRS, 'sce_module')
DIAGNOSTIC_PREFIX = 'SHOW26_SETUP_DIAGNOSTIC '
DIAGNOSTIC_FLAG = '--diagnose-dump-json'


def param_summary(problem):
    status = {
        'missing': 'file missing',
        'unreadable': 'file unreadable',
        'malformed': 'malformed metadata',
        'oversized': 'metadata exceeds the size limit',
        'invalid_fields': 'invalid required metadata fields',
        'identity_mismatch': 'title or version mismatch',
    }[problem['status']]
    messages = [f'{PARAM}: {status}.']
    identity = problem['identity']
    if identity:
        for field, label in (('title_id', 'Title ID'), ('content_version', 'Content version'),
                             ('app_version', 'App version')):
            if identity[field] == 'mismatch':
                messages.append(f'{label} differs from the supported copy.')
        if identity['version_conflict']:
            messages.append('Content version and app version disagree.')
    return ' '.join(messages)


def plain_path(path):
    path = os.fspath(path)
    if sys.platform != 'win32':
        return Path(path)
    if path[:8].upper() == '\\\\?\\UNC\\':
        path = '\\\\' + path[8:]
    elif path.startswith('\\\\?\\') and path[5:7] == ':\\':
        path = path[4:]
    return Path(path)


def extended_path(path):
    """Use absolute, normalized Windows names for filesystem calls."""
    if sys.platform != 'win32':
        return Path(path)
    path = plain_path(path)
    name = os.path.normpath(path) if path.is_absolute() else os.path.abspath(path)
    if name.startswith(('\\\\?\\', '\\\\.\\')):
        return Path(name)
    return Path('\\\\?\\UNC\\' + name[2:] if name.startswith('\\\\') else '\\\\?\\' + name)


def create_junction(target, path):
    from _winapi import CreateJunction

    CreateJunction(str(plain_path(target)), str(extended_path(path)))


def sha256(path):
    with extended_path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def output_path(dump, requested):
    output = requested.resolve()
    if output.is_relative_to(dump) or dump.is_relative_to(output):
        raise ValueError('choose an output folder outside the dump and its parents')
    if requested.is_symlink() or requested.is_junction():
        raise ValueError('the output folder must be a real directory')
    if PACKAGED and (not output.is_relative_to(ROOT) or output == ROOT):
        raise ValueError('choose a run directory inside the extracted package folder')
    return output


def owned_stage(stage, parent):
    return stage.resolve() == stage and stage.parent == parent and not stage.is_junction()


class DumpMismatch(ValueError):
    def __init__(self, changed, missing, *, changed_hashes, accepted=None, metadata_errors=(),
                 unreadable=(), directories=None, param=None):
        self.directories = directories or {}
        self.param = param
        self.changed = tuple(changed)
        self.missing = tuple(missing)
        self.unreadable = tuple(unreadable)
        self.changed_hashes = changed_hashes
        self.accepted = accepted or {}
        self.counts = {
            'changed': len(changed_hashes), 'missing': len(missing), 'unreadable': len(unreadable),
            'unexpected': len(changed) - len(changed_hashes),
        }
        unexpected = [(name, detail) for name, detail in changed if name not in changed_hashes]
        problems = [*((name, detail) for name, detail in changed if name in changed_hashes), *missing, *unreadable]
        names = [name for name, _ in problems]
        extra_metadata = [(name, detail) for name, detail in metadata_errors if name not in names]
        names.extend(name for name, _ in extra_metadata + unexpected)
        first = names[0] if names else next(iter(self.directories))
        others = len(names) + len(self.directories) - 1
        summary = first + (f' and {others} {"other" if others == 1 else "others"}' if others else '')
        if changed or extra_metadata:
            reason = f"Your game folder doesn't match the expected unmodified {TITLE} {VERSION} copy"
        elif unreadable or 'unreadable' in self.directories.values():
            reason = 'Your game folder has unreadable inputs'
        else:
            reason = 'Your game folder is missing required files'
        visible = [
            f'{name} (found {changed_hashes[name][:12]})' if name in changed_hashes else name
            for name in names[:6]
        ]
        if len(names) > len(visible):
            visible.append(f'and {len(names) - len(visible)} more')
        counts = ', '.join(f'{count} {status}' for status, count in self.counts.items() if count)
        message = f'{reason} ({summary}).' + (f' Files: {counts}.' if counts else '')
        if self.directories:
            message += ' Directories: ' + ', '.join(f'{name} ({status})' for name, status in self.directories.items()) + '.'
        if param:
            message += ' ' + param_summary(param)
        if metadata_errors:
            message += ' ' + ' '.join(f'{name}: {detail}.' for name, detail in metadata_errors)
        if DUMP_LIBC in changed_hashes:
            message += ' A differing libc.prx can use the runtime fallback when the other checks pass.'
        if visible:
            message += f' Affected files are {", ".join(visible)}.'
        if param and param['status'] == 'identity_mismatch':
            message += f' Choose a copy of {TITLE} with update {VERSION}.'
        elif names:
            message += ' Copy them again from your original game copy, or remove any mods from the game folder, then try again.'
        else:
            message += ' Check that the whole game folder was copied, then try again.'
        # Keep the receipt text for existing callers. Refusal rows omit the
        # arbitrary package keys that the param.json receipt can contain.
        safe_acceptances = self.accepted.copy()
        if PARAM in safe_acceptances:
            observed = safe_acceptances[PARAM]['sha256']
            safe_acceptances[PARAM] = {
                'sha256': observed, 'acceptance': f'accepted: {PARAM} has compatible metadata (found {observed[:12]})',
            }
        details = [*unexpected, *problems, *extra_metadata, *self.directories.items()]
        self.details = '\n'.join([*(f'{name}: {detail}' for name, detail in details),
                                  *metadata_acceptances(safe_acceptances, full_hash=True)])
        super().__init__(message)


def metadata_acceptances(metadata, *, full_hash=False):
    lines = []
    for name in sorted(metadata):
        item = metadata[name]
        line = item['acceptance']
        if full_hash:
            line += f' [SHA-256 {item["sha256"]}]'
        lines.append(line)
    return lines


def record_metadata_acceptances(stage, inputs):
    lines = metadata_acceptances(inputs.get('dump_metadata', {}), full_hash=True)
    if lines:
        with (stage / 'prepare.log').open('ab') as log:
            log.write(('\n'.join(lines) + '\n').encode('utf-8'))


def read_dump_metadata(path, limit):
    with path.open('rb') as source:
        data = source.read(limit + 1)
        digest = hashlib.sha256(data)
        if len(data) > limit:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
    return data, digest.hexdigest()


def legacy_param_error(data):
    # A matching pin still uses the original, narrower identity check.
    try:
        metadata = json.loads(data.decode('utf-8'))
    except (ValueError, RecursionError):
        return ParamError('malformed', 'invalid runtime JSON')
    if not isinstance(metadata, dict):
        return ParamError('invalid_fields', 'JSON root must be an object')
    if metadata.get('titleId') != TITLE or metadata.get('contentVersion') != VERSION:
        identity = param_identity(metadata)
        invalid = any(identity[field] in ('missing', 'invalid') for field in ('title_id', 'content_version'))
        status = 'invalid_fields' if invalid else 'identity_mismatch'
        return ParamError(status, f'expected title {TITLE} version {VERSION}', identity)
    return None


def dump_entry_is(path, kind):
    try:
        return kind(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def verify_dump(dump, *, libc_free=False):
    dump = extended_path(dump)
    directories = {}
    for name in REQUIRED_DUMP_DIRS:
        try:
            if not dump_entry_is(dump / name, stat.S_ISDIR):
                directories[name] = 'missing'
        except OSError:
            directories[name] = 'unreadable'
    changed = []
    changed_hashes = {}
    missing = []
    unreadable = []
    accepted = {}
    metadata_errors = []
    param_data = None
    param = None
    for name, expected in DUMP_SHA256.items():
        if libc_free and name == DUMP_LIBC:
            continue
        path = dump / name
        validator = VALIDATORS.get(name)
        try:
            if not dump_entry_is(path, stat.S_ISREG):
                missing.append((name, f'expected SHA-256 {expected}, file missing'))
                if name == PARAM:
                    param = {'status': 'missing', 'identity': None}
                continue
            if validator is None:
                observed = sha256(path)
            else:
                limit = METADATA_LIMITS[name]
                data, observed = read_dump_metadata(path, limit)
                if name == PARAM:
                    param_data = data
        except OSError:
            unreadable.append((name, f'expected SHA-256 {expected}, file unreadable'))
            if name == PARAM:
                param = {'status': 'unreadable', 'identity': None}
            continue

        if observed == expected:
            continue
        detail = f'expected SHA-256 {expected}, found SHA-256 {observed}'
        acceptance = None
        if name in UNREAD_METADATA:
            acceptance = f'differs ({UNREAD_METADATA[name]})'
        elif name == FILE_LIST:
            rows = filelist26.game_files(dump)
            if filelist26.rebuild(rows, expected):
                acceptance = 'differs, using the original list rebuilt from your game files'
            else:
                metadata_errors.append((name, filelist26.describe(rows, path.read_bytes())))
        elif validator is not None:
            try:
                if len(data) > limit:
                    raise ParamError('oversized', f'file exceeds {limit} bytes')
                acceptance = validator(data)
            except ValueError as error:
                if name == PARAM:
                    param = {'status': error.status, 'identity': error.identity}
                metadata_errors.append((name, str(error)))
                detail = f'{error} ({detail})'
        if acceptance is None:
            changed.append((name, detail))
            changed_hashes[name] = observed
        else:
            accepted[name] = {
                'sha256': observed,
                'acceptance': f'accepted: {name} {acceptance} (found {observed[:12]})',
            }
            if name == PLAYGO and playgo_chunk_count(data) < PLAYGO_CHUNK_COUNT:
                accepted[name]['min_package_chunks'] = PLAYGO_CHUNK_COUNT

    known = {name.casefold() for name in DUMP_SHA256}
    for directory in ('FRONTEND', 'sce_module'):
        if directory in directories:
            continue
        try:
            folder = dump / directory
            entries = ((path for path in folder.iterdir()
                        if not path.is_dir() and path.name.casefold() != FRONTEND_OVERLAY)
                       if directory == 'FRONTEND' else folder.glob('*.prx', case_sensitive=False))
            for path in sorted(entries):
                name = path.relative_to(dump).as_posix()
                if name.casefold() not in known:
                    changed.append((name, 'unexpected file for this version'))
        except OSError:
            directories[directory] = 'unreadable'
    if param is None and param_data is not None:
        error = legacy_param_error(param_data)
        if error:
            param = {'status': error.status, 'identity': error.identity}
            metadata_errors.append((PARAM, str(error)))
    if changed or missing or unreadable or directories or param:
        raise DumpMismatch(changed, missing, changed_hashes=changed_hashes, accepted=accepted,
                           metadata_errors=metadata_errors, unreadable=unreadable, directories=directories, param=param)
    return accepted


def verified_dump_inputs(dump, *, libc_free=False):
    if libc_free:
        return True, verify_dump(dump, libc_free=True)
    try:
        return False, verify_dump(dump)
    except DumpMismatch as error:
        if (error.missing or error.unreadable or error.directories or error.param
                or [name for name, _ in error.changed] != [DUMP_LIBC]):
            raise
        return True, verify_dump(dump, libc_free=True)


def select_libc_mode(dump, *, libc_free=False):
    mode, _ = verified_dump_inputs(dump, libc_free=libc_free)
    return mode


def diagnose_dump(dump, *, libc_free=False):
    """Return only the data intended for the explicit diagnostic preview."""
    report = {
        'schema': 1, 'result': 'matches', 'libc_mode': None,
        'counts': dict.fromkeys(('changed', 'missing', 'unreadable', 'unexpected'), 0),
        'files': {}, 'directories': {}, 'param': None,
    }
    try:
        runtime_libc, _ = verified_dump_inputs(dump, libc_free=libc_free)
    except DumpMismatch as error:
        report['result'] = 'refused'
        report['counts'] = {status: min(count, 2_147_483_647) for status, count in error.counts.items()}
        affected = dict.fromkeys(error.changed_hashes, 'changed')
        affected.update((name, 'missing') for name, _ in error.missing)
        affected.update((name, 'unreadable') for name, _ in error.unreadable)
        report['files'] = {name: affected[name] for name in DIAGNOSTIC_FILES if name in affected}
        report['directories'] = {name: error.directories[name] for name in DIAGNOSTIC_DIRS
                                 if name in error.directories}
        report['param'] = error.param
    except (OSError, ValueError):
        report['result'] = 'unavailable'
    else:
        report['libc_mode'] = 'runtime' if runtime_libc else 'pinned'
    return report


def diagnose_dump_command(argv):
    if len(argv) != 1 and not (len(argv) == 2 and argv[1] == '--libc-free'):
        print(f'Usage: prepare26.py {DIAGNOSTIC_FLAG} <app0> [--libc-free]', file=sys.stderr)
        return 2
    report = diagnose_dump(Path(argv[0]), libc_free=len(argv) == 2)
    print(DIAGNOSTIC_PREFIX + json.dumps(report, ensure_ascii=True, separators=(',', ':')))
    return 0 if report['result'] == 'matches' else 1


def runtime_files(lib_dir, runtime_bin):
    files = {path.name: plain_path(path) for path in extended_path(lib_dir).glob('*.prx')}
    required = ('libc', 'libkernel', 'libSceAgcDriver', 'libSceVideoOut', 'libSceNet', 'libSceNetCtl',
                'libSceHttp', 'libSceHttp2', 'libSceSsl', 'libSceNpAuth', 'libSceNpManager', 'libSceNpWebApi2')
    if not all(f'{name}.prx' in files for name in required):
        raise ValueError(f'incomplete Show 26 runtime in {lib_dir}')
    for name in RUNTIME_DLLS:
        files[name] = lib_dir / name
    for name in TOOLCHAIN_DLLS:
        files[name] = runtime_bin / name
    for name, path in files.items():
        if not extended_path(path).is_file():
            raise ValueError(f'missing runtime file {name} in {path.parent}')
    return files


def packaged_pipeline(inputs):
    if not PACKAGED or (inputs['title'], inputs['version']) != (PIPELINE_TITLE, PIPELINE_VERSION):
        return None
    source = extended_path(ROOT / PIPELINE_MEMBER)
    inventory = extended_path(ROOT / 'SHA256SUMS.txt')
    rows = []
    if inventory.is_file():
        with inventory.open(encoding='utf-8') as stream:
            suffix = '  ' + PIPELINE_MEMBER.casefold()
            rows = [line.rstrip() for line in stream if line.rstrip().casefold().endswith(suffix)]
    if not rows and not source.exists():
        return None
    if rows != [f'{PIPELINE_SHA256}  {PIPELINE_MEMBER}'] or not source.is_file() or sha256(source) != PIPELINE_SHA256:
        raise ValueError(f'missing or invalid pipeline manifest or inventory entry for {PIPELINE_MEMBER}')
    return source


_rebuilt = None


def file_list_source(dump):
    """The player's own list when it is the original one, otherwise a rebuilt copy. The game folder is never changed."""
    global _rebuilt
    path = dump / FILE_LIST
    expected = DUMP_SHA256[FILE_LIST]
    if sha256(path) == expected:
        return path
    data = filelist26.rebuild(filelist26.game_files(dump), expected)
    if data is None:
        raise ValueError(f'{FILE_LIST} cannot be rebuilt from this game folder')
    if _rebuilt is None:
        folder = tempfile.TemporaryDirectory(prefix='show26-list-')
        atexit.register(folder.cleanup)
        _rebuilt = Path(folder.name) / FILE_LIST
    _rebuilt.write_bytes(data)
    return _rebuilt


def asset_sources(dump):
    dump = extended_path(dump)
    asset_dirs = (*ASSET_DIRS, *(name for name in OPTIONAL_ASSET_DIRS if (dump / name).is_dir()))
    junctions = {f'app0/{name}': dump / name for name in asset_dirs}
    files = {f'app0/{name}': dump / name for name in ASSET_FILES}
    files[f'app0/{FILE_LIST}'] = file_list_source(dump)
    for source in (dump / 'FRONTEND').iterdir():
        if source.name.casefold() == FRONTEND_OVERLAY:
            continue
        paths = junctions if source.is_dir() else files
        paths[f'app0/FRONTEND/{source.name}'] = source
    files[f'app0/FRONTEND/{FRONTEND_OVERLAY}'] = SERVER / FRONTEND_OVERLAY
    return ({name: plain_path(path) for name, path in files.items()},
            {name: plain_path(target) for name, target in junctions.items()})


def stage_assets(dump, run):
    run = extended_path(run)
    files, junctions = asset_sources(dump)
    (run / 'app0/FRONTEND').mkdir(parents=True)
    (run / 'app0/sce_module').mkdir()
    for name, source in junctions.items():
        create_junction(source, run / name)
    for name, source in files.items():
        shutil.copyfile(extended_path(source), run / name)
    return tuple(files)


def create_certificates(destination, scratch, openssl):
    certs = scratch / 'certs'
    certs.mkdir()
    if PACKAGED:
        create_packaged_certificates(certs)
    else:
        create_openssl_certificates(certs, openssl)
    destination = extended_path(destination)
    destination.mkdir()
    for name in CERT_FILES:
        shutil.copyfile(certs / name, destination / name)


def create_openssl_certificates(certs, openssl):
    env = os.environ.copy()
    config = certs / 'openssl.cnf'
    config.write_text('[req]\ndistinguished_name = dn\n[dn]\n', encoding='ascii')
    env['OPENSSL_CONF'] = config.name
    names = ','.join(('IP:127.0.0.1', 'DNS:localhost', *(f'DNS:{host}' for host in HOSTS)))
    leaf = certs / 'server.ext'
    leaf.write_text(
        'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
        f'extendedKeyUsage=serverAuth\nsubjectAltName={names}\n', encoding='ascii',
    )

    def run(*args):
        result = subprocess.run(
            [openssl, *args], cwd=certs, env=env, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            raise ValueError(f'local TLS certificate setup failed (OpenSSL {args[0]})')

    run('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '3650',
        '-subj', '/CN=Show 26 Local CA', '-addext', 'basicConstraints=critical,CA:TRUE,pathlen:0',
        '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', 'ca.key', '-out', 'ca.pem')
    csr = 'server.csr'
    run('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-subj', '/CN=localhost',
        '-keyout', 'server.key', '-out', csr)
    run('x509', '-req', '-in', csr, '-CA', 'ca.pem', '-CAkey', 'ca.key',
        '-set_serial', f'0x{os.urandom(16).hex()}', '-days', '397', '-sha256',
        '-extfile', leaf.name, '-out', 'server.pem')
    run('verify', '-purpose', 'sslserver', '-CAfile', 'ca.pem',
        '-verify_ip', '127.0.0.1', 'server.pem')


def create_packaged_certificates(certs):
    def run(tool, *args):
        result = subprocess.run(
            [ROOT / CERTGEN[tool], *args], cwd=certs, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            raise ValueError(f'local TLS certificate setup failed ({tool})')

    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=5)

    def validity(days):
        return (f'not_before={start:%Y%m%d%H%M%S}', f'not_after={now + timedelta(days=days):%Y%m%d%H%M%S}',
                'serial_hex=01' + os.urandom(16).hex())

    for name in ('ca.key', 'server.key'):
        run('gen_key', 'type=rsa', 'rsa_keysize=2048', f'filename={name}')
    run('cert_write', 'selfsign=1', 'issuer_name=CN=Show 26 Local CA', 'issuer_key=ca.key',
        'is_ca=1', 'max_pathlen=0', 'key_usage=key_cert_sign,crl_sign', 'output_file=ca.pem',
        *validity(3650))
    names = ';'.join(('IP:127.0.0.1', 'DNS:localhost', *(f'DNS:{host}' for host in HOSTS)))
    run('cert_write', 'issuer_crt=ca.pem', 'issuer_key=ca.key', 'subject_name=CN=localhost',
        'subject_key=server.key', 'key_usage=digital_signature,key_encipherment',
        'ext_key_usage=serverAuth', f'san={names}', 'output_file=server.pem', *validity(397))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs / 'server.pem', certs / 'server.key')
    trust = ssl.create_default_context(cafile=str(certs / 'ca.pem'))
    if trust.cert_store_stats()['x509_ca'] != 1:
        raise ValueError('generated local trust file does not contain one CA')


def manifest_path(name):
    return PATCHES / (Path(name).with_suffix('.json') if PACKAGED else name)


def file_backed_segments(elf):
    with elf.open('rb') as source:
        header = source.read(64)
        if len(header) != 64 or header[:6] != b'\x7fELF\x02\x01':
            raise ValueError('expected a 64-bit little-endian executable')
        offset, = struct.unpack_from('<Q', header, 32)
        size, count = struct.unpack_from('<HH', header, 54)
        if size != 56 or offset + size * count > elf.stat().st_size:
            raise ValueError('invalid executable program headers')
        source.seek(offset)
        return [(file_offset, va, length) for kind, _, file_offset, va, _, length, _, _ in
                (struct.unpack('<II6Q', source.read(size)) for _ in range(count)) if kind == 1]


def recover_manifest(names, elf, merged):
    segments = file_backed_segments(elf)
    with elf.open('rb') as source:
        for name in names:
            manifest = json.loads(extended_path(manifest_path(name)).read_bytes())
            if manifest['format'] != 1:
                raise ValueError(f'unexpected patch manifest {name}')
            for patch in manifest['patch']:
                va, length = patch['va'], patch['length']
                offsets = [offset + va - start for offset, start, size in segments
                           if start <= va and va + length <= start + size]
                if patch['target'] != 'input.elf' or not 0 < length <= 4096 or len(offsets) != 1:
                    raise ValueError(f'invalid patch range in {name}')
                source.seek(offsets[0])
                expected = source.read(length)
                if len(expected) != length or hashlib.sha256(expected).hexdigest() != patch['sha256']:
                    raise ValueError(f'local executable differs at a guarded patch range in {name}')
                merged.write('\n[[patch]]\n')
                merged.write(f'va = {va}\n')
                merged.write(f'expected = "{expected.hex()}"\n')
                for key in ('target', 'name', 'description', 'value'):
                    merged.write(f'{key} = {json.dumps(patch[key], ensure_ascii=False)}\n')


def combine_manifests(names, output, elf):
    with output.open('x', encoding='utf-8', newline='\n') as merged:
        merged.write('format = 1\n')
        if PACKAGED:
            recover_manifest(names, elf, merged)
            return
        for name in names:
            content = extended_path(manifest_path(name)).read_text(encoding='utf-8')
            lines = content.splitlines()
            if not lines or lines[0] != 'format = 1' or tomllib.loads(content)['format'] != 1:
                raise ValueError(f'unexpected patch manifest {name}')
            merged.write('\n' + '\n'.join(lines[1:]) + '\n')


def relink_images(dump, stage, scratch, relinker, runtime_bin, h2h, *, libc_free=False):
    env = dict(os.environ, PATH=f'{runtime_bin}{os.pathsep}{os.environ.get("PATH", "")}')
    stage = extended_path(stage)
    logs = stage / 'prepare.log'
    unwrap = RUNTIME / 'tools' / 'unwrap_self.py'
    trust = SERVER / 'prepare_guest.py'
    input_hashes = []

    def record_input(name, digest):
        detail = f'{name} SHA-256 {digest}'
        input_hashes.append(detail)
        with logs.open('ab') as log:
            log.write(f'[relink input] {detail}\n'.encode('ascii'))

    def relink_error(message):
        return ValueError(f'{message} (relink inputs {", ".join(input_hashes)})')

    def verify_input(name, path, expected, mismatch):
        digest = sha256(path)
        record_input(name, digest)
        if digest != expected:
            raise relink_error(mismatch)

    def run(name, *args):
        with logs.open('ab') as log:
            log.write(f'[{name}]\n'.encode('ascii'))
            log.flush()
            result = subprocess.run(args, cwd=scratch, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            lines = logs.read_text(encoding='utf-8', errors='replace').splitlines()
            detail = next((line for line in reversed(lines) if line.strip()), str(result.returncode))
            raise relink_error(f'{name} failed ({detail})')

    if libc_free:
        with logs.open('ab') as log:
            log.write(b'[libc mode] Runtime libc; dump libc is not linked.\n')
    record_input('eboot.bin', EBOOT_SHA256)
    if not libc_free:
        record_input(f'{DUMP_LIBC} (dump)', sha256(dump / DUMP_LIBC))
    run('unwrap executable', sys.executable, '-I', extended_path(unwrap), extended_path(dump / 'eboot.bin'),
        'input.elf')
    verify_input('input.elf (unwrapped eboot.bin)', scratch / 'input.elf', UNWRAPPED_EBOOT_SHA256,
                 f'unwrapped eboot.bin differs from the supported {TITLE} {VERSION} executable')
    relink = (relinker, '--windows', '--registry')
    install = (sys.executable, '-I', extended_path(trust))
    if libc_free:
        relink += ('--skip-sce-module',)
        install += ('--libc-free',)
    else:
        (scratch / 'sce_module').mkdir()
        run('unwrap libc', sys.executable, '-I', extended_path(unwrap), extended_path(dump / DUMP_LIBC), DUMP_LIBC)
        verify_input(
            f'{DUMP_LIBC} (unwrapped)', scratch / DUMP_LIBC, UNWRAPPED_LIBC_SHA256,
            f"your dump's {DUMP_LIBC} differs from the supported dump after unwrapping. "
            f"Re-extract {TITLE} {VERSION} from your own copy",
        )
    # Native helpers run in temporary storage with short paths. Copy their
    # outputs into the install using Python's extended-length paths.
    images = Path('images')
    (scratch / images).mkdir()
    ca = Path('ca.pem')
    shutil.copyfile(stage / 'certs' / ca, scratch / ca)
    base = images / BASE_IMAGES[0]
    run('relink plain executable', *relink, 'input.elf', base)

    online_plain = images / 'online-plain.exe'
    patched = [(ONLINE_PATCHES, online_plain)]
    if h2h:
        patched.extend(((DIRECT_PATCHES, images / H2H_IMAGES[0]), (MENU_PATCHES, images / 'menu-plain.exe')))
    for names, file in patched:
        manifest = scratch / f'{file.stem}.toml'
        combine_manifests(names, manifest, scratch / 'input.elf')
        run(f'relink {file.stem}', *relink, '--patches', manifest.name, 'input.elf', file)

    run('install local CA', *install, '--online-cache-budget', online_plain, images / BASE_IMAGES[1], ca)
    intermediate = [online_plain]
    if h2h:
        menu_plain = images / 'menu-plain.exe'
        run('install local CA for menu match', *install, menu_plain, images / H2H_IMAGES[1], ca)
        intermediate.append(menu_plain)
    for image in intermediate:
        (scratch / image).unlink()
        for sidecar in (scratch / images).glob(f'{image.stem}.*.json'):
            sidecar.unlink()
    shutil.copytree(scratch / images, stage, dirs_exist_ok=True, copy_function=shutil.copyfile)


def render_height_name(image, height):
    return image.removesuffix('.exe') + f'-{height}.exe'


def prepared_render_height(inputs):
    return 1080 if inputs.get('render_1080p') else inputs.get('render_height', 0)


def render_table_bytes(height):
    return struct.pack('<II', *RENDER_SIZES[height]) * 9


def stage_render_height(folder, image, height):
    name = render_height_name(image, height)
    with (folder / image).open('rb') as source:
        source.seek(RESOLUTION_TABLE_OFFSET)
        if source.read(len(RESOLUTION_TABLE)) != RESOLUTION_TABLE:
            raise ValueError(f'unexpected resolution table in {image}')
        source.seek(0)
        with (folder / name).open('xb') as output:
            shutil.copyfileobj(source, output)
            output.seek(RESOLUTION_TABLE_OFFSET)
            output.write(render_table_bytes(height))
    return name


def stage_peer(dump, stage, files, images, *, libc_free=False):
    peer = stage / 'peer'
    stage_assets(dump, peer)
    relatives = (*images, 'ssl/cert.pem')
    if not libc_free:
        relatives += (GUEST_LIBC,)
    for relative in relatives:
        target = peer / relative
        target.parent.mkdir(exist_ok=True)
        os.link(stage / relative, target)
    (peer / 'libs').mkdir()
    for name in files:
        os.link(stage / 'libs' / name, peer / 'libs' / name)


def check_existing(output, inputs):
    try:
        state = json.loads((output / STAMP).read_text(encoding='utf-8'))
        recorded_inputs = state['inputs']
        if 'box_score_names' in inputs and 'box_score_names' not in recorded_inputs:
            recorded_inputs['box_score_names'] = False
        if recorded_inputs != inputs:
            raise ValueError('choose a new output folder for different preparation inputs')
        for name, digest in state['files'].items():
            file = output / name
            if (not file.is_file() or not file.resolve().is_relative_to(output) or sha256(file) != digest):
                raise ValueError(f'choose a new output folder because prepared file {name} differs or is missing')
        for name, target in state['junctions'].items():
            junction = output / name
            if not junction.is_junction() or junction.resolve() != Path(target):
                raise ValueError(f'choose a new output folder because prepared junction {name} differs or is missing')
    except (KeyError, TypeError, OSError, json.JSONDecodeError):
        raise ValueError('choose a new output folder because the existing setup manifest is invalid') from None


def read_problem(path):
    """Say why a game file cannot be read in full, or return None."""
    try:
        with path.open('rb') as source:
            size = os.fstat(source.fileno()).st_size
            count = 0
            while chunk := source.read(1024 * 1024):
                count += len(chunk)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'cannot be read'
    return None if size and count == size else 'cannot be read'


def missing_at_start(dump, junctions, start_size=None):
    """Find lost folders and problems with the file the game cannot start without. A junction can outlive its target."""
    problems = []
    for target in junctions:
        try:
            with os.scandir(extended_path(target)):
                pass
        except OSError:
            name = Path(target).relative_to(dump).as_posix() if Path(target).is_relative_to(dump) else str(target)
            problems.append((name, 'folder missing or cannot be opened'))
    if not problems:
        start = extended_path(dump / START_FILE)
        problem = read_problem(start)
        if not problem and start_size is not None and start.stat().st_size != start_size:
            problem = 'wrong size'
        if problem:
            problems.append((START_FILE, problem))
    return problems


def listed_game_files(file_list):
    """Read the game's own list of paths and sizes, leaving out files that may differ."""
    fields = file_list.read_bytes().split(b'\0')
    # NUL-separated: the record count, one more number, then a path and a decimal size for each file.
    records = list(zip(fields[2::2], fields[3::2]))
    if not fields[0].isdigit() or len(records) != int(fields[0]) or not all(size.isdigit() for _, size in records):
        raise ValueError('the game file list is not in the expected format')
    # Modules and title metadata differ between dump tools, and Prepare checks the ones that matter.
    return [(name, int(size)) for raw, size in records if '/' in (name := raw.lstrip(b'\r\n').decode('utf-8'))
            and not name.startswith(('sce_sys/', 'sce_module/')) and not name.upper().endswith('.PRX')]


def game_folder_state(dump, files):
    """Identify the folders by change time: Windows updates it when a file is added, removed or renamed."""
    state = hashlib.sha256(f'{dump}\n{len(files)}\n'.encode('utf-8'))
    for folder in sorted({name.rpartition('/')[0] for name, _ in files}):
        try:
            changed = extended_path(dump / folder).stat().st_mtime_ns
        except OSError:
            changed = None
        state.update(f'{folder} {changed}\n'.encode('utf-8'))
    return state.hexdigest()


def damaged_game_files(dump, files, *, read_shaders=True):
    """Compare the folder with the listed names and sizes, and optionally read the compiled shaders."""
    found, problems = {}, []

    def scan(folder):
        if folder not in found:
            found[folder] = {}
            with suppress(OSError), os.scandir(extended_path(dump / folder)) as entries:
                found[folder] = {entry.name.upper(): entry for entry in entries}
        return found[folder]

    for name, size in files:
        folder, _, file = name.rpartition('/')
        entry = scan(folder).get(file.upper())
        if entry is None:
            problems.append((name, 'missing'))
            continue
        try:
            actual = entry.stat().st_size
        except OSError:
            problems.append((name, 'cannot be read'))
            continue
        if actual != size:
            problems.append((name, 'wrong size'))
        elif (read_shaders and name.startswith('PS5/SHADERS/') and name.endswith('.FXBPS5')
              and (problem := read_problem(Path(entry.path)))):
            problems.append((name, problem))
    return problems


def box_score_supported(library):
    library = extended_path(library)
    return library.is_file() and BOX_SCORE_HOOK in library.read_bytes()


def preparation_inputs(dump, build, runtime_bin, h2h, *, render_1080p, box_score_names, libc_free, render_height=0):
    if render_height not in (0, 720, 900) or (render_height and render_1080p):
        raise ValueError('choose one supported render height')
    automatic_fallback = not libc_free
    libc_free, metadata = verified_dump_inputs(dump, libc_free=libc_free)
    automatic_fallback = automatic_fallback and libc_free
    if automatic_fallback:
        print(f'Using runtime libc because {DUMP_LIBC} differs.')
    for line in metadata_acceptances(metadata):
        print(line)
    lib_dir = RUNTIME / 'libs' if PACKAGED else build / 'core' / 'libs' / 'libs'
    files = runtime_files(lib_dir, runtime_bin)
    relinker = RUNTIME / 'relinker.exe' if PACKAGED else build / 'core' / 'relinker' / 'relinker.exe'
    if not extended_path(relinker).is_file():
        raise ValueError(f'build the relinker target in {build} first')
    patch_names = ONLINE_PATCHES + (MENU_PATCHES if h2h else ())
    inputs = {
        'dump': str(plain_path(dump)), 'title': TITLE, 'version': VERSION, 'eboot_sha256': EBOOT_SHA256,
        'relinker_sha256': sha256(relinker), 'h2h': h2h,
        'overlay_sha256': sha256(SERVER / 'servers_local.xml'),
        'patches': {manifest_path(name).name: sha256(manifest_path(name)) for name in patch_names},
        'runtime': {name: sha256(path) for name, path in sorted(files.items())},
    }
    if packaged_pipeline(inputs) is not None:
        inputs['pipeline_sha256'] = PIPELINE_SHA256
    if render_1080p:
        inputs['render_1080p'] = True
    elif render_height:
        inputs['render_height'] = render_height
    if libc_free:
        inputs['libc_free'] = True
    if metadata:
        inputs['dump_metadata'] = metadata
    if box_score_names and not box_score_supported(files['libSceNet.prx']):
        raise ValueError('build the runtime with Show 26 box-score name support first, or use --no-box-score-names')
    inputs['box_score_names'] = box_score_names
    return inputs, files, relinker


def prepare(dump, requested, build, runtime_bin, openssl, h2h, *, render_1080p=False, box_score_names=True,
            package_version=None, transfer=None, fetch_art=None, libc_free=False, render_height=0):
    dump = dump.resolve()
    build = build.resolve()
    runtime_bin = runtime_bin.resolve()
    output = requested if transfer is not None else output_path(dump, requested)
    inputs, files, relinker = preparation_inputs(
        dump, build, runtime_bin, h2h, render_1080p=render_1080p, box_score_names=box_score_names,
        libc_free=libc_free, render_height=render_height,
    )
    libc_free = inputs.get('libc_free', False)
    if package_version is not None:
        inputs['package_version'] = package_version
    if transfer is not None:
        from carry26 import empty_destination, file_signature, pin_directory

        empty_destination(output)
    elif output.exists() and (not output.is_dir() or any(output.iterdir())):
        check_existing(output, inputs)
        print(f'Already prepared and verified: {output}')
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f'.{output.name}-', dir=output.parent))
    peer_images = H2H_IMAGES if h2h else ()
    images = BASE_IMAGES + peer_images
    stage_handle = ExitStack()
    stage_id = None
    try:
        record_metadata_acceptances(stage, inputs)
        if transfer is not None:
            stage_id = file_signature(pin_directory(stage_handle, stage))[:3]
            if transfer.source_package is not None:
                from carry_cards26 import carry_cache

                transfer.card_cache = carry_cache(transfer.source_package, ROOT, stage)
            if fetch_art is not None:
                fetch_cards(dump, stage, fetch_art)
            transfer.collect(stage)
            transfer.write_receipt(stage)
        with tempfile.TemporaryDirectory(prefix='show26-relink-') as temp:
            scratch = Path(temp)
            assets = stage_assets(dump, stage)
            (stage / 'libs').mkdir()
            for name, path in files.items():
                shutil.copyfile(path, stage / 'libs' / name)
            create_certificates(stage / 'certs', scratch, openssl)
            (stage / 'ssl').mkdir()
            shutil.copyfile(stage / 'certs' / 'ca.pem', stage / 'ssl' / 'cert.pem')
            relink_images(dump, stage, scratch, relinker, runtime_bin, h2h, libc_free=libc_free)
            height = prepared_render_height(inputs)
            if height:
                images += tuple(stage_render_height(stage, name, height) for name in images)
                peer_images += tuple(render_height_name(name, height) for name in peer_images)
            if h2h:
                stage_peer(dump, stage, files, peer_images, libc_free=libc_free)

        if 'pipeline_sha256' in inputs:
            for run in ((stage, stage / 'peer') if h2h else (stage,)):
                destination = extended_path(run / PIPELINE_ASSET)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(extended_path(ROOT / PIPELINE_MEMBER), destination)
                if sha256(destination) != inputs['pipeline_sha256']:
                    raise ValueError('pipeline manifest changed during setup')
            assets = (*assets, PIPELINE_ASSET)
        runtime_paths = [f'libs/{name}' for name in files]
        support = (*RUN_SUPPORT, *(name for name in assets if name not in RUN_SUPPORT))
        if not libc_free:
            support += (GUEST_LIBC,)
        tracked = [*images, *support, *(f'certs/{name}' for name in CERT_FILES), *runtime_paths]
        if h2h:
            tracked.extend(f'peer/{name}' for name in (*peer_images, *support, *runtime_paths))
        junctions = {}
        for run in ((stage, stage / 'peer') if h2h else (stage,)):
            app = run / 'app0'
            for folder in (*app.iterdir(), *(app / 'FRONTEND').iterdir()):
                if folder.is_junction():
                    junctions[folder.relative_to(stage).as_posix()] = str(folder.resolve())
        state = {'inputs': inputs, 'files': {name: sha256(stage / name) for name in tracked},
                 'junctions': junctions}
        (stage / STAMP).write_text(json.dumps(state, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        if transfer is not None:
            transfer.check_unchanged()
            empty = empty_destination(output)
        else:
            if not owned_stage(stage, output.parent) or output_path(dump, requested) != output:
                raise ValueError('staging or output location changed during setup')
            empty = output.is_dir()
        if empty:
            output.rmdir()
        stage_handle.close()
        stage.rename(output)
    finally:
        stage_handle.close()
        if transfer is not None and stage_id is not None:
            try:
                with ExitStack() as cleanup:
                    current = file_signature(pin_directory(cleanup, stage))[:3]
                if current == stage_id:
                    # Windows rmtree removes junctions themselves without visiting their targets.
                    shutil.rmtree(stage)
            except FileNotFoundError:
                pass  # Successful rename or the staging path is already gone.
        elif transfer is None and stage.exists() and owned_stage(stage, output.parent):
            shutil.rmtree(stage)
    mode = ' (runtime libc)' if libc_free else ''
    print(f'Prepared {TITLE} {VERSION}: {output}{mode}')


def selected_pictures(mapping, urls):
    return {row['uuid']: urls[row['uuid']] for row in mapping['rows'] if 'roster_player_id' in row}


def fetch_cards(dump, output, art, *, import_cache=None):
    from http.client import HTTPException
    from zipfile import BadZipFile

    sys.path.insert(0, str(SERVER))
    from card_import26 import CARD_ROOT, import_catalogue, write_mapping_report
    from card_art26 import ART_ROOT, MIN_FREE, FetchImage, catalogue_urls, collect

    if import_cache is None:
        card_root, art_root = CARD_ROOT, ART_ROOT
        for folder in (card_root, art_root, output / 'card-art'):
            if not folder.resolve().is_relative_to(ROOT):
                raise ValueError('card cache directories must stay inside the package folder')
    else:
        from carry26 import pin_path

        card_root, art_root = import_cache / 'cards', import_cache / 'card-art'
        with ExitStack() as handles:
            for folder in (card_root, art_root):
                pin_path(handles, folder, allow_absent=True)
    if art:
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            raise ValueError('Pillow is required for --fetch-card-art; check the installation') from None
    def progress(message):
        print(message, flush=True)

    try:
        catalogue = import_catalogue(card_root, report=progress)
        mapping = write_mapping_report(card_root, dump.resolve() / 'FRONTEND' / 'STATS')
        if art:
            if shutil.disk_usage(import_cache or ROOT).free < MIN_FREE:
                raise ValueError('card art setup requires at least 2 GiB free')
            urls = catalogue_urls(card_root)
            from carry_cards26 import refresh_textures, validate_webp

            selected = selected_pictures(mapping, urls)
            result = collect(art_root, selected, FetchImage(), report=progress, validate=validate_webp)
            totals = result['totals']
            if totals['failed'] or totals['pending']:
                raise ValueError(f'card art fetch stopped with {totals["failed"]} failed and '
                                 f'{totals["pending"]} pending; rerun to resume')
            if import_cache is None and selected:
                pictures = {uuid: result['files'][f'{uuid}.webp']['sha256'] for uuid in selected}
                refresh_textures(art_root, output / 'card-art', pictures, [TITLE, VERSION, EBOOT_SHA256])
        if import_cache is None:
            progress(f'import: done {catalogue["item_count"]} cards')
        return catalogue['item_count']
    except (HTTPException, BadZipFile, KeyError, subprocess.CalledProcessError) as error:
        raise ValueError(f'optional card setup failed: {error}') from None


def target_package_version(args):
    from carry26 import read_record, version_key

    if PACKAGED:
        package_version = read_record(ROOT / 'show26-package.json').get('version')
        version_key(package_version)
    else:
        package_version = args.package_version
        if package_version is not None:
            version_key(package_version)
    return package_version


def setup_run(args, *, package_version, transfer=None):
    openssl = None
    if not PACKAGED:
        executable = shutil.which(args.openssl or 'openssl')
        if executable is None and not getattr(args, 'verify_only', False):
            raise ValueError('install OpenSSL 3 for Windows or give the path to openssl.exe with --openssl')
        if executable is not None:
            openssl = str(Path(executable).resolve())
    fetch = args.fetch_cards or args.fetch_card_art
    build = getattr(args, 'build', BUILD).resolve()
    runtime_bin = getattr(args, 'runtime_bin', RUNTIME / 'libs').resolve()
    render_height = getattr(args, 'render_height', None)
    if getattr(args, 'import_cache', None) is not None:
        from install26 import Install

        install = Install(args.output, args.import_cache, args.dump.resolve())
        install.prepare(
            build, runtime_bin, openssl, package_version, h2h=args.h2h, render_1080p=args.render_1080p,
            render_height=render_height,
            box_score_names=args.box_score_names, libc_free=args.libc_free, verify=args.verify_only,
            transfer=transfer, fetch=args.fetch_card_art if fetch else None,
            cards_only=fetch and not args.update_in_place,
        )
        return
    prepare(args.dump, args.output, getattr(args, 'build', BUILD),
            getattr(args, 'runtime_bin', RUNTIME / 'libs'), openssl, bool(args.h2h),
            render_1080p=bool(args.render_1080p), box_score_names=args.box_score_names is not False,
            render_height=render_height or 0,
            package_version=package_version, transfer=transfer,
            libc_free=getattr(args, 'libc_free', False),
            fetch_art=args.fetch_card_art if transfer is not None and fetch else None)
    if fetch and transfer is None:
        fetch_cards(args.dump, args.output.resolve(), args.fetch_card_art)


def carry_run(args):
    from carry26 import (
        Refused, Transfer, absolute, empty_destination, pin_path, read_record, source_lock, source_version, version_key,
    )

    transfer = Transfer(Path(os.path.abspath(args.carry_from)), None, None, args.dump / 'FRONTEND' / 'STATS')
    sys.path.insert(0, str(SERVER))
    try:
        managed = getattr(args, 'import_cache', None) is not None
        dump = args.dump.resolve()
        transfer.roster_source = dump / 'FRONTEND' / 'STATS'
        transfer.to_version = target_package_version(args)
        if transfer.to_version is None:
            raise Refused('give the target --package-version when preparing from a source checkout')
        source = absolute(args.carry_from)
        output = absolute(args.output)
        if source.is_relative_to(dump) or dump.is_relative_to(source):
            raise Refused('choose a source run outside the dump and its parents')
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise Refused('source and destination runs must be separate')
        if output.is_relative_to(dump) or dump.is_relative_to(output):
            raise Refused('choose an output folder outside the dump and its parents')
        if PACKAGED and not managed and (not output.is_relative_to(ROOT) or output == ROOT):
            raise Refused('choose a run directory inside the extracted package folder')
        with ExitStack() as handles:
            pin_path(handles, source)
            transfer.source = absolute(source.resolve(strict=True))
            if transfer.source.is_relative_to(dump) or dump.is_relative_to(transfer.source):
                raise Refused('choose a source run outside the dump and its parents')
            transfer.from_version, transfer.source_package = source_version(
                transfer.source, title=TITLE, title_version=VERSION, eboot=EBOOT_SHA256,
            )
            if managed:
                from install26 import Install

                install = Install(output, args.import_cache, dump)
                package = absolute(args.legacy_package)
                if any(install.root.is_relative_to(path) or path.is_relative_to(install.root)
                       or install.cache.is_relative_to(path) or path.is_relative_to(install.cache)
                       for path in (transfer.source, package)):
                    raise Refused('legacy package and run must be outside the persistent install and import cache')
                if package.is_relative_to(dump) or dump.is_relative_to(package):
                    raise Refused('legacy package must be separate from the dump')
                pin_path(handles, package)
                manifest = read_record(package / 'show26-package.json')
                if type(manifest.get('format')) is not int or manifest.get('format') != 1:
                    raise Refused('invalid legacy package manifest format')
                if (manifest.get('version') != transfer.from_version
                        or transfer.source_package is not None and package != transfer.source_package):
                    raise Refused('legacy package does not match the source run')
                transfer.source_package = package
            if version_key(transfer.from_version) > version_key(transfer.to_version):
                raise Refused('source package version is newer than the target')
            transfer.transient_lock = handles.enter_context(source_lock(transfer.source, check=args.carry_check))
            with ExitStack() as destination:
                with ExitStack() as leaf:
                    existing = pin_path(leaf, output, allow_absent=True)
                    present = existing == output
                    output = absolute(existing.resolve(strict=True) / output.relative_to(existing))
                    if any(output.is_relative_to(path) or path.is_relative_to(output)
                           for path in (transfer.source, dump)):
                        raise Refused('destination resolves to the source run, dump or an ancestor')
                    if args.carry_check and managed and os.path.lexists(install.pending):
                        raise Refused('an interrupted migration needs recovery by Prepare')
                    if present and (not managed or args.carry_check):
                        empty_destination(output)
                    pin_path(destination, output.parent, allow_absent=True)
                if args.carry_check:
                    _, metadata = verified_dump_inputs(dump, libc_free=getattr(args, 'libc_free', False))
                    for line in metadata_acceptances(metadata):
                        print(line)
                    if managed:
                        from carry_cards26 import CONTENT, ITEMS_FILE, verified_catalogue_path

                        pin_path(handles, install.cache, allow_absent=True)
                        install.check_legacy_cache(transfer)
                        cards = install.cache / 'cards'
                        transfer.imported_path = (
                            verified_catalogue_path(package / CONTENT / 'cards', handles, optional=True)
                            or verified_catalogue_path(cards, handles)
                            or cards / ITEMS_FILE
                        )
                    transfer.collect()
                    transfer.check_unchanged()
                    transfer.receipt_payload()
                else:
                    pin_path(destination, output.parent, create=True)
                    args.output = output
                    setup_run(args, package_version=transfer.to_version, transfer=transfer)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if not args.carry_check:
            raise
        if isinstance(error, DumpMismatch):
            print(error.details, file=sys.stderr)
        print(json.dumps(transfer.receipt(str(error))))
        return 1
    finally:
        sys.path.remove(str(SERVER))
    if args.carry_check:
        print(json.dumps(transfer.receipt()))
    return 0


def main():
    if sys.argv[1:2] == [DIAGNOSTIC_FLAG]:
        return diagnose_dump_command(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.epilog = f'Read-only diagnostic: prepare26.py {DIAGNOSTIC_FLAG} <app0> [--libc-free]'
    parser.add_argument('dump', type=Path, help='path to the extracted app0 directory')
    parser.add_argument('output', type=Path, nargs='?', default=DEFAULT_RUN,
                        help=f'new or previously prepared run directory (default {DEFAULT_RUN.relative_to(ROOT)})')
    parser.add_argument('--h2h', action=argparse.BooleanOptionalAction, help='also prepare the direct and menu-match variants')
    render = parser.add_mutually_exclusive_group()
    render.add_argument('--render-1080p', action=argparse.BooleanOptionalAction,
                        help='also prepare images that use the 1080p render table')
    render.add_argument('--render-height', type=int, choices=(0, 720, 900),
                        help='also prepare a lower render table (0 clears the managed render option)')
    parser.add_argument('--box-score-names', action=argparse.BooleanOptionalAction,
                        help='use matchup names in DD box scores and line scores (on for new runs)')
    parser.add_argument('--carry-check', action='store_true', help='check carry-over without writing files')
    parser.add_argument('--libc-free', action=argparse.BooleanOptionalAction,
                        help='force runtime libc (also selected for differing libc.prx with compatible metadata)')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--update-in-place', action='store_true', help='prepare or refresh a persistent install')
    action.add_argument('--verify-only', action='store_true', help='verify the persistent install without writing')
    action.add_argument('--carry-from', type=Path, help='copy progress from a stopped, compatible Show 26 run')
    parser.add_argument('--legacy-package', type=Path, help='extracted package that owns the source run and card cache')
    parser.add_argument('--import-cache', type=Path, help='persistent directory for catalogue, pictures and textures')
    if not PACKAGED:
        parser.add_argument('--build', type=Path, default=BUILD)
        parser.add_argument('--runtime-bin', type=Path, default=WINLIBS, help='WinLibs bin directory')
        parser.add_argument('--openssl', help='path to openssl.exe when it is outside PATH')
        parser.add_argument('--package-version', help='target release version for a source-checkout run')
    catalogue = parser.add_mutually_exclusive_group()
    catalogue.add_argument('--fetch-cards', action='store_true', help='fetch the public card list')
    catalogue.add_argument('--fetch-card-art', action='store_true', help='fetch the public card list and art')
    catalogue.add_argument('--verify-cards', action='store_true', help='check local card files offline')
    catalogue.add_argument('--check-new-cards', action='store_true', help='compare public card count and series')
    args = parser.parse_args()
    if args.verify_cards or args.check_new_cards:
        if args.update_in_place or args.verify_only or args.carry_from or args.carry_check or args.legacy_package:
            parser.error('run card checks separately from installation and carry-over')
        sys.path.insert(0, str(SERVER))
        from card_checks26 import check_cards

        return check_cards(args)
    fetch = args.fetch_cards or args.fetch_card_art
    if (args.update_in_place or args.verify_only or args.legacy_package) and args.import_cache is None:
        parser.error('persistent install commands require --import-cache')
    if args.legacy_package and args.carry_from is None:
        parser.error('--legacy-package requires --carry-from')
    if args.import_cache is not None and args.carry_from is not None and args.legacy_package is None:
        parser.error('persistent migration requires --legacy-package')
    if args.import_cache is not None and not (args.update_in_place or args.verify_only or args.carry_from or fetch):
        parser.error('choose a persistent install action with --import-cache')
    if fetch and (args.verify_only or args.import_cache is not None and args.carry_from):
        parser.error('verification and persistent migration are offline')
    if args.carry_check and args.carry_from is None:
        parser.error('--carry-check requires --carry-from')
    if args.carry_check and (args.fetch_cards or args.fetch_card_art):
        parser.error('--carry-check cannot fetch optional content')
    try:
        if sys.platform != 'win32':
            raise ValueError('this setup requires Windows')
        # A preflight must leave neither run nor package bytecode behind.
        if args.carry_from is not None:
            sys.dont_write_bytecode = True
            return carry_run(args)
        setup_run(args, package_version=target_package_version(args))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if isinstance(error, DumpMismatch):
            print(error.details, file=sys.stderr)
        parser.exit(1, f'Prepare failed: {error}\n')


if __name__ == '__main__':
    sys.exit(main())
