"""Write and assemble Show 26 schema-2 release sets."""

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
import zlib

from set26 import set_record
from notices26 import INSTALLED, check_installed, check_release


ROLES = ('runtime', 'server', 'tools', 'python', 'content')
# Every launcher up to 1.9.16-beta.7 takes a set.json for damaged when this is anything else (show26_sets.cpp, parse), and then no player on the
# channel gets this or any other update. It can't be used to ask for a newer launcher.
MIN_LAUNCHER = '1.4.0'
SET_NAME = 'set.json'
DESCRIPTOR = 'show26-package.json'
SUMS = 'SHA256SUMS.txt'
PYTHON_EXE = 'python/python.exe'
PREPARE = 'tools/prepare26.py'
PLAY = 'tools/play26.py'
CERTGEN = {name: f'runtime/tools/{name}.exe' for name in ('gen_key', 'cert_write')}
RUNTIME_HELPERS = {*CERTGEN.values(), *(f'runtime/tools/{name}.py' for name in ('launch', 'pad_input', 'unwrap_self'))}
REQUIRED = {*INSTALLED, PYTHON_EXE, PREPARE, PLAY, *CERTGEN.values(), 'runtime/relinker.exe', 'server/olserver.py'}

MIB = 1024 * 1024
GIB = 1024 * MIB
MAX_MANIFEST = 64 * 1024
MAX_INVENTORY = 2 * MIB
MAX_ZIP = 8 * GIB
MAX_ENTRIES = 32768
MAX_MEMBER = 4 * GIB
MAX_EXPANDED = 16 * GIB
CORE = r'(?:0|[1-9][0-9]{0,8})'
VERSION = re.compile(rf'{CORE}\.{CORE}\.{CORE}(?:-[a-z0-9-]+(?:\.[a-z0-9-]+)*)?')
COMPONENT = re.compile(r'[A-Za-z0-9_.+ -]{1,255}')
DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
DIST_INFO = re.compile(r'pillow-[0-9]+(?:\.[0-9]+)*\.dist-info')
HASH = re.compile(r'[0-9a-f]{64}')


def json_bytes(data):
    return (json.dumps(data, indent=2, sort_keys=True) + '\n').encode('utf-8')


def package_descriptor(version):
    return json_bytes({
        'format': 1, 'carry_over': 1, 'version': version,
        'python': PYTHON_EXE, 'prepare': PREPARE, 'play': PLAY, 'sums': SUMS,
        'tools': {'certgen': CERTGEN},
    })


def version_key(version):
    if not isinstance(version, str) or len(version) > 48 or not VERSION.fullmatch(version):
        raise ValueError('invalid Show 26 version')
    core, dash, suffix = version.partition('-')
    identifiers = []
    if dash:
        for identifier in suffix.split('.'):
            if identifier.isdecimal():
                if identifier.startswith('0') and len(identifier) > 1:
                    raise ValueError('invalid numeric prerelease identifier in Show 26 version')
                identifiers.append((0, int(identifier)))
            else:
                identifiers.append((1, identifier))
    return tuple(map(int, core.split('.'))), not dash, tuple(identifiers)


def validate_version_channel(version, channel):
    key = version_key(version)
    if channel not in ('stable', 'beta') or (not key[1] and channel != 'beta'):
        raise ValueError('Show 26 set version and channel disagree')
    return key


def part_name(role, version):
    return f'show26-{role}-{version}.zip'


def unique_fields(items):
    fields = {}
    for key, value in items:
        if key in fields:
            raise ValueError(f'duplicate set.json key: {key}')
        fields[key] = value
    return fields


def validate_set(record):
    if (not isinstance(record, dict) or set(record) != {'schema', 'game', 'version', 'channel', 'min_launcher', 'parts'}
            or type(record['schema']) is not int or record['schema'] != 2 or record['game'] != 'show26'
            or record['min_launcher'] != MIN_LAUNCHER):
        raise ValueError('expected a Show 26 schema-2 set for launcher 1.4.0')
    version = validate_version_channel(record['version'], record['channel'])
    rows = record['parts']
    if not isinstance(rows, list) or len(rows) not in (4, 5):
        raise ValueError('expected four required parts and optional content')
    for role, row in zip(ROLES, rows):
        if (not isinstance(row, dict) or set(row) != {'part', 'version', 'name', 'size', 'sha256'}
                or row['part'] != role):
            raise ValueError(f'invalid {role} part row')
        if version_key(row['version']) > version:
            raise ValueError(f'{role} part version is newer than its set')
        if row['name'] != part_name(role, row['version']):
            raise ValueError(f'invalid {role} part asset name')
        if type(row['size']) is not int or not 0 < row['size'] <= MAX_ZIP:
            raise ValueError(f'invalid {role} part size')
        if not isinstance(row['sha256'], str) or not HASH.fullmatch(row['sha256']):
            raise ValueError(f'invalid {role} part SHA-256')


def path_components(name):
    components = name.split('/')
    for segment in components:
        if (not COMPONENT.fullmatch(segment) or segment.startswith(' ') or segment.endswith(('.', ' '))
                or DEVICE.fullmatch(segment.split('.', 1)[0].rstrip(' '))):
            raise ValueError(f'unsafe package path: {name!r}')
    return components


def file_role(name, components):
    root, depth = components[0], len(components)
    if (name == 'runtime/relinker.exe'
            or (depth == 3 and name.startswith('runtime/libs/') and name.endswith(('.prx', '.dll')))
            or (depth >= 3 and components[:2] in (
                ['licenses', 'runtime'], ['licenses', 'ffmpeg'], ['licenses', 'toolchain']))):
        return 'runtime'
    if depth == 2 and root == 'server' and name.endswith(('.py', '.csv', '.xml')):
        return 'server'
    if (name in RUNTIME_HELPERS or name in ('README.md', 'licenses/MIT.txt')
            or (depth == 2 and root == 'tools' and name.endswith('.py'))
            or (depth == 2 and root == 'patches' and name.endswith('.json'))):
        return 'tools'
    if ((depth == 2 and root == 'python')
            or (depth >= 3 and root == 'python-packages'
                and (components[1] in ('PIL', 'pillow.libs') or DIST_INFO.fullmatch(components[1])))):
        return 'python'
    if depth >= 3 and components[:2] == ['content', 'PPSA30630']:
        return 'content'
    return None


def register_path(components, seen):
    for length in range(1, len(components) + 1):
        prefix = '/'.join(components[:length])
        key = prefix.lower()
        is_file = length == len(components)
        previous = seen.get(key)
        if previous is not None and (is_file or previous != (prefix, False)):
            raise ValueError(f'package path collision: {prefix!r} and {previous[0]!r}')
        seen[key] = prefix, is_file


def require_files(names):
    if missing := REQUIRED.difference(names):
        raise ValueError(f'missing required files: {", ".join(sorted(missing))}')


def inventory_bytes(sums):
    inventory = ''.join(f'{sums[name]}  {name}\n' for name in sorted(sums)).encode('utf-8')
    if len(inventory) > MAX_INVENTORY:
        raise ValueError('package inventory exceeds 2 MiB')
    return inventory


def zip_info(name):
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = ZIP_STORED if name.endswith(('.tar.gz', '.zip')) else ZIP_DEFLATED
    return info


def copy_and_hash(source, target):
    digest = hashlib.sha256()
    while block := source.read(MIB):
        digest.update(block)
        target.write(block)
    return digest.hexdigest()


def write_zip(output, members, *, with_inventory=False):
    sums = {}
    with ZipFile(output, 'w') as archive:
        for name, item in sorted(members.items()):
            info = zip_info(name)
            info.file_size = item.stat().st_size if isinstance(item, Path) else len(item)
            opener = item.open('rb') if isinstance(item, Path) else io.BytesIO(item)
            with opener as source, archive.open(info, 'w') as member:
                sums[name] = copy_and_hash(source, member)
        if with_inventory:
            archive.writestr(zip_info(SUMS), inventory_bytes(sums))


def plain_directory(path):
    for parent in reversed((path, *path.parents)):
        attrs = parent.lstat()
        if not stat.S_ISDIR(attrs.st_mode) or getattr(attrs, 'st_file_attributes', 0) & 0x400:
            raise ValueError(f'expected an ordinary directory: {parent}')


@contextmanager
def open_plain_file(path):
    attrs = path.lstat()
    if (not stat.S_ISREG(attrs.st_mode) or attrs.st_nlink != 1
            or getattr(attrs, 'st_file_attributes', 0) & 0x400):
        raise ValueError(f'expected a regular file without links: {path}')
    with path.open('rb') as source:
        yield source


def read_set(path):
    path = path.absolute()
    plain_directory(path.parent)
    with open_plain_file(path) as source:
        data = source.read(MAX_MANIFEST + 1)
    if not data or len(data) > MAX_MANIFEST:
        raise ValueError('empty or oversized set.json')
    record = json.loads(data.decode('utf-8'), object_pairs_hook=unique_fields)
    validate_set(record)
    return record, data


def require_absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise FileExistsError(f'output already exists: {path}')


@contextmanager
def staged_tree(output):
    output = output.absolute()
    plain_directory(output.parent)
    require_absent(output)
    with tempfile.TemporaryDirectory(prefix='.show26-stage-', dir=output.parent) as scratch:
        stage = Path(scratch) / 'package'
        stage.mkdir()
        yield stage
        require_absent(output)
        stage.rename(output)


def split_members(members):
    parts = {role: {} for role in ROLES}
    source = {}
    seen = {}
    for name, item in members.items():
        if name == DESCRIPTOR:
            continue
        components = path_components(name)
        register_path(components, seen)
        if len(components) >= 2 and components[0] == 'source':
            source[name] = item
            continue
        role = file_role(name, components)
        if role is None:
            raise ValueError(f'no part allowlist permits {name!r}')
        parts[role][name] = item
    require_files(members)
    if not source:
        raise ValueError('release is missing matching source')
    return parts, source


def validate_lengths(role, sizes):
    if not sizes or len(sizes) > MAX_ENTRIES or max(sizes) > MAX_MEMBER or sum(sizes) > MAX_EXPANDED:
        raise ValueError(f'{role} part ZIP has an invalid entry count or expanded size')


def write_release(output, members, version, channel, *, previous=None):
    version_order = validate_version_channel(version, channel)
    prior = {}
    if previous is not None:
        record, _ = read_set(previous)
        if version_key(record['version']) >= version_order:
            raise ValueError('previous set must be older than the new release')
        prior = {row['part']: row for row in record['parts']}
    parts, source = split_members(members)
    with staged_tree(output) as stage:
        rows = []
        for role, files in parts.items():
            if not files:
                continue
            validate_lengths(role, [item.stat().st_size if isinstance(item, Path) else len(item)
                                    for item in files.values()])
            asset = stage / part_name(role, version)
            write_zip(asset, files)
            with asset.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            size = asset.stat().st_size
            before = prior.get(role)
            if before and before['sha256'] == digest and before['size'] == size:
                asset.rename(stage / before['name'])
                rows.append(before)
            else:
                rows.append({'part': role, 'version': version, 'name': asset.name, 'size': size, 'sha256': digest})
        index = {'schema': 2, 'game': 'show26', 'version': version, 'channel': channel,
                 'min_launcher': MIN_LAUNCHER, 'parts': rows}
        validate_set(index)
        write_zip(stage / f'show26-source-{version}.zip', source, with_inventory=True)
        legacy = stage / f'show26-pc-{version}.zip'
        write_zip(legacy, {**members, DESCRIPTOR: package_descriptor(version)}, with_inventory=True)
        (stage / 'show26-set.json').write_bytes(json_bytes(set_record(legacy, channel)))
        (stage / SET_NAME).write_bytes(json_bytes(index))
        check_release(stage)
    return index


def regular_zip_entry(info):
    # ZIP64 metadata carries only larger sizes and offsets. Other extras
    # are outside this format, including ones that describe links.
    extra = info.extra
    zip64_only = (len(extra) in (12, 20, 28) and struct.unpack_from('<HH', extra) == (1, len(extra) - 4))
    return (info.orig_filename == info.filename and not info.is_dir()
            and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
            and not (info.external_attr & 0x458)  # DOS volume, directory, device and reparse bits
            and not (info.flag_bits & 1) and info.compress_type in (ZIP_STORED, ZIP_DEFLATED)
            and (not extra or zip64_only))


def extract_part(path, row, stage, seen, sums):
    role = row['part']
    with open_plain_file(path) as source:
        source.seek(0, io.SEEK_END)
        if source.tell() != row['size']:
            raise ValueError(f'{role} part size does not match set.json')
        source.seek(0)
        if hashlib.file_digest(source, 'sha256').hexdigest() != row['sha256']:
            raise ValueError(f'{role} part SHA-256 does not match set.json')
        try:
            with ZipFile(source) as archive:
                entries = archive.infolist()
                validate_lengths(role, [info.file_size for info in entries])
                for info in entries:
                    name = info.filename
                    if not regular_zip_entry(info):
                        raise ValueError(f'{role} part ZIP member is not a supported regular file: {name!r}')
                    components = path_components(name)
                    if file_role(name, components) != role:
                        raise ValueError(f'{role} part allowlist forbids {name!r}')
                    register_path(components, seen)
                    destination = stage.joinpath(*components)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as member, destination.open('xb') as target:
                        sums[name] = copy_and_hash(member, target)
                        if target.tell() != info.file_size:
                            raise ValueError(f'{role} part ZIP member size differs: {name!r}')
        except (BadZipFile, NotImplementedError, EOFError, RuntimeError, zlib.error) as error:
            raise ValueError(f'invalid {role} part ZIP: {error}') from error


def assemble(index, output):
    index = index.absolute()
    record, raw = read_set(index)
    with staged_tree(output) as stage:
        sums, seen = {}, {}
        for row in record['parts']:
            extract_part(index.parent / row['name'], row, stage, seen, sums)
        require_files(sums)
        check_installed(lambda name: (stage / name).read_bytes(), record["version"])
        descriptor = package_descriptor(record['version'])
        (stage / DESCRIPTOR).write_bytes(descriptor)
        sums[DESCRIPTOR] = hashlib.sha256(descriptor).hexdigest()
        (stage / SUMS).write_bytes(inventory_bytes(sums))
        (stage / SET_NAME).write_bytes(raw)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    command = subcommands.add_parser('assemble', help='verify and assemble into a new package directory')
    command.add_argument('index', type=Path, help='schema-2 set.json beside its part ZIPs')
    command.add_argument('output', type=Path, help='new package directory')
    check = subcommands.add_parser('check', help='check all release ZIPs against the notice manifest')
    check.add_argument('folder', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'check':
            print('Verified ZIP payload counts', check_release(args.folder))
            return
        record = assemble(args.index, args.output)
    except (OSError, ValueError, BadZipFile, RecursionError) as error:
        parser.exit(1, f'Assembly failed: {error}\n')
    print(f'Assembled Show 26 {record["version"]} at {args.output.absolute()}')


if __name__ == '__main__':
    main()
