"""Assemble and hash the Show 26 Windows package from local build inputs."""

import argparse
from contextlib import contextmanager
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from prepare26 import BUILD, CERTGEN, MENU_PATCHES, PATCHES, ROOT, RUNTIME, WINLIBS, runtime_files, sha256

SERVER_FILES = (
    'card_art26.py', 'card_art_runtime.py', 'card_import26.py', 'challenge.py', 'dd.py',
    'dd_affinity.py', 'dd_exchanges.py', 'dd_gameplay_xp.py', 'dd_programs.py',
    'dd_conquest.py', 'dd_economy.py', 'dd_mini.py', 'dd_moments.py', 'dd_progression.py', 'dd_quest.py',
    'dd_conquest_catalog.py', 'dd_conquest_field.py', 'dd_conquest_local.py',
    'dd_mini_catalog.py', 'dd_mini_progress.py', 'dd_moments_catalog.py', 'dd_moments_entries.py',
    'dd_shop_local.py',
    'dd_programs_015.py', 'dd_programs_015_moments.py',
    'dd_showdown.py', 'dd_showdown_derby.py', 'dd_showdown_local.py',
    'local_ports.py', 'ol-messages.csv', 'olserver.py', 'player_name.py', 'prepare_guest.py', 'servers_local.xml',
)
EXPECTED_PRXS = 413
MISSING_TEST262 = ('3rdparty/quickjs/test262', '5ef1e5723be95296f36afb0386676fed0205869c')
SOURCE_FOLDER = 'AnyKyty-26'
RUNTIME_SOURCE_MEMBER = f'source/{SOURCE_FOLDER}.tar.gz'
DOWNLOAD_CACHE = Path(os.environ.get('SHOW26_DOWNLOADS', ROOT / 'downloads'))
FFMPEG_RECIPE = '9ac4cfd195f192ed8b08566f49c28dbb48d08341'
FFMPEG_SOURCE = 'ffmpeg-source-mingw-x64.tar.gz'
FFMPEG_SOURCE_SHA256 = 'f012a795744d496dd8cbf5ad25ebad3b0d5f41f2acdef2014d634ae06f7c5abd'
FFMPEG_SOURCE_MEMBER = f'{SOURCE_FOLDER}/third-party-sources/{FFMPEG_SOURCE}'
FFMPEG_SOURCE_URL = (
    f'https://github.com/KytyPS5/ext-ffmpeg-core/releases/download/{FFMPEG_RECIPE[:12]}/{FFMPEG_SOURCE}'
)
PYTHON_RELEASE = '3.14.7'
PYTHON_ZIP = f'python-{PYTHON_RELEASE}-embed-amd64.zip'
PYTHON_SHA256 = 'd297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15'
PILLOW_RELEASE = '13.0.0'
PILLOW_WHEEL = f'pillow-{PILLOW_RELEASE}-cp314-cp314-win_amd64.whl'
PILLOW_SHA256 = 'f7cbb7a64e7ec664775195e4f81923bc8a93d9451b963f844e59118f63147a7a'
PYTHON_EXE = 'python/python.exe'
SEALED_PYTHON_PATH = b'python314.zip\n.\n../tools\n../server\n../python-packages\n'
CERT_PROGRAMS = {'gen_key': 'programs/pkey/gen_key.exe', 'cert_write': 'programs/x509/cert_write.exe'}
LICENSE_NAMES = ('LICENSE', 'LICENCE', 'COPYING', 'COPYRIGHT', 'NOTICE', 'AUTHORS')
GIT_ENV = dict(os.environ, GIT_ALLOW_PROTOCOL='file', GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0')


def git_command(repo, *args):
    return ['git', '-C', repo, '-c', 'core.quotePath=false', '-c', 'core.autocrlf=false',
            '-c', 'core.eol=lf', *args]


def git(repo, *args):
    return subprocess.check_output(git_command(repo, *args), env=GIT_ENV)


def tree(repo, revision, *options):
    for row in git(repo, 'ls-tree', '-z', *options, revision).split(b'\0'):
        if row:
            meta, name = row.split(b'\t', 1)
            _, kind, oid = meta.decode('ascii').split()
            yield kind, oid, name.decode('utf-8')


def repositories(source, revision, fallback):
    found = {'': (source, revision)}
    missing = {}

    def visit(repo, commit, prefix):
        for kind, oid, path in tree(repo, commit, '-r'):
            if kind != 'commit':
                continue
            name = prefix + path
            candidates = (repo / path, fallback / name)
            for candidate in candidates:
                if not candidate.is_dir():
                    continue
                probe = subprocess.run(git_command(candidate, 'cat-file', '-t', oid), env=GIT_ENV,
                                       capture_output=True)
                if probe.stdout.strip() == b'commit':
                    found[name] = candidate, oid
                    visit(candidate, oid, name + '/')
                    break
            else:
                if (name, oid) != MISSING_TEST262:
                    raise ValueError(f'missing pinned submodule {name} ({oid}); provide an offline source tree')
                missing[name] = oid

    visit(source, revision, '')
    return found, missing


def source_archive(output, repos, ffmpeg_source):
    archived = set()
    with output.open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w|') as destination:
            for path, (repo, commit) in sorted(repos.items()):
                prefix = str(PurePosixPath(SOURCE_FOLDER) / path) + '/'
                command = git_command(repo, 'archive', '--format=tar', f'--prefix={prefix}', commit)
                with subprocess.Popen(command, stdout=subprocess.PIPE, env=GIT_ENV) as proc:
                    with tarfile.open(fileobj=proc.stdout, mode='r|') as source:
                        for entry in source:
                            if entry.name in archived and entry.isdir():
                                continue
                            if entry.name in archived:
                                raise ValueError(f'duplicate source archive path: {entry.name}')
                            archived.add(entry.name)
                            entry.uid = entry.gid = 0
                            entry.uname = entry.gname = 'root'
                            entry.pax_headers = {}
                            destination.addfile(entry, source.extractfile(entry) if entry.isfile() else None)
                    # Drain Git's final tar padding before waiting.
                    while proc.stdout.read(65536):
                        pass
                    if proc.wait():
                        raise ValueError(f'could not archive {path or SOURCE_FOLDER} at {commit}')
            if FFMPEG_SOURCE_MEMBER in archived:
                raise ValueError(f'duplicate source archive path: {FFMPEG_SOURCE_MEMBER}')
            entry = tarfile.TarInfo(FFMPEG_SOURCE_MEMBER)
            entry.size = ffmpeg_source.stat().st_size
            entry.uname = entry.gname = 'root'
            with ffmpeg_source.open('rb') as source:
                destination.addfile(entry, source)


def licenses(repos):
    for path, (repo, commit) in sorted(repos.items()):
        for kind, oid, name in tree(repo, commit, '-r'):
            parts = PurePosixPath(name).parts
            if kind != 'blob':
                continue
            is_notice = re.match(r'^(?:' + '|'.join(LICENSE_NAMES) + r')(?:[._-]|$)', parts[-1], re.I)
            kyty_notice = not path and name.startswith('core/kyty/LICENSE')
            vendored_notice = not path and name.startswith('3rdparty/') and len(parts) <= 3
            if (is_notice and ((path and len(parts) <= 3) or vendored_notice)) or kyty_notice:
                yield str(PurePosixPath('licenses/runtime') / path / name), git(repo, 'cat-file', 'blob', oid)


def describe_patch(path):
    manifest = tomllib.loads(path.read_text(encoding='utf-8'))
    if set(manifest) != {'format', 'patch'} or manifest['format'] != 1:
        raise ValueError(f'unexpected patch file format in {path.name}')
    for entry in manifest['patch']:
        if set(entry) != {'target', 'va', 'expected', 'value', 'name', 'description'}:
            raise ValueError(f'unexpected patch fields in {path.name}')
        before = bytes.fromhex(entry.pop('expected'))
        if entry['target'] != 'input.elf' or len(before) != len(bytes.fromhex(entry['value'])):
            raise ValueError(f'unexpected patch target or size in {path.name}')
        entry.update(length=len(before), sha256=hashlib.sha256(before).hexdigest())
    return json_bytes(manifest)


def json_bytes(data):
    return (json.dumps(data, indent=2, sort_keys=True) + '\n').encode('utf-8')


def write_zip(output, members):
    sums = {}
    with ZipFile(output, 'w', allowZip64=True, compresslevel=6) as archive:
        for name, item in sorted(members.items()):
            digest = hashlib.sha256()
            info = zip_info(name)
            opener = item.open('rb') if isinstance(item, Path) else io.BytesIO(item)
            with opener as source, archive.open(info, 'w') as member:
                while block := source.read(1024 * 1024):
                    digest.update(block)
                    member.write(block)
            sums[name] = digest.hexdigest()
        archive.writestr(zip_info('SHA256SUMS.txt'), ''.join(f'{digest}  {name}\n' for name, digest in sums.items()))


def zip_info(name):
    entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    entry.compress_type = ZIP_STORED if name.endswith(('.tar.gz', '.zip')) else ZIP_DEFLATED
    return entry


def verify_build(source, build, runtime_bin):
    revision = git(source, 'rev-parse', 'refs/heads/show26').decode().strip()
    if (git(source, 'rev-parse', 'HEAD').decode().strip() != revision
            or git(source, 'status', '--porcelain', '--untracked-files=no').strip()):
        raise ValueError('build from a clean checkout of the Show 26 branch')
    relinker = build / 'core/relinker/relinker.exe'
    env = dict(os.environ, PATH=str(runtime_bin) + os.pathsep + os.environ.get('PATH', ''))
    version = subprocess.check_output([relinker, '--version'], env=env, text=True).strip().split()[-1]
    if not re.fullmatch(r'[0-9a-f]{7,40}', version) or not revision.startswith(version):
        raise ValueError('rebuild the relinker from the current Show 26 branch')
    for relative in ('core/libs/prx/libc/run_report_generated/RunReportRevision.hpp',
                     'core/libs/prx/libSceAgcDriver/generated/prx/libSceAgcDriver/TraceRevision.hpp'):
        header = (build / relative).read_text(encoding='utf-8')
        if not any(revision.startswith(value) for value in re.findall(r'"([0-9a-f]{7,40})"', header)):
            raise ValueError(f'rebuild the PRX libraries from the current Show 26 branch ({relative})')
    return revision, relinker


def python_members(python_zip, pillow_wheel):
    if sha256(python_zip) != PYTHON_SHA256 or sha256(pillow_wheel) != PILLOW_SHA256:
        raise ValueError('cached embeddable Python or Pillow does not match the pinned archive')
    members = {
        f'source/dependencies/{PYTHON_ZIP}': python_zip,
        'python/python314._pth': SEALED_PYTHON_PATH,
    }
    with ZipFile(python_zip) as archive:
        for name in archive.namelist():
            if name != 'python314._pth':
                members[f'python/{name}'] = archive.read(name)
    with ZipFile(pillow_wheel) as archive:
        for entry in archive.infolist():
            if not entry.is_dir():
                members[f'python-packages/{entry.filename}'] = archive.read(entry)
    return members


def release_members(args, revision, relinker, repos, missing, source_zip):
    runtime = runtime_files(args.build / 'core/libs/libs', args.runtime_bin)
    prxs = sorted(name for name in runtime if name.endswith('.prx'))
    if len(prxs) != EXPECTED_PRXS:
        raise ValueError(f'expected {EXPECTED_PRXS} built PRXs, found {len(prxs)}')
    for path in runtime.values():
        with path.open('rb') as library:
            if library.read(2) != b'MZ':
                raise ValueError(f'{path.name} is not a Windows runtime library')
    server_tree = git(ROOT, 'rev-parse', f'{args.server_ref}:server').decode().strip()
    files = {f'runtime/libs/{name}': path for name, path in runtime.items()}
    files.update({
        'README.md': ROOT / 'notes/preview-player-readme.md',
        'licenses/MIT.txt': ROOT / 'LICENSE',
        'licenses/runtime/GPL-2.0.txt': git(args.source, 'show', f'{revision}:LICENSE'),
        'runtime/relinker.exe': relinker,
        'runtime/tools/launch.py': ROOT / 'anykyty/scripts/launch.py',
        RUNTIME_SOURCE_MEMBER: source_zip,
        'source/build-info.json': json_bytes({
            'runtime_revision': revision, 'server_tree': server_tree,
            'submodules': {path: oid for path, (_, oid) in repos.items() if path},
            'omitted_gitlinks': missing, 'runtime_prxs': prxs,
            'python_zip_sha256': PYTHON_SHA256, 'pillow_wheel_sha256': PILLOW_SHA256,
            'ffmpeg': {
                'version': '7.1.1', 'license': 'LGPL-2.1-or-later', 'linkage': 'static',
                'source_archive': RUNTIME_SOURCE_MEMBER, 'source': FFMPEG_SOURCE_MEMBER,
                'source_sha256': FFMPEG_SOURCE_SHA256,
                'source_url': FFMPEG_SOURCE_URL,
            },
        }),
        'show26-package.json': json_bytes({
            'format': 1, 'carry_over': 1, 'version': args.version, 'python': PYTHON_EXE, 'prepare': 'tools/prepare26.py',
            'play': 'tools/play26.py', 'sums': 'SHA256SUMS.txt',
            'tools': {'certgen': CERTGEN},
        }),
    })
    files.update((f'tools/{name}', ROOT / 'tools' / name)
                 for name in ('prepare26.py', 'play26.py', 'carry26.py', 'carry_cards26.py', 'uniform_cache26.py'))
    files.update((f'runtime/tools/{name}', git(args.source, 'show', f'{revision}:tools/{name}'))
                 for name in ('unwrap_self.py', 'pad_input.py'))
    files.update((f'server/{name}', git(ROOT, 'show', f'{server_tree}:{name}')) for name in SERVER_FILES)
    files.update((f'patches/{Path(name).stem}.json', describe_patch(PATCHES / name)) for name in MENU_PATCHES)
    files.update(licenses(repos))
    files.update(python_members(args.python_zip, args.pillow_wheel))
    for name, relative in CERT_PROGRAMS.items():
        program = args.cert_build / relative
        if not program.is_file():
            raise ValueError(f'build the certificate tool {name} in {args.cert_build} first')
        binary = program.read_bytes()
        if binary[:2] != b'MZ' or re.search(rb'-----BEGIN (?:RSA |EC )?PRIVATE KEY-----\r?\n[A-Za-z0-9/+=]{32}', binary):
            raise ValueError(f'invalid certificate tool {name}; build it without linked test fixtures')
        files[CERTGEN[name]] = binary
    for name in ('copyright', 'SOURCE.txt'):
        files[f'licenses/ffmpeg/{name}'] = args.ffmpeg_notices / name
    for name in ('COPYING3', 'COPYING.RUNTIME', 'COPYING.LIB'):
        files[f'licenses/toolchain/gcc/{name}'] = args.toolchain_notices / 'gcc-libs' / name
    files['licenses/toolchain/winpthreads/COPYING'] = args.toolchain_notices / 'libwinpthread' / 'COPYING'
    files['licenses/toolchain/version_info.txt'] = args.runtime_bin.parent / 'version_info.txt'
    return files


@contextmanager
def temporary_zip(output):
    with tempfile.NamedTemporaryFile(prefix=f'.{output.stem}-', suffix='.zip',
                                     dir=output.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        yield temp
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)


def package(args):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?', args.version):
        raise ValueError('version must look like 0.1.0 or 0.1.0-preview.1')
    if not args.ffmpeg_source.is_file() or sha256(args.ffmpeg_source) != FFMPEG_SOURCE_SHA256:
        raise ValueError(f'expected the pinned FFmpeg source archive at {args.ffmpeg_source} '
                         f'(SHA-256 {FFMPEG_SOURCE_SHA256})')
    revision, relinker = verify_build(args.source, args.build, args.runtime_bin)
    if args.ffmpeg_notices is None:
        path = (args.build / 'release-ffmpeg-notices.txt').read_text(encoding='utf-8').strip()
        args.ffmpeg_notices = Path(path)
    repos, missing = repositories(args.source, revision, args.submodule_source)
    if repos.get('3rdparty/ffmpeg-core', (None, None))[1] != FFMPEG_RECIPE:
        raise ValueError('the runtime FFmpeg submodule does not match the pinned source archive')
    args.output.mkdir(parents=True, exist_ok=True)
    output = args.output / f'show26-pc-{args.version}.zip'
    with tempfile.TemporaryDirectory(prefix='show26-source-') as scratch:
        source_zip = Path(scratch) / Path(RUNTIME_SOURCE_MEMBER).name
        files = release_members(args, revision, relinker, repos, missing, source_zip)
        print(f'Archiving runtime source at {revision} and {len(repos) - 1} pinned submodules.', flush=True)
        source_archive(source_zip, repos, args.ffmpeg_source)
        with temporary_zip(output) as temp:
            write_zip(temp, files)
    if missing:
        print(f'Source gitlink unavailable offline: {", ".join(missing)}')
    print(f'Wrote {output.resolve()} ({output.stat().st_size:,} bytes)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default='0.1.2')
    parser.add_argument('--source', type=Path, default=RUNTIME)
    parser.add_argument('--build', type=Path, default=BUILD)
    parser.add_argument('--runtime-bin', type=Path, default=WINLIBS)
    parser.add_argument('--server-ref', default='HEAD', help='commit containing the server snapshot')
    parser.add_argument('--submodule-source', type=Path, default=RUNTIME.with_name('AnyKyty'),
                        help='local checkout containing pinned submodule Git objects')
    parser.add_argument('--ffmpeg-notices', type=Path)
    parser.add_argument('--ffmpeg-source', type=Path,
                        default=ROOT / 'downloads' / f'ffmpeg-source-{FFMPEG_RECIPE[:12]}' / FFMPEG_SOURCE,
                        help='local copy of the pinned FFmpeg corresponding source archive')
    parser.add_argument('--python-zip', type=Path, default=DOWNLOAD_CACHE / f'python-{PYTHON_RELEASE}' / PYTHON_ZIP)
    parser.add_argument('--pillow-wheel', type=Path, default=DOWNLOAD_CACHE / f'pillow-{PILLOW_RELEASE}' / PILLOW_WHEEL)
    parser.add_argument('--cert-build', type=Path, default=ROOT / 'out/package-build/mbedtls')
    git_exe = shutil.which('git')
    git_notices = next((parent / 'mingw64/share/licenses' for parent in Path(git_exe).parents
                        if (parent / 'mingw64/share/licenses/gcc-libs').is_dir()), None) if git_exe else None
    parser.add_argument('--toolchain-notices', type=Path, default=git_notices)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/package')
    args = parser.parse_args()
    for attr in ('source', 'build', 'runtime_bin', 'submodule_source', 'output'):
        setattr(args, attr, getattr(args, attr).resolve())
    try:
        if args.toolchain_notices is None:
            raise ValueError('supply the GCC and winpthreads notice directory with --toolchain-notices')
        package(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Package failed: {error}\n')


if __name__ == '__main__':
    main()
