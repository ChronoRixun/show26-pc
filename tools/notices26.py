"""Release licence inventory shared by the packager and multipart verifier."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

MANIFEST = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
RUNTIME = 'licenses/runtime/'
REQUIRED = {role: set(MANIFEST[role]) for role in ('server', 'tools', 'python', 'source')}
REQUIRED['runtime'] = set(MANIFEST['runtime_extra']) | {RUNTIME + name for name in MANIFEST['runtime_git']}
REQUIRED['content'] = set()  # Optional game content has no executable payload.
INSTALLED = set().union(*(paths for role, paths in REQUIRED.items() if role != 'source'))
# The original repositories contain three empty placeholders.
EMPTY = {RUNTIME + '3rdparty/' + name for name in
         ('nghttp2/third-party/urlparse/AUTHORS', 'pixman/AUTHORS', 'zstd/build/LICENSE')}


def server_notice(mit):
    return b'<license><![CDATA[\n' + mit + b'\n]]></license>\n'


def source_link(version):
    return f'Corresponding source on this release: `show26-source-{version}.zip`'.encode()


def tools_terms(read):
    terms = b'\n## Runtime scripts and certificate tools\n\n'
    terms += b'launch.py is MIT. pad_input.py and unwrap_self.py are GPLv2.\n'
    terms += b'gen_key.exe and cert_write.exe use Mbed TLS. Copyright The Mbed TLS Contributors.\n'
    for name in MANIFEST['tools_readme']:
        terms += b'\n### ' + name.encode() + b'\n\n```text\n' + read(RUNTIME + name) + b'\n```\n'
    return terms


def check_installed(read, version):
    mit = read('licenses/MIT.txt')
    if b'Permission is hereby granted' not in mit or read('server/LICENSE.xml') != server_notice(mit):
        raise ValueError('server MIT notice missing or inconsistent')
    readme = read('README.md')
    if source_link(version) not in readme.splitlines():
        raise ValueError('missing matching source asset reference in tools README')
    if not readme.endswith(tools_terms(read)):
        raise ValueError('tools README lacks matching GPLv2 or Mbed TLS notices')


def check_zip(path, required, version=None):
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        if len(names) != len(archive.infolist()):
            raise ValueError(f'duplicate member in {path.name}')
        if missing := required - names:
            raise ValueError(f'{path.name} missing required files: {sorted(missing)}')
        for name in required - EMPTY:
            if not archive.getinfo(name).file_size:
                raise ValueError(f'{path.name} empty required file: {name}')
        if version:
            check_installed(archive.read, version)
        return names


def digests(path, names):
    with ZipFile(path) as archive:
        result = {}
        for name in names:
            with archive.open(name) as member:
                result[name] = hashlib.file_digest(member, 'sha256').hexdigest()
        return result


def check_release(folder):
    from parts26 import DESCRIPTOR, SUMS, read_set
    from set26 import set_record

    index, _ = read_set(folder / 'set.json')
    version = index['version']
    full = folder / f'show26-pc-{version}.zip'
    source = folder / f'show26-source-{version}.zip'
    if not source.is_file():
        raise ValueError(f'missing matching source asset {source.name}')
    if json.loads((folder / 'show26-set.json').read_bytes()) != set_record(full, index['channel']):
        raise ValueError('full ZIP differs from show26-set.json')
    names = check_zip(full, INSTALLED | REQUIRED['source'] | {DESCRIPTOR, SUMS}, version)
    source_names = check_zip(source, REQUIRED['source'] | {SUMS}) - {SUMS}
    if any(not name.startswith('source/') for name in source_names):
        raise ValueError('unexpected member in source ZIP')
    combined = digests(source, source_names)
    counts = {'source': len(source_names)}
    for row in index['parts']:
        role = row['part']
        path = folder / row['name']
        with path.open('rb') as stream:
            if path.stat().st_size != row['size'] or hashlib.file_digest(stream, 'sha256').hexdigest() != row['sha256']:
                raise ValueError(f'{role} ZIP differs from set.json')
        entries = check_zip(path, REQUIRED[role])
        if combined.keys() & entries:
            raise ValueError(f'duplicate payload across ZIP parts in {role}')
        combined.update(digests(path, entries))
        counts[role] = len(entries)
    if names != combined.keys() | {DESCRIPTOR, SUMS} or digests(full, combined) != combined:
        raise ValueError('full ZIP and standalone payloads differ')
    return {**counts, 'full': len(names)}
