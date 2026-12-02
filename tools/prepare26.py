"""Prepare a local Windows run from an extracted Show 26 app0."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import struct
import subprocess
import sys
import tempfile
import tomllib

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
STAMP = 'preview26.json'
BASE_IMAGES = ('app.exe', 'app-online.exe')
H2H_IMAGES = ('app-h2h.exe', 'app-h2h-menu.exe')
RESOLUTION_TABLE_OFFSET = 0x2D42C70
RESOLUTION_TABLE = struct.pack(
    '<18I', 1920, 1080, 2240, 1260, 2560, 1440, 2880, 1620, 3200, 1800,
    3360, 1890, 3520, 1980, 3680, 2070, 3840, 2160,
)
RESOLUTION_TABLE_1080P = struct.pack('<II', 1920, 1080) * 9
DIRECT_PATCHES = tuple(f'show26-h2h-{name}.toml' for name in (
    'listener', 'waits', 'startup-disconnect', 'ping-ownership', 'rematch-connected',
))
MENU_PATCHES = (*DIRECT_PATCHES, 'show26-h2h-online-bypass.toml')
ASSET_DIRS = ('BOOT', 'CROSS', 'FLUX', 'PS4', 'PS5', 'sce_sys')
OPTIONAL_ASSET_DIRS = ('_DUPLEX_', 'fakelib')
ASSET_FILES = ('ampr_emu.index', 'eboot.bin', 'FILELIST_PS5.BIN')
CERT_FILES = ('ca.pem', 'ca.key', 'server.pem', 'server.key')
RUN_SUPPORT = ('ssl/cert.pem', 'app0/FRONTEND/servers_local.xml', 'app0/sce_module/libc.prx.guest.prx')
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


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def output_path(dump, requested):
    output = requested.resolve()
    if output.is_relative_to(dump) or dump.is_relative_to(output):
        raise ValueError('choose an output folder outside the dump and its parents')
    if requested.is_symlink() or requested.is_junction():
        raise ValueError('the output folder must be a real directory')
    if PACKAGED and (not output.is_relative_to(ROOT) or output == ROOT):
        raise ValueError('choose a run directory inside the extracted preview folder')
    return output


def owned_stage(stage, parent):
    return stage.resolve() == stage and stage.parent == parent and not stage.is_junction()


def verify_dump(dump):
    try:
        metadata = json.loads((dump / 'sce_sys' / 'param.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise ValueError('could not read app0/sce_sys/param.json') from None
    if not isinstance(metadata, dict) or metadata.get('titleId') != TITLE or metadata.get('contentVersion') != VERSION:
        raise ValueError(f'expected title {TITLE} version {VERSION} in app0/sce_sys/param.json')
    eboot = dump / 'eboot.bin'
    if not eboot.is_file() or sha256(eboot) != EBOOT_SHA256:
        raise ValueError('eboot.bin SHA-256 does not match the supported dump')
    for name in (*ASSET_FILES, 'sce_module/libc.prx'):
        if not (dump / name).is_file():
            raise ValueError(f'missing app0 file {name}')
    for name in (*ASSET_DIRS, 'FRONTEND', 'FRONTEND/STATS'):
        if not (dump / name).is_dir():
            raise ValueError(f'missing app0 directory {name}')


def runtime_files(lib_dir, runtime_bin):
    files = {path.name: path for path in lib_dir.glob('*.prx')}
    required = ('libkernel', 'libSceAgcDriver', 'libSceVideoOut', 'libSceNet', 'libSceNetCtl',
                'libSceHttp', 'libSceHttp2', 'libSceSsl', 'libSceNpAuth', 'libSceNpManager', 'libSceNpWebApi2')
    if not all(f'{name}.prx' in files for name in required):
        raise ValueError(f'incomplete Show 26 runtime in {lib_dir}')
    for name in RUNTIME_DLLS:
        files[name] = lib_dir / name
    for name in TOOLCHAIN_DLLS:
        files[name] = runtime_bin / name
    for name, path in files.items():
        if not path.is_file():
            raise ValueError(f'missing runtime file {name} in {path.parent}')
    return files


def stage_assets(dump, run):
    from _winapi import CreateJunction

    app0 = run / 'app0'
    front = app0 / 'FRONTEND'
    front.mkdir(parents=True)
    (app0 / 'sce_module').mkdir()
    asset_dirs = (*ASSET_DIRS, *(name for name in OPTIONAL_ASSET_DIRS if (dump / name).is_dir()))
    for name in asset_dirs:
        CreateJunction(str(dump / name), str(app0 / name))
    for name in ASSET_FILES:
        shutil.copyfile(dump / name, app0 / name)
    for source in (dump / 'FRONTEND').iterdir():
        if source.name.casefold() == 'servers_local.xml':
            continue
        if source.is_dir():
            CreateJunction(str(source), str(front / source.name))
        else:
            shutil.copyfile(source, front / source.name)
    shutil.copyfile(SERVER / 'servers_local.xml', front / 'servers_local.xml')


def create_certificates(certs, scratch, openssl):
    certs.mkdir()
    if PACKAGED:
        create_packaged_certificates(certs)
        return
    env = os.environ.copy()
    config = scratch / 'openssl.cnf'
    config.write_text('[req]\ndistinguished_name = dn\n[dn]\n', encoding='ascii')
    env['OPENSSL_CONF'] = str(config)
    names = ','.join(('IP:127.0.0.1', 'DNS:localhost', *(f'DNS:{host}' for host in HOSTS)))
    leaf = scratch / 'server.ext'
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
    csr = scratch / 'server.csr'
    run('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-subj', '/CN=localhost',
        '-keyout', 'server.key', '-out', csr)
    run('x509', '-req', '-in', csr, '-CA', 'ca.pem', '-CAkey', 'ca.key',
        '-set_serial', f'0x{os.urandom(16).hex()}', '-days', '397', '-sha256',
        '-extfile', leaf, '-out', 'server.pem')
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
            manifest = json.loads(manifest_path(name).read_bytes())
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
            content = manifest_path(name).read_text(encoding='utf-8')
            lines = content.splitlines()
            if not lines or lines[0] != 'format = 1' or tomllib.loads(content)['format'] != 1:
                raise ValueError(f'unexpected patch manifest {name}')
            merged.write('\n' + '\n'.join(lines[1:]) + '\n')


def relink_images(dump, stage, scratch, relinker, runtime_bin, h2h):
    env = dict(os.environ, PATH=f'{runtime_bin}{os.pathsep}{os.environ.get("PATH", "")}')
    logs = stage / 'prepare.log'
    unwrap = RUNTIME / 'tools' / 'unwrap_self.py'
    trust = SERVER / 'prepare_guest.py'

    def run(name, *args):
        with logs.open('ab') as log:
            log.write(f'[{name}]\n'.encode('ascii'))
            log.flush()
            result = subprocess.run(args, cwd=scratch, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            lines = logs.read_text(encoding='utf-8', errors='replace').splitlines()
            detail = next((line for line in reversed(lines) if line.strip()), str(result.returncode))
            raise ValueError(f'{name} failed ({detail})')

    (scratch / 'sce_module').mkdir()
    run('unwrap executable', sys.executable, '-I', unwrap, dump / 'eboot.bin', 'input.elf')
    run('unwrap libc', sys.executable, '-I', unwrap, dump / 'sce_module' / 'libc.prx',
        'sce_module/libc.prx')
    ca = stage / 'certs' / 'ca.pem'
    base = stage / BASE_IMAGES[0]
    run('relink plain executable', relinker, '--windows', '--registry', 'input.elf', base)
    run('install local CA', sys.executable, '-I', trust, base, stage / BASE_IMAGES[1], ca)
    if h2h:
        for names, file in ((DIRECT_PATCHES, stage / H2H_IMAGES[0]), (MENU_PATCHES, stage / 'menu-plain.exe')):
            manifest = scratch / f'{file.stem}.toml'
            combine_manifests(names, manifest, scratch / 'input.elf')
            run(f'relink {file.stem}', relinker, '--windows', '--registry', '--patches',
                manifest, 'input.elf', file)
        run('install local CA for menu match', sys.executable, '-I', trust,
            stage / 'menu-plain.exe', stage / H2H_IMAGES[1], ca)
        (stage / 'menu-plain.exe').unlink()
        for sidecar in stage.glob('menu-plain.*.json'):
            sidecar.unlink()


def render_1080p_name(image):
    return image.removesuffix('.exe') + '-1080.exe'


def stage_render_1080p(folder, image):
    name = render_1080p_name(image)
    with (folder / image).open('rb') as source:
        source.seek(RESOLUTION_TABLE_OFFSET)
        if source.read(len(RESOLUTION_TABLE)) != RESOLUTION_TABLE:
            raise ValueError(f'unexpected resolution table in {image}')
        source.seek(0)
        with (folder / name).open('xb') as output:
            shutil.copyfileobj(source, output)
            output.seek(RESOLUTION_TABLE_OFFSET)
            output.write(RESOLUTION_TABLE_1080P)
    return name


def stage_peer(dump, stage, files, images):
    peer = stage / 'peer'
    stage_assets(dump, peer)
    for relative in (*images, 'app0/sce_module/libc.prx.guest.prx', 'ssl/cert.pem'):
        target = peer / relative
        target.parent.mkdir(exist_ok=True)
        os.link(stage / relative, target)
    (peer / 'libs').mkdir()
    for name in files:
        os.link(stage / 'libs' / name, peer / 'libs' / name)


def check_existing(output, inputs):
    try:
        state = json.loads((output / STAMP).read_text(encoding='utf-8'))
        if state['inputs'] != inputs:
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
        raise ValueError('choose a new output folder because the existing preview manifest is invalid') from None


def prepare(dump, requested, build, runtime_bin, openssl, h2h, *, render_1080p=False):
    dump = dump.resolve()
    build = build.resolve()
    runtime_bin = runtime_bin.resolve()
    output = output_path(dump, requested)
    verify_dump(dump)
    lib_dir = RUNTIME / 'libs' if PACKAGED else build / 'core' / 'libs' / 'libs'
    files = runtime_files(lib_dir, runtime_bin)
    relinker = RUNTIME / 'relinker.exe' if PACKAGED else build / 'core' / 'relinker' / 'relinker.exe'
    if not relinker.is_file():
        raise ValueError(f'build the relinker target in {build} first')
    inputs = {
        'dump': str(dump), 'title': TITLE, 'version': VERSION, 'eboot_sha256': EBOOT_SHA256,
        'relinker_sha256': sha256(relinker), 'h2h': h2h,
        'overlay_sha256': sha256(SERVER / 'servers_local.xml'),
        'patches': {manifest_path(name).name: sha256(manifest_path(name)) for name in MENU_PATCHES} if h2h else {},
        'runtime': {name: sha256(path) for name, path in sorted(files.items())},
    }
    if render_1080p:
        inputs['render_1080p'] = True
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        check_existing(output, inputs)
        print(f'Already prepared and verified: {output}')
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f'.{output.name}-', dir=output.parent))
    peer_images = H2H_IMAGES if h2h else ()
    images = BASE_IMAGES + peer_images
    try:
        with tempfile.TemporaryDirectory(prefix='show26-relink-') as temp:
            scratch = Path(temp)
            stage_assets(dump, stage)
            (stage / 'libs').mkdir()
            for name, path in files.items():
                shutil.copyfile(path, stage / 'libs' / name)
            create_certificates(stage / 'certs', scratch, openssl)
            (stage / 'ssl').mkdir()
            shutil.copyfile(stage / 'certs' / 'ca.pem', stage / 'ssl' / 'cert.pem')
            relink_images(dump, stage, scratch, relinker, runtime_bin, h2h)
            if render_1080p:
                images += tuple(stage_render_1080p(stage, name) for name in images)
                peer_images += tuple(render_1080p_name(name) for name in peer_images)
            if h2h:
                stage_peer(dump, stage, files, peer_images)

        runtime_paths = [f'libs/{name}' for name in files]
        tracked = [*images, *RUN_SUPPORT, *(f'certs/{name}' for name in CERT_FILES), *runtime_paths]
        if h2h:
            tracked.extend(f'peer/{name}' for name in (*peer_images, *RUN_SUPPORT, *runtime_paths))
        junctions = {}
        for run in ((stage, stage / 'peer') if h2h else (stage,)):
            app = run / 'app0'
            for folder in (*app.iterdir(), *(app / 'FRONTEND').iterdir()):
                if folder.is_junction():
                    junctions[folder.relative_to(stage).as_posix()] = str(folder.resolve())
        state = {'inputs': inputs, 'files': {name: sha256(stage / name) for name in tracked},
                 'junctions': junctions}
        (stage / STAMP).write_text(json.dumps(state, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        if not owned_stage(stage, output.parent) or output_path(dump, requested) != output:
            raise ValueError('staging or output location changed during setup')
        if output.is_dir():
            output.rmdir()
        stage.rename(output)
    finally:
        if stage.exists() and owned_stage(stage, output.parent):
            shutil.rmtree(stage)
    print(f'Prepared {TITLE} {VERSION}: {output}')


def fetch_cards(dump, output, art):
    from http.client import HTTPException
    from zipfile import BadZipFile

    sys.path.insert(0, str(SERVER))
    from card_import26 import CARD_ROOT, import_catalogue, write_mapping_report
    from card_art26 import ART_ROOT, MIN_FREE, FetchImage, catalogue_urls, collect

    for folder in (CARD_ROOT, ART_ROOT, output / 'card-art'):
        if not folder.resolve().is_relative_to(ROOT):
            raise ValueError('card cache directories must stay inside the preview folder')
    if art:
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            raise ValueError('Pillow is required for --fetch-card-art; check the preview installation') from None
    try:
        catalogue = import_catalogue(report=lambda message: print(message, flush=True))
        print(f'Validated {catalogue["item_count"]} cards from {catalogue["page_count"]} pages.')
        mapping = write_mapping_report(CARD_ROOT, dump.resolve() / 'FRONTEND' / 'STATS')
        print(f'Mapped {mapping["mapped"]} cards to the roster in your dump.')
        if not art:
            return
        if shutil.disk_usage(ROOT).free < MIN_FREE:
            raise ValueError('card art setup requires at least 2 GiB free')
        urls = catalogue_urls(CARD_ROOT)
        selected = {row['uuid']: urls[row['uuid']] for row in mapping['rows'] if 'roster_player_id' in row}
        if not selected:
            return
        result = collect(ART_ROOT, selected, FetchImage())
        totals = result['totals']
        if totals['failed'] or totals['pending']:
            raise ValueError(f'card art fetch stopped with {totals["failed"]} failed and '
                             f'{totals["pending"]} pending; rerun to resume')
        uuids = list(selected)
        for start in range(0, len(uuids), 200):
            subprocess.run(
                [sys.executable, '-E', '-B', SERVER / 'card_art_runtime.py',
                 output / 'card-art', *uuids[start:start + 200]],
                cwd=ROOT, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
    except (HTTPException, BadZipFile, KeyError, subprocess.CalledProcessError) as error:
        raise ValueError(f'optional card setup failed: {error}') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dump', type=Path, help='path to the extracted app0 directory')
    parser.add_argument('output', type=Path, nargs='?', default=DEFAULT_RUN,
                        help=f'new or previously prepared run directory (default {DEFAULT_RUN.relative_to(ROOT)})')
    parser.add_argument('--h2h', action='store_true', help='also prepare the direct and menu-match variants')
    parser.add_argument('--render-1080p', action='store_true', help='also prepare images that use the 1080p render table')
    if not PACKAGED:
        parser.add_argument('--build', type=Path, default=BUILD)
        parser.add_argument('--runtime-bin', type=Path, default=WINLIBS, help='WinLibs bin directory')
        parser.add_argument('--openssl', help='path to openssl.exe when it is outside PATH')
    catalogue = parser.add_mutually_exclusive_group()
    catalogue.add_argument('--fetch-cards', action='store_true', help='fetch the public card list')
    catalogue.add_argument('--fetch-card-art', action='store_true', help='fetch the public card list and art')
    args = parser.parse_args()
    try:
        if sys.platform != 'win32':
            raise ValueError('this preview setup requires Windows')
        openssl = None
        if not PACKAGED:
            executable = shutil.which(args.openssl or 'openssl')
            if executable is None:
                raise ValueError('install OpenSSL 3 for Windows or give the path to openssl.exe with --openssl')
            openssl = str(Path(executable).resolve())
        prepare(args.dump, args.output, getattr(args, 'build', BUILD),
                getattr(args, 'runtime_bin', RUNTIME / 'libs'), openssl, args.h2h, render_1080p=args.render_1080p)
        if args.fetch_cards or args.fetch_card_art:
            fetch_cards(args.dump, args.output.resolve(), args.fetch_card_art)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Prepare failed: {error}\n')


if __name__ == '__main__':
    main()
