"""Prepare, verify and switch a persistent Show 26 working directory."""

from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import uuid

import prepare26 as prep
from carry26 import absolute, empty_destination, pin_path, read_record, source_lock
from prepare26 import create_junction as junction

if str(prep.SERVER) not in sys.path:
    sys.path.append(str(prep.SERVER))

LOCK = '.install26.lock'
SELECTION = 'selection.json'
INVENTORY = prep.STAMP
MIGRATION_SOURCE = '.legacy-migration.json'
PREPARED_FORMAT = 1
KEY = re.compile(r'[0-9a-f]{64}')
GENERATION_PREFIXES = range(16, 64, 8)
# Leave 13 UTF-16 units below Win32 MAX_PATH for the terminator and directory operations.
GENERATION_PATH_BUDGET = 247
TRANSACTION = re.compile(r'[0-9a-f]{32}')
SIDE_CAR = re.compile(r'app(?:-h2h)?(?:\.[a-z0-9.]+)?\.(?:needed|registry)\.json')


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')


def fingerprint(value):
    return hashlib.sha256(encode(value)).hexdigest()


def atomic_record(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.record-', delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(encode(value))
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temporary.unlink()
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def exists(path):
    return os.path.lexists(path)


def windows_path_length(path):
    return len(str(prep.plain_path(path)).encode('utf-16-le', 'surrogatepass')) // 2


def longest_generation_path(draft, destination):
    longest = windows_path_length(destination)
    directories = [draft]
    while directories:
        with os.scandir(directories.pop()) as entries:
            for item in entries:
                path = Path(item.path)
                longest = max(longest, windows_path_length(destination / path.relative_to(draft)))
                if item.is_dir(follow_symlinks=False) and not item.is_junction():
                    directories.append(path)
    return longest


def is_reparse(path):
    return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def remove_entry(path):
    if not exists(path):
        return
    if path.is_junction():
        path.rmdir()
    elif path.is_symlink() or not path.is_dir():
        path.unlink()
    elif not is_reparse(path):
        # Windows rmtree removes junctions themselves without opening their targets.
        shutil.rmtree(path)
    else:
        raise ValueError(f'unsupported reparse point at {path}')


def entry(root, relative):
    """Check components before inspecting a file or the junction itself."""
    parts = relative.split('/')
    if any(not part or part.casefold() in ('.', '..', 'dump', 'snapshots')
           or part.endswith((' ', '.')) or ':' in part or '\\' in part for part in parts):
        raise ValueError(f'invalid prepared path: {relative}')
    for part in parts[:-1]:
        root = root / part
        if exists(root) and (is_reparse(root) or not root.is_dir()):
            raise ValueError(f'expected a local prepared directory at {root}')
    return root / parts[-1]


def file_matches(path, digest):
    return exists(path) and not is_reparse(path) and path.is_file() and prep.sha256(path) == digest


def junction_matches(path, target):
    return (path.is_junction() and prep.plain_path(path.resolve()) == prep.plain_path(target)
            and prep.extended_path(target).is_dir())


def refuse_game_files(folder):
    """Stop if a folder of `folder` that Prepare makes as a link into the game holds something.

    Some programs take the player's own files along when they move the launcher's folder to another drive. The only
    copy can then lie where the link was, and everything below run/ and prepared/ is cleared sooner or later.
    """
    for app in (folder / 'app0', folder / 'peer' / 'app0'):
        paths = [app / name for name in (*prep.ASSET_DIRS, *prep.OPTIONAL_ASSET_DIRS)]
        frontend = app / 'FRONTEND'
        if frontend.is_dir() and not is_reparse(frontend):
            paths.extend(frontend.iterdir())
        filled = [path for path in paths
                  if exists(path) and not is_reparse(path) and path.is_dir() and any(path.iterdir())]
        if filled:
            path = filled[0]
            others = ', '.join(str(other.relative_to(app)) for other in filled[1:])
            raise ValueError(
                f'The folder {prep.plain_path(path)} should only be a link to your game, but it has files in it. '
                'They may be your original game files, so nothing was changed. '
                f'If they are missing in your game folder, move them back into {path.relative_to(app)} there. '
                'If your game folder still has them, replace nothing there and move this folder to a place outside '
                "the launcher's folder. "
                + (f'Do the same with these folders beside it: {others}. ' if others else '') + 'Then try again.')


def restore_links(folder, inventory, junctions):
    """Make the links into the game again where a move to another drive left an empty folder or nothing."""
    for name, target in inventory['junctions'].items():
        path = entry(folder, name)
        # Only links that belong to the present game folder; verify_files refuses the others.
        if junctions.get(name.removeprefix('peer/')) != target or not path.parent.is_dir():
            continue
        if exists(path):
            if is_reparse(path) or not path.is_dir() or any(path.iterdir()):
                continue
            path.rmdir()  # Fails if the folder is no longer empty.
        junction(target, path)


def verify_files(folder, inventory):
    for name in inventory['directories']:
        path = entry(folder, name)
        if not path.is_dir() or is_reparse(path):
            raise ValueError(f'prepared directory {name} is missing or linked')
    for name, digest in inventory['files'].items():
        if not file_matches(entry(folder, name), digest):
            raise ValueError(f'prepared file {name} differs or is missing in {folder}')
    for name, target in inventory['junctions'].items():
        if not junction_matches(entry(folder, name), target):
            raise ValueError(f'prepared junction {name} differs or is missing in {folder}')


def cleanup_inventory(transfer):
    from carry26 import LOCK as LEGACY_LOCK, RECEIPT, RUN_DIRS, RUN_FILES

    regenerated = {
        'app0', 'libs', 'certs', 'ssl', 'card-art', '_pipelinecache', 'logs', 'cpu-reports', 'temp0',
        'pad.txt', 'prepare.log', 'launch.pid', 'launch.stop', 'launch.capture', '.test-active.json',
        '.olserver.pid', INVENTORY, RECEIPT, LEGACY_LOCK,
        *(name.casefold() for name in prep.BASE_IMAGES + prep.H2H_IMAGES),
        *(prep.render_height_name(name, height).casefold()
          for name in prep.BASE_IMAGES + prep.H2H_IMAGES for height in prep.RENDER_SIZES),
    }
    known = RUN_DIRS | RUN_FILES | regenerated
    return {
        'package': str(transfer.source_package),
        'unclassified_run_entries': sorted(
            name for path in transfer.source.iterdir()
            if (name := path.name).casefold() not in known
            and not SIDE_CAR.fullmatch(name) and not name.startswith('.dd-state-')
        ),
    }


def materialize(folder, name, generation, inventory):
    destination = entry(folder, name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if name in inventory['junctions']:
        junction(inventory['junctions'][name], destination)
    else:
        shutil.copyfile(generation / name, destination)


def package_identity(version):
    if prep.PACKAGED:
        manifest = prep.ROOT / 'show26-package.json'
        sums = prep.ROOT / 'SHA256SUMS.txt'
        return {'version': version, 'path': str(prep.ROOT), 'manifest_sha256': prep.sha256(manifest),
                'sums_sha256': prep.sha256(sums)}
    return {'version': version, 'path': str(prep.ROOT)}


def has_portable_tail(path, tail):
    return (path.is_absolute() and '..' not in path.parts
            and Path(*path.parts[-len(tail.parts):]) == tail)


def package_matches(selected, current):
    if selected == current:
        return True
    path = selected.get('path')
    version = current['version']
    if (not prep.PACKAGED or not isinstance(path, str) or not isinstance(version, str)
            or not version or Path(version).name != version
            or {**selected, 'path': current['path']} != current):
        return False
    tail = Path('packages/show26-sets') / version
    return (has_portable_tail(prep.plain_path(path), tail)
            and has_portable_tail(prep.plain_path(current['path']), tail))


def inventory_record(path, key):
    inventory = read_record(path)
    try:
        if inventory.get('input_key', key) != key or fingerprint(inventory['inputs']) != key:
            raise ValueError(f'prepared inputs disagree with generation {key}')
        dump = Path(inventory['inputs']['dump'])
        if not all(Path(path).is_relative_to(dump) for path in inventory['junctions'].values()):
            raise ValueError('prepared junction points outside the pinned dump')
        return inventory
    except (KeyError, TypeError, AttributeError):
        raise ValueError(f'invalid prepared inventory at {path}') from None


def inventory_at(folder, key):
    if not folder.is_dir() or is_reparse(folder):
        raise ValueError(f'missing prepared generation {key}')
    inventory = inventory_record(folder / INVENTORY, key)
    verify_files(folder, inventory)
    return inventory


def generated_images(inputs):
    images = prep.BASE_IMAGES + (prep.H2H_IMAGES if inputs['h2h'] else ())
    height = prep.prepared_render_height(inputs)
    if height:
        images += tuple(prep.render_height_name(name, height) for name in images)
    return images


def image_paths(folder, inputs):
    support = () if inputs.get('libc_free') else (prep.GUEST_LIBC,)
    sidecars = tuple(path.name for path in folder.iterdir() if SIDE_CAR.fullmatch(path.name))
    return (*generated_images(inputs), *support, *sidecars)


def shader_cache_inputs(inventory):
    # Use the prepared bytes so a relink that emits the same images keeps the cache.
    images = (*generated_images(inventory['inputs']), 'app0/eboot.bin', prep.GUEST_LIBC)
    paths = set(images) | {f'peer/{name}' for name in images}
    return {name: digest for name, digest in inventory['files'].items()
            if name in paths or name.startswith(('libs/', 'peer/libs/'))}


def render_variants(inputs, cache_inputs):
    height = prep.prepared_render_height(inputs)
    if not height:
        return {}
    images = (*prep.BASE_IMAGES, *prep.H2H_IMAGES, *(f'peer/{name}' for name in prep.H2H_IMAGES))
    return {variant: name for name in images
            if (variant := prep.render_height_name(name, height)) in cache_inputs}


def render_variant_matches(path, height, base_digest):
    if not exists(path) or is_reparse(path) or not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open('rb') as source:
        remaining = prep.RESOLUTION_TABLE_OFFSET
        while remaining:
            chunk = source.read(min(remaining, 1 << 20))
            if not chunk:
                return False
            digest.update(chunk)
            remaining -= len(chunk)
        if source.read(len(prep.RESOLUTION_TABLE)) != prep.render_table_bytes(height):
            return False
        digest.update(prep.RESOLUTION_TABLE)
        return hashlib.file_digest(source, lambda: digest).hexdigest() == base_digest


def shader_caches_compatible(run, generation, old, inventory, changed):
    prior = shader_cache_inputs(old)
    target = shader_cache_inputs(inventory)
    if changed.intersection(prior):
        return False
    if prior == target:
        return True

    # Verify the selected and target caps are exact derivatives of the same base images.
    prior_variants = render_variants(old['inputs'], prior)
    target_variants = render_variants(inventory['inputs'], target)
    if ({name: digest for name, digest in prior.items() if name not in prior_variants}
            != {name: digest for name, digest in target.items() if name not in target_variants}):
        return False
    return all(
        render_variant_matches(entry(folder, variant), prep.prepared_render_height(inputs), hashes.get(base))
        for folder, inputs, hashes, variants in (
            (run, old['inputs'], prior, prior_variants),
            (generation, inventory['inputs'], target, target_variants),
        )
        for variant, base in variants.items()
    )


def relink_inputs(inputs):
    return {name: inputs.get(name) for name in (
        'eboot_sha256', 'dump_libc_sha256', 'relinker_sha256', 'relink_tools',
        'overlay_sha256', 'patches', 'h2h', 'render_1080p', 'libc_free', 'render_table', 'render_height',
    )}


def link_or_copy(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def build_generation(draft, key, dump, inputs, files, assets, junctions, relinker, runtime_bin, openssl,
                     previous, *, link_previous=True):
    old, old_inventory = previous or (None, None)
    old_inputs = old_inventory['inputs'] if old_inventory else {}
    tracked = {}

    prep.record_metadata_acceptances(draft, inputs)

    def stage_file(name, source, digest=None):
        path = draft / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if link_previous and old is not None and old_inventory['files'].get(name) == digest and digest is not None:
            link_or_copy(old / name, path)
        else:
            shutil.copyfile(prep.extended_path(source), path)
        tracked[name] = digest if digest is not None else prep.sha256(path)

    for name, source in assets.items():
        stage_file(name, source, inputs['assets'][name])
    for name, source in files.items():
        stage_file(f'libs/{name}', source, inputs['runtime'][name])

    libc_free = inputs.get('libc_free', False)
    (draft / 'app0' / 'sce_module').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='s26-') as scratch:
        scratch = Path(scratch)
        if old_inventory and old_inputs.get('certificate_hosts') == inputs['certificate_hosts']:
            for name in (*('certs/' + name for name in prep.CERT_FILES), 'ssl/cert.pem'):
                stage_file(name, old / name, old_inventory['files'][name])
        else:
            prep.create_certificates(draft / 'certs', scratch, openssl)
            for name in prep.CERT_FILES:
                tracked['certs/' + name] = prep.sha256(draft / 'certs' / name)
            stage_file('ssl/cert.pem', draft / 'certs' / 'ca.pem', tracked['certs/ca.pem'])
        can_reuse = (old_inventory and old_inputs.get('certificate_hosts') == inputs['certificate_hosts']
                     and relink_inputs(old_inputs) == relink_inputs(inputs))
        if can_reuse:
            for name in image_paths(old, old_inputs):
                stage_file(name, old / name, old_inventory['files'][name])
        else:
            prep.relink_images(dump, draft, scratch, relinker, runtime_bin, inputs['h2h'], libc_free=libc_free)
            height = prep.prepared_render_height(inputs)
            if height:
                for name in prep.BASE_IMAGES + (prep.H2H_IMAGES if inputs['h2h'] else ()):
                    prep.stage_render_height(draft, name, height)
            tracked.update((name, prep.sha256(draft / name)) for name in image_paths(draft, inputs))

    dirs = ['app0/FRONTEND', 'app0/sce_module']
    paths = dict(junctions)
    if inputs['h2h']:
        dirs.extend(('peer/app0/FRONTEND', 'peer/app0/sce_module'))
        paths.update((f'peer/{name}', target) for name, target in junctions.items())
        peer_images = [name for name in generated_images(inputs) if name.startswith('app-h2h')]
        for name in (*assets, *peer_images, 'ssl/cert.pem', *(f'libs/{name}' for name in files)):
            stage_file(f'peer/{name}', draft / name, tracked[name])
        if not libc_free:
            stage_file(f'peer/{prep.GUEST_LIBC}', draft / prep.GUEST_LIBC, tracked[prep.GUEST_LIBC])
    for name in dirs:
        (draft / name).mkdir(parents=True, exist_ok=True)
    for name, target in paths.items():
        junction(target, draft / name)
    inventory = {'input_key': key, 'inputs': inputs, 'files': tracked, 'junctions': paths, 'directories': dirs}
    atomic_record(draft / INVENTORY, inventory)
    return inventory


class Install:
    def __init__(self, run, cache, dump=None):
        run = absolute(prep.plain_path(run))
        cache = absolute(prep.plain_path(cache))
        dump = prep.plain_path(dump) if dump is not None else None
        root = run.parent
        prepared = root / 'prepared'
        if run.name.casefold() != 'run':
            raise ValueError('a persistent run must be named run inside the install root')
        for other in (run, prepared, prep.ROOT, dump):
            if other is not None and (cache.is_relative_to(other) or other.is_relative_to(cache)):
                # A development checkout can host a scratch install under its out/ directory.
                if other == prep.ROOT and not prep.PACKAGED and cache != other and cache.is_relative_to(other):
                    continue
                raise ValueError('import cache must be separate from the run, prepared files, package and dump')
        if dump is not None and (root.is_relative_to(dump) or dump.is_relative_to(root)):
            raise ValueError('persistent install must be separate from the dump')
        if prep.PACKAGED and (root.is_relative_to(prep.ROOT) or prep.ROOT.is_relative_to(root)):
            raise ValueError('persistent install must be separate from the extracted package')
        self.root = root
        self.run = prep.extended_path(run)
        self.prepared = prep.extended_path(prepared)
        self.pending = self.prepared / '.switch'
        self.selection_path = prep.extended_path(root / SELECTION)
        self.cache = cache
        self.dump = dump

    @contextmanager
    def locked(self, *, create=False):
        with ExitStack() as pins:
            root = prep.extended_path(self.root)
            pin_path(pins, root, create=create)
            lock = root / LOCK
            if create:
                try:
                    lock.touch(exist_ok=False)
                except FileExistsError:
                    pass
            if not lock.is_file():
                raise ValueError('persistent install has no install lock')
            with source_lock(root, check=True, lock_name=LOCK):
                for folder in (self.prepared, prep.extended_path(self.cache)):
                    pin_path(pins, folder, allow_absent=True)
                with ExitStack() as run_pin:
                    pin_path(run_pin, self.run, allow_absent=True)
                # Before anything is recovered, replaced or cleared, by Prepare or by Play and what follows it.
                refuse_game_files(self.run)
                if self.prepared.is_dir():
                    for folder in self.prepared.iterdir():
                        for place in (folder, folder / 'old' / 'run', folder / 'new' / 'run'):
                            refuse_game_files(place)
                yield

    def selection(self, *, optional=False):
        try:
            value = read_record(self.selection_path)
        except FileNotFoundError:
            if optional:
                return None
            raise ValueError('run persistent prepare before Play') from None
        if (value.get('schema') != 1 or not KEY.fullmatch(str(value.get('input_key')))
                or not KEY.fullmatch(str(value.get('inventory_sha256')))
                or not TRANSACTION.fullmatch(str(value.get('transaction')))
                or not isinstance(value.get('package'), dict)
                or not isinstance(value.get('import_cache'), str)
                or not self.cache_matches(value['import_cache'])
                or (value.get('art_key') is not None and not KEY.fullmatch(str(value['art_key'])))):
            raise ValueError('invalid persistent install selection or mismatched import cache')
        return value

    def cache_matches(self, path):
        recorded = prep.plain_path(path)
        if recorded == self.cache:
            return True
        tail = Path('data/games/show26/import-cache')
        if (self.cache != self.root / tail.name or not has_portable_tail(self.cache, tail)
                or not has_portable_tail(recorded, tail)):
            return False
        recorded = prep.extended_path(recorded)
        try:
            # Check the old entry itself so a broken junction is not treated as a move.
            recorded.lstat()
        except FileNotFoundError:
            return True
        except (OSError, ValueError):
            return False
        try:
            return recorded.samefile(prep.extended_path(self.cache))
        except OSError:
            return False

    def current(self, selection, *, verify=False):
        key = selection['input_key']
        digest = selection['inventory_sha256']
        for name in (key, *(key[:length] for length in GENERATION_PREFIXES)):
            folder = self.prepared / name
            if folder.is_dir() and not is_reparse(folder) and file_matches(folder / INVENTORY, digest):
                inventory = inventory_at(folder, key) if verify else inventory_record(folder / INVENTORY, key)
                return folder, inventory
        if not verify and file_matches(self.run / INVENTORY, digest):
            return self.run, inventory_record(self.run / INVENTORY, key)
        raise ValueError('selected prepared inventory differs from the selection')

    def existing_generation(self, key):
        legacy = self.prepared / key
        if exists(legacy):
            return legacy
        # Keep looking for an existing generation even if a shorter slot is now free.
        for length in GENERATION_PREFIXES:
            folder = self.prepared / key[:length]
            if folder.is_dir() and not is_reparse(folder):
                try:
                    inventory_record(folder / INVENTORY, key)
                except (FileNotFoundError, ValueError):
                    continue
                return folder
        return None

    def generation_destination(self, key, draft, inventory):
        full = self.prepared / key
        names = (*inventory['files'], *inventory['junctions'], *inventory['directories'], INVENTORY)
        longest_run = max(windows_path_length(self.run / name) for name in names)
        if max(longest_generation_path(draft, full), longest_run) <= GENERATION_PATH_BUDGET:
            return full
        # Each longer prefix adds length. If the shortest free slot still
        # exceeds the budget, the extended paths also support that case.
        for length in GENERATION_PREFIXES:
            folder = self.prepared / key[:length]
            if not exists(folder):
                return folder
        return full

    def check_legacy_cache(self, transfer, *, record=False):
        cache = prep.extended_path(self.cache)
        marker = cache / MIGRATION_SOURCE
        source = {
            'schema': 1, 'run': str(transfer.source), 'package': str(transfer.source_package),
            'version': transfer.from_version,
        }
        try:
            existing = read_record(marker)
        except FileNotFoundError:
            if cache.is_dir() and any(cache.iterdir()):
                raise ValueError('migration requires an empty import cache or a retry from the same legacy run')
            if record:
                atomic_record(marker, source)
        else:
            if existing != source:
                raise ValueError('the import cache belongs to a different legacy migration')

    def recover(self):
        if not exists(self.pending):
            return
        if is_reparse(self.pending):
            raise ValueError('unexpected linked recovery directory')
        record = read_record(self.pending / 'journal.json')
        transaction = record.get('transaction')
        if not TRANSACTION.fullmatch(str(transaction)):
            raise ValueError('invalid switch recovery transaction')
        selection = self.selection(optional=True)
        if selection is None or transaction != selection['transaction']:
            root = prep.extended_path(self.root)
            for name, had, put in reversed(record['actions']):
                target = entry(root, name)
                backup = entry(self.pending / 'old', name)
                if not target.is_relative_to(self.run):
                    raise ValueError('invalid switch recovery path')
                if exists(backup):
                    remove_entry(target)
                    backup.rename(target)
                elif not had and put and not exists(entry(self.pending / 'new', name)):
                    remove_entry(target)
            for name in reversed(record['directories']):
                path = entry(root, name)
                if not path.is_relative_to(self.run):
                    raise ValueError('invalid switch recovery directory')
                if path.is_dir() and not is_reparse(path):
                    path.rmdir()
        # Move the consumed record away atomically before its recursive cleanup.
        consumed = self.prepared / ('.finished-' + transaction)
        self.pending.rename(consumed)
        remove_entry(consumed)

    def switch(self, scratch, actions, directories, desired):
        transaction = uuid.uuid4().hex
        desired['transaction'] = transaction
        atomic_record(scratch / 'journal.json', {
            'transaction': transaction, 'actions': actions, 'directories': directories,
        })
        scratch.rename(self.pending)
        try:
            root = prep.extended_path(self.root)
            for name in directories:
                entry(root, name).mkdir()
            for name, had, put in actions:
                destination = entry(root, name)
                if had:
                    backup = entry(self.pending / 'old', name)
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    destination.rename(backup)
                if put:
                    entry(self.pending / 'new', name).rename(destination)
            atomic_record(self.selection_path, desired)
        except Exception:
            self.recover()
            raise
        self.recover()

    def prepare(self, build, runtime_bin, openssl, version, *, h2h=None, render_1080p=None,
                box_score_names=None, libc_free=None, verify=False, transfer=None, fetch=None, cards_only=False,
                render_height=None):
        with self.locked(create=not verify):
            if verify and exists(self.pending):
                raise ValueError('an interrupted switch needs recovery by Prepare or Play')
            if not verify:
                self.recover()
            self.prepare_locked(build, runtime_bin, openssl, version, h2h, render_1080p,
                                box_score_names, libc_free, verify, transfer, fetch, cards_only, render_height)

    def prepare_locked(self, build, runtime_bin, openssl, version, h2h, render_1080p,
                       box_score_names, libc_free, verify, transfer, fetch, cards_only, render_height):
        active = self.selection(optional=not verify)
        old = self.current(active, verify=verify) if active else None
        if active is None:
            empty_destination(self.run)
        elif transfer is not None:
            raise ValueError('this persistent install already has a selected run')
        elif not prep.extended_path(self.cache).is_dir():
            raise ValueError('the selected import cache is missing')
        if fetch is not None and active is None:
            raise ValueError('prepare the persistent install before fetching cards')
        prior = old[1]['inputs'] if old else {'box_score_names': True}
        options = dict(h2h=h2h, render_1080p=render_1080p, box_score_names=box_score_names, libc_free=libc_free)
        options = {name: prior.get(name, False) if value is None else value for name, value in options.items()}
        if render_height is not None:
            options['render_1080p'] = bool(render_1080p)
        else:
            render_height = 0 if render_1080p else prior.get('render_height', 0)
        options['render_height'] = render_height
        inputs, files, relinker = prep.preparation_inputs(self.dump, build, runtime_bin, **options)
        assets, junctions = prep.asset_sources(self.dump)
        if 'pipeline_sha256' in inputs:
            assets = {**assets, prep.PIPELINE_ASSET: prep.ROOT / prep.PIPELINE_MEMBER}
        inputs.update(
            prepared_format=PREPARED_FORMAT, certificate_hosts=list(prep.HOSTS),
            assets={name: prep.sha256(path) for name, path in assets.items()},
            asset_junctions={name: str(path) for name, path in junctions.items()},
            dump_libc_sha256=None if inputs.get('libc_free') else prep.sha256(self.dump / prep.DUMP_LIBC),
            relink_tools={
                'unwrap': prep.sha256(prep.RUNTIME / 'tools' / 'unwrap_self.py'),
                'trust': prep.sha256(prep.SERVER / 'prepare_guest.py'),
                **{name: inputs['runtime'][name] for name in prep.TOOLCHAIN_DLLS if name in inputs['runtime']},
            },
        )
        if 'pipeline_sha256' in inputs and inputs['assets'][prep.PIPELINE_ASSET] != inputs['pipeline_sha256']:
            raise ValueError('pipeline manifest changed during setup')
        height = prep.prepared_render_height(inputs)
        if height:
            inputs['render_table'] = fingerprint([
                prep.RESOLUTION_TABLE_OFFSET, prep.RESOLUTION_TABLE.hex(), prep.render_table_bytes(height).hex(),
            ])
        key = fingerprint(inputs)
        package = package_identity(version)
        if (verify or cards_only) and (key != active['input_key'] or not package_matches(active['package'], package)):
            raise ValueError('selected run does not match the supplied package or preparation inputs')

        cache = prep.extended_path(self.cache)
        if active is None:
            cache.mkdir(parents=True, exist_ok=True)
        if transfer is not None:
            from carry_cards26 import ITEMS_FILE, import_legacy_cache, verified_catalogue_path

            self.check_legacy_cache(transfer, record=True)
            transfer.card_cache = import_legacy_cache(transfer.source_package, cache)
            cards = cache / 'cards'
            with ExitStack() as handles:
                transfer.imported_path = verified_catalogue_path(cards, handles) or cards / ITEMS_FILE
        if fetch is not None:
            card_count = prep.fetch_cards(self.dump, self.run, fetch, import_cache=cache)
        art_key = self.prepare_art(active, transfer, verify)
        generation = (old[0] if old and key == active['input_key'] and old[0] != self.run
                      else self.existing_generation(key))
        if verify:
            inventory = old[1]
        elif generation is not None:
            restore_links(generation, inventory_record(generation / INVENTORY, key), inputs['asset_junctions'])
            inventory = inventory_at(generation, key)
            if old and key == active['input_key'] and inventory != old[1]:
                raise ValueError('prepared generation inventory differs from the active selection')
        else:
            reusable = None
            if old:
                for source in dict.fromkeys((old[0], self.run)):
                    try:
                        if source != self.run:
                            restore_links(source, old[1], inputs['asset_junctions'])
                        verify_files(source, old[1])
                    except (ValueError, OSError):
                        continue
                    reusable = (source, old[1])
                    break
            self.prepared.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.b-', dir=self.prepared) as scratch:
                draft = Path(scratch) / 'g'
                draft.mkdir()
                inventory = build_generation(draft, key, self.dump, inputs, files, assets, inputs['asset_junctions'],
                                             relinker, runtime_bin, openssl, reusable,
                                             link_previous=reusable is not None and reusable[0] != self.run)
                verify_files(draft, inventory)
                generation = self.generation_destination(key, draft, inventory)
                draft.rename(generation)
                if generation.name != key:
                    print(f'Prepare: using short generation name {generation.name} (path budget)', flush=True)
        desired = {
            'schema': 1, 'input_key': key, 'inventory_sha256': prep.sha256(generation / INVENTORY),
            'art_key': art_key, 'package': package, 'import_cache': str(self.cache),
        }
        if verify:
            verify_files(self.run, inventory)
            if not file_matches(self.run / INVENTORY, desired['inventory_sha256']):
                raise ValueError('run preparation stamp differs from the selected inventory')
            print(f'Verified persistent Show 26 run: {prep.plain_path(self.run)}')
        else:
            self.publish(generation, inventory, old[1] if old else None, active, desired, transfer)
            if fetch is not None:
                print(f'import: done {card_count} cards', flush=True)

    def prepare_art(self, active, transfer, verify):
        from carry_cards26 import CONTENT, prepare_textures

        selected = active['art_key'] if active is not None else None
        legacy = transfer.source / 'card-art' if transfer is not None else None
        legacy_raw = transfer.source_package / CONTENT / 'card-art' if transfer is not None else None
        key, counts = prepare_textures(
            prep.extended_path(self.cache), selected, legacy, legacy_raw=legacy_raw,
            app_identity=[prep.TITLE, prep.VERSION, prep.EBOOT_SHA256], verify=verify,
        )
        if transfer is not None and transfer.card_cache is not None:
            transfer.card_cache['textures'] = counts
        return key

    def publish(self, generation, inventory, old, active, desired, transfer):
        if active:
            old_names = set(old['files']) | set(old['junctions'])
            new_names = set(inventory['files']) | set(inventory['junctions'])
            changed = {
                name for name, digest in inventory['files'].items()
                if not file_matches(entry(self.run, name), digest)
            }
            changed.update(name for name, target in inventory['junctions'].items()
                           if not junction_matches(entry(self.run, name), target))
            if not file_matches(self.run / INVENTORY, desired['inventory_sha256']):
                changed.add(INVENTORY)
            removed = old_names - new_names
            if not shader_caches_compatible(self.run, generation, old, inventory, changed):
                removed.update(('_PipelineCache', 'peer/_PipelineCache'))
            removed = {name for name in removed if exists(entry(self.run, name))}
            required_dirs = set(inventory['directories'])
            for name in changed:
                required_dirs.update(part.as_posix() for part in Path(name).parents if part.parts)
            directories = []
            for name in sorted(required_dirs):
                path = entry(self.run, name)
                if not exists(path):
                    directories.append('run/' + name)
                elif is_reparse(path) or not path.is_dir():
                    raise ValueError(f'expected a local prepared directory at {path}')
            if not changed and not removed and not directories:
                if any(active.get(name) != value for name, value in desired.items()):
                    atomic_record(self.selection_path, {**desired, 'transaction': uuid.uuid4().hex})
                    print(f'Selected persistent Show 26 package: {prep.plain_path(self.run)}')
                else:
                    print(f'Already prepared and verified: {prep.plain_path(self.run)}')
                return
        with tempfile.TemporaryDirectory(prefix='.s-', dir=self.prepared) as temp:
            scratch = Path(temp) / 's'
            new = scratch / 'new'
            new.mkdir(parents=True)
            if active:
                (new / 'run').mkdir()
                for name in sorted(changed):
                    materialize(new / 'run', name, generation, inventory)
                actions = [('run/' + name, exists(entry(self.run, name)), name in changed)
                           for name in sorted(changed | removed)]
            else:
                staged = new / 'run'
                for name in inventory['directories']:
                    (staged / name).mkdir(parents=True, exist_ok=True)
                for name in (*inventory['files'], *inventory['junctions'], INVENTORY):
                    materialize(staged, name, generation, inventory)
                if transfer is not None:
                    transfer.collect(staged)
                    transfer.legacy_cleanup = cleanup_inventory(transfer)
                    transfer.write_receipt(staged)
                    transfer.check_unchanged()
                actions, directories = [('run', empty_destination(self.run), True)], []
            self.switch(scratch, actions, directories, desired)
        print(f'Selected persistent Show 26 run: {prep.plain_path(self.run)}')
