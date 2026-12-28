"""Assemble and hash the Show 26 Windows package from local build inputs."""

import argparse
from contextlib import contextmanager
import gzip
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from zipfile import ZipFile

from notices26 import (INSTALLED, MANIFEST, REQUIRED, RUNTIME as NOTICE_ROOT, check_zip,
                       server_notice, source_link, tools_terms)
from parts26 import CERTGEN, DESCRIPTOR, json_bytes, package_descriptor, validate_version_channel, write_release, write_zip
from prepare26 import (
    BUILD, MENU_PATCHES, ONLINE_PATCHES, PATCHES, PIPELINE_NAME, PIPELINE_MEMBER, PIPELINE_SHA256,
    ROOT, RUNTIME, WINLIBS, runtime_files, sha256,
)

SERVER_FILES = (
    'card_art26.py', 'card_art_runtime.py', 'card_import26.py', 'challenge.py', 'dd.py',
    'dd_affinity.py', 'dd_exchanges.py', 'dd_gameplay_xp.py', 'dd_programs.py',
    'dd_conquest.py', 'dd_economy.py', 'dd_equipment.py', 'dd_mini.py', 'dd_moments.py', 'dd_progression.py', 'dd_quest.py',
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
SEALED_PYTHON_PATH = b'python314.zip\n.\n../tools\n../server\n../python-packages\n'
CERT_PROGRAMS = {'gen_key': 'programs/pkey/gen_key.exe', 'cert_write': 'programs/x509/cert_write.exe'}
PACKAGE_TOOLS = ('prepare26.py', 'play26.py', 'carry26.py', 'carry_cards26.py', 'uniform_cache26.py', 'lang26.py', 'korean26.py',
                 'switch_save26.py')
PROJECT_HELPERS = ('tools/filelist26.py', 'tools/install26.py', 'tools/pkg_metadata26.py', 'tools/prewarm26.py',
                   'tools/card_checks26.py')
REBUILD_TOOLS = ('package26.py', 'parts26.py', 'set26.py', 'notices26.py', 'notices26.json',
                 'THIRD-PARTY.txt', 'rebuild26.py')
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


def libressl_notices(repo, commit):
    # OpenBSD keeps these terms in individual source headers. Preserve each
    # distinct notice verbatim, including the OpenSSL and SSLeay disclaimers.
    root = 'src/lib/libcrypto/'
    data = git(repo, 'archive', '--format=tar', commit, root)
    notices = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tree:
        for member in tree:
            if not member.isfile() or not member.name.endswith(('.c', '.h', '.S')):
                continue
            for block in re.findall(rb'/\*.*?\*/', tree.extractfile(member).read(), re.S):
                if re.search(rb'copyright|permission to use|redistribution and use', block, re.I):
                    notices.setdefault(block, []).append(member.name[len(root):])
    result = b'OpenBSD src/lib/libcrypto at ' + commit.encode() + b'\n'
    for block, names in notices.items():
        result += b'\n' + ', '.join(names).encode() + b'\n' + block + b'\n'
    if b'THIS SOFTWARE IS PROVIDED BY ERIC YOUNG' not in result or b'OpenSSL PROJECT' not in result:
        raise ValueError('incomplete LibreSSL notices')
    return result


def licenses(repos):
    for name in MANIFEST['runtime_git']:
        prefix = max((p for p in repos if not p or name.startswith(p + '/')), key=len)
        repo, commit = repos[prefix]
        relative = name[len(prefix):].lstrip('/')
        yield NOTICE_ROOT + name, git(repo, 'show', f'{commit}:{relative}')
    yield NOTICE_ROOT + '3rdparty/libressl-openbsd/NOTICES.txt', libressl_notices(*repos['3rdparty/libressl-openbsd'])


def complete_notices(files, version, repos):
    def read(name):
        value = files[name]
        return value.read_bytes() if isinstance(value, Path) else value

    for name, expected in MANIFEST['prebuilt_sha256'].items():
        if hashlib.sha256(read('runtime/libs/' + name)).hexdigest() != expected:
            raise ValueError(f'unreviewed prebuilt library: {name}')
    repo, commit = repos['3rdparty/mimalloc']
    if git(repo, 'show', f'{commit}:bin/mimalloc-redirect.dll') != read('runtime/libs/mimalloc-redirect.dll'):
        raise ValueError('redirect DLL differs from pinned mimalloc binary')
    files['server/LICENSE.xml'] = server_notice(read('licenses/MIT.txt'))
    files['README.md'] = read('README.md') + b'\n' + source_link(version) + b'\n' + tools_terms(read)
    files[NOTICE_ROOT + 'THIRD-PARTY.txt'] = read('source/rebuild/tools/THIRD-PARTY.txt')


def describe_patch(path, data=None):
    manifest = tomllib.loads(path.read_text(encoding='utf-8') if data is None else data.decode('utf-8'))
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


def stamp_revision(value):
    """Commit hash in a build stamp: a bare hash, or `git describe` output `<tag>-<n>-g<hash>`; None when dirty or unknown."""
    match = re.fullmatch(r'(?:.+-\d+-g)?([0-9a-f]{7,40})', value)
    return match.group(1) if match else None


def verify_build(source, build, runtime_bin):
    revision = git(source, 'rev-parse', 'refs/heads/show26').decode().strip()
    if (git(source, 'rev-parse', 'HEAD').decode().strip() != revision
            or git(source, 'status', '--porcelain', '--untracked-files=no').strip()):
        raise ValueError('build from a clean checkout of the Show 26 branch')
    relinker = build / 'core/relinker/relinker.exe'
    env = dict(os.environ, PATH=str(runtime_bin) + os.pathsep + os.environ.get('PATH', ''))
    version = subprocess.check_output([relinker, '--version'], env=env, text=True).strip().split()[-1]
    stamped = stamp_revision(version)
    if stamped is None or not revision.startswith(stamped):
        raise ValueError('rebuild the relinker from the current Show 26 branch')
    for relative in ('core/libs/prx/libc/run_report_generated/RunReportRevision.hpp',
                     'core/libs/prx/libSceAgcDriver/generated/prx/libSceAgcDriver/TraceRevision.hpp'):
        header = (build / relative).read_text(encoding='utf-8')
        stamps = [stamp_revision(value) for value in re.findall(r'"([^"\n]{7,80})"', header)]
        if not any(stamp and revision.startswith(stamp) for stamp in stamps):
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


def pipeline_content(source):
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != PIPELINE_SHA256:
        raise ValueError(f'expected pinned pipeline manifest at {source} (SHA-256 {PIPELINE_SHA256})')
    return {PIPELINE_MEMBER: data}


def release_members(args, revision, relinker, repos, missing, source_zip):
    project_ref = getattr(args, 'project_ref', None)

    def project_file(relative):
        return git(ROOT, 'show', f'{project_ref}:{relative}') if project_ref else ROOT / relative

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
        **pipeline_content(args.pipeline_manifest),
        'README.md': project_file('notes/preview-player-readme.md'),
        'licenses/MIT.txt': project_file('LICENSE'),
        'licenses/runtime/GPL-2.0.txt': git(args.source, 'show', f'{revision}:LICENSE'),
        'runtime/relinker.exe': relinker,
        'runtime/tools/launch.py': project_file('anykyty/scripts/launch.py'),
        RUNTIME_SOURCE_MEMBER: source_zip,
        'source/build-info.json': json_bytes({
            'runtime_revision': revision, 'server_tree': server_tree,
            **({'project_revision': project_ref} if project_ref else {}),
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
        DESCRIPTOR: package_descriptor(args.version),
    })
    files.update((f'tools/{name}', project_file(f'tools/{name}')) for name in PACKAGE_TOOLS)
    # Older Prepare scripts do not import every helper.
    for helper in PROJECT_HELPERS:
        present = (git(ROOT, 'ls-tree', project_ref, '--', helper) if project_ref
                   else (ROOT / helper).is_file())
        if present:
            files[helper] = project_file(helper)
    files.update((f'runtime/tools/{name}', git(args.source, 'show', f'{revision}:tools/{name}'))
                 for name in ('unwrap_self.py', 'pad_input.py'))
    files.update((f'server/{name}', git(ROOT, 'show', f'{server_tree}:{name}')) for name in SERVER_FILES)
    for name in (*ONLINE_PATCHES, *MENU_PATCHES):
        patch = PATCHES / name
        pinned = project_file(f'anykyty/patches/{name}') if project_ref else None
        files[f'patches/{patch.stem}.json'] = describe_patch(patch, pinned)
    # Keep release machinery alongside the exact player inputs, even when
    # repackaging an older project or server snapshot.
    rebuild = {'LICENSE': files['licenses/MIT.txt'], 'anykyty/LICENSE': files['licenses/runtime/GPL-2.0.txt'],
               'anykyty/scripts/launch.py': files['runtime/tools/launch.py'],
               'notes/preview-player-readme.md': files['README.md']}
    rebuild.update((name, item) for name, item in files.items() if name.startswith(('server/', 'tools/')))
    for name in (*ONLINE_PATCHES, *MENU_PATCHES):
        key = f'anykyty/patches/{name}'
        rebuild[key] = project_file(key)
    for name in REBUILD_TOOLS:
        rebuild[f'tools/{name}'] = Path(__file__).with_name(name)
    files.update((f'source/rebuild/{name}', item) for name, item in rebuild.items())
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
    if args.channel:
        validate_version_channel(args.version, args.channel)
        if args.output.exists() or args.output.is_symlink():
            raise ValueError('multipart output must be a new directory')
        project_ref = args.project_ref or 'HEAD'
        args.project_ref = git(ROOT, 'rev-parse', '--verify', '--end-of-options', f'{project_ref}^{{commit}}').decode().strip()
        if args.server_ref == 'HEAD' and project_ref == 'HEAD':
            args.server_ref = args.project_ref
        else:
            args.server_ref = git(ROOT, 'rev-parse', '--verify', '--end-of-options',
                                  f'{args.server_ref}^{{commit}}').decode().strip()
        print(f'Packaging project {args.project_ref} and server {args.server_ref}.', flush=True)
    elif args.previous or args.project_ref:
        raise ValueError('--previous and --project-ref require --channel')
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
    output = args.output / f'show26-pc-{args.version}.zip'
    with tempfile.TemporaryDirectory(prefix='show26-source-') as scratch:
        source_zip = Path(scratch) / Path(RUNTIME_SOURCE_MEMBER).name
        files = release_members(args, revision, relinker, repos, missing, source_zip)
        complete_notices(files, args.version, repos)
        print(f'Archiving runtime source at {revision} and {len(repos) - 1} pinned submodules.', flush=True)
        source_archive(source_zip, repos, args.ffmpeg_source)
        if args.channel:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            index = write_release(args.output, files, args.version, args.channel, previous=args.previous)
            for row in index['parts']:
                print(f'{row["part"]}: {row["name"]}  {row["size"]:,} bytes  {row["sha256"]}')
        else:
            args.output.mkdir(parents=True, exist_ok=True)
            with temporary_zip(output) as temp:
                write_zip(temp, files, with_inventory=True)
                check_zip(temp, INSTALLED | REQUIRED['source'], args.version)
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
    parser.add_argument('--channel', choices=('beta', 'stable'), help='emit multipart and legacy assets for this channel')
    parser.add_argument('--previous', type=Path, help='prior schema-2 set.json for unchanged part names and versions')
    parser.add_argument('--project-ref', help='commit containing multipart tools, patches and README (default: HEAD)')
    parser.add_argument('--submodule-source', type=Path, default=RUNTIME.with_name('AnyKyty'),
                        help='local checkout containing pinned submodule Git objects')
    parser.add_argument('--ffmpeg-notices', type=Path)
    parser.add_argument('--ffmpeg-source', type=Path,
                        default=ROOT / 'downloads' / f'ffmpeg-source-{FFMPEG_RECIPE[:12]}' / FFMPEG_SOURCE,
                        help='local copy of the pinned FFmpeg corresponding source archive')
    parser.add_argument('--python-zip', type=Path, default=DOWNLOAD_CACHE / f'python-{PYTHON_RELEASE}' / PYTHON_ZIP)
    parser.add_argument('--pillow-wheel', type=Path, default=DOWNLOAD_CACHE / f'pillow-{PILLOW_RELEASE}' / PILLOW_WHEEL)
    parser.add_argument('--pipeline-manifest', type=Path,
                        default=ROOT / 'out/union-pre4' / PIPELINE_NAME,
                        help='private input for the pinned optional pipeline content part')
    parser.add_argument('--cert-build', type=Path, default=ROOT / 'out/package-build/mbedtls')
    git_exe = shutil.which('git')
    git_notices = next((parent / 'mingw64/share/licenses' for parent in Path(git_exe).parents
                        if (parent / 'mingw64/share/licenses/gcc-libs').is_dir()), None) if git_exe else None
    parser.add_argument('--toolchain-notices', type=Path, default=git_notices)
    parser.add_argument('--output', type=Path, help='default: out/release-<version> with --channel, else out/package')
    args = parser.parse_args()
    args.output = (args.output or ROOT / 'out' / (f'release-{args.version}' if args.channel else 'package')).absolute()
    for attr in ('source', 'build', 'runtime_bin', 'submodule_source'):
        setattr(args, attr, getattr(args, attr).resolve())
    try:
        if args.toolchain_notices is None:
            raise ValueError('supply the GCC and winpthreads notice directory with --toolchain-notices')
        package(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Package failed: {error}\n')


if __name__ == '__main__':
    main()
