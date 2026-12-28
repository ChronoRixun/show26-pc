"""Carry validated optional card content between Windows packages."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
import zlib

from card_art26 import IMAGE_FIELD, IMAGE_ROOT, MAX_IMAGE, is_webp
from card_art_runtime import MAX_ZIP, publisher_texture, read_texture_webp, web_binding
from card_import26 import ITEMS_FILE, RAW_ARCHIVE, UUID, digest, encode, read_archived_catalogue, write_atomic
from carry26 import pin_directory, pin_path, stream


CONTENT = Path('server/content/PPSA30630')
MANIFEST = 'manifest.json'
MAX_METADATA = 16 * 1024**2
MAX_CATALOGUE = 64 * 1024**2
TEXTURE_FORMAT = 1  # Increment when the publisher texture recipe or game-facing ZIP format changes.
TEXTURE_INVENTORY = 'inventory.json'


def read_bounded(stack, path, limit):
    file, _ = stack.enter_context(stream(path, allow_hardlinks=True))
    data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError('card cache file exceeds size limit')
    return data


def write_new(target, data):
    # A complete file becomes visible in one step. On Windows rename refuses
    # an existing name, including one created by another setup or fetch.
    file = tempfile.NamedTemporaryFile(dir=target.parent, prefix='.carry-', delete=False)
    scratch = Path(file.name)
    try:
        with file:
            file.write(data)
        scratch.rename(target)
    finally:
        scratch.unlink(missing_ok=True)


def link_or_copy(source, target, data):
    # The source stays open without write or delete sharing through this step.
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        write_new(target, data)
        return 'copied'
    return 'linked'


def copy_file(source, target, data):
    write_new(target, data)
    return 'copied'


def validated_catalogue(source, handles):
    payloads = {MANIFEST: read_bounded(handles, source / MANIFEST, MAX_METADATA)}
    manifest = json.loads(payloads[MANIFEST])
    archive = manifest['raw_archive']
    if not RAW_ARCHIVE.fullmatch(archive):
        raise ValueError('invalid catalogue archive name')
    checksums = manifest['sha256']
    for name in (archive, ITEMS_FILE):
        data = read_bounded(handles, source / name, MAX_CATALOGUE)
        if digest(data) != checksums[name]:
            raise ValueError('catalogue checksum mismatch')
        payloads[name] = data
    _, cards, pages, series, _, issues = read_archived_catalogue(payloads[archive], checksums, lambda _: None)
    if (manifest['item_count'] != len(cards) or manifest['page_count'] != pages
            or manifest['series_metadata'] != series
            or manifest.get('unknown_series', {}) != issues['unknown_series']
            or manifest.get('skipped_cards', []) != issues['skipped_cards']
            or digest(encode(cards)) != checksums[ITEMS_FILE]):
        raise ValueError('catalogue contents disagree with the archived pages')
    return payloads, len(cards)


def carry_catalogue(source, target, counts, publish=link_or_copy):
    with ExitStack() as handles:
        # Preserve a catalogue that the new package already has, including
        # when making another run in the same package.
        if pin_path(handles, target / source.name, allow_absent=True) == target / source.name:
            return
        payloads, count = validated_catalogue(source, handles)

        pin_path(handles, target, create=True)
        modes = []
        with tempfile.TemporaryDirectory(prefix='.carry-catalogue-', dir=target) as scratch:
            incoming = Path(scratch) / source.name
            incoming.mkdir()
            for name, data in payloads.items():
                modes.append(publish(source / name, incoming / name, data))
            try:
                incoming.rename(target / source.name)
            except FileExistsError:
                return

    counts['catalogue'] = dict(cards=count, files=len(payloads), bytes=sum(map(len, payloads.values())))
    for mode in modes:
        counts[mode] += 1


def read_picture(stack, path, record):
    data = read_bounded(stack, path, MAX_IMAGE)
    if not is_webp(data):
        raise ValueError('invalid WebP')
    metadata = dict(url=f'{IMAGE_ROOT}{path.stem}-baked-lg.webp', size=len(data), sha256=digest(data))
    if record is not None and (not isinstance(record, dict)
                               or any(record.get(key) != value for key, value in metadata.items())):
        raise ValueError('picture disagrees with the source manifest')
    return data, metadata


def validate_webp(data, *, size=None):
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data), formats=('WEBP',)) as image:
            if max(image.size) > 4096 or image.n_frames != 1 or (size is not None and image.size != (size, size)):
                raise ValueError('unexpected cached card image geometry')
            image.load()
    except (Image.DecompressionBombError, SyntaxError, OSError) as error:
        raise ValueError('unreadable cached card image') from error


def carry_pictures(source, target, textures, counts, report, publish=link_or_copy):
    from PIL import Image

    previous = {}
    with ExitStack() as handles:
        try:
            with ExitStack() as manifest_handle:
                index = json.loads(read_bounded(manifest_handle, source / MANIFEST, MAX_METADATA))['files']
                if not isinstance(index, dict):
                    raise ValueError('invalid picture index')
                previous = index
        except FileNotFoundError:
            pass  # An interrupted fetch can leave complete, unindexed WebPs.
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            counts['skipped'] += 1
            report('card carry: skipped an unreadable or invalid picture manifest')

        names = {path.name for path in source.iterdir()} | previous.keys()
        names = sorted(name for name in names if name.endswith('.webp') and UUID.fullmatch(name[:-5]))
        if not names:
            return
        pin_path(handles, target, create=True)

        def carry_one(name):
            try:
                with ExitStack() as files:
                    source_path = source / name
                    record = previous.get(name)
                    if name in previous and not isinstance(record, dict):
                        raise ValueError('invalid picture index entry')
                    data, metadata = read_picture(files, source_path, record)
                    if textures is None:
                        validate_webp(data)
                    else:
                        texture = publisher_texture(source_path.stem, data)
                    if source == target:
                        mode = None
                    else:
                        try:
                            mode = publish(source_path, target / name, data)
                        except FileExistsError:
                            mode = None
                            present, _ = read_picture(files, target / name, None)
                            if textures is not None and present != data:
                                texture = publisher_texture(source_path.stem, present)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                return None, None, None

            if textures is None:
                return mode, metadata, 0
            try:
                textures.mkdir(exist_ok=True)
                write_atomic(textures / (source_path.stem + '.zip'), texture)
            except OSError:
                return mode, metadata, None
            return mode, metadata, len(texture)

        carried = {}
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as workers:
            for name, (mode, metadata, size) in zip(names, workers.map(carry_one, names)):
                if mode is not None:
                    counts[mode] += 1
                    carried[name] = metadata
                if size is None:
                    counts['skipped'] += 1
                elif textures is not None:
                    counts['textures']['files'] += 1
                    counts['textures']['bytes'] += size

        pictures = counts['pictures']
        pictures.update(files=len(carried), bytes=sum(record['size'] for record in carried.values()))
        if carried:
            # Keep an existing index. The fetcher validates unindexed pictures
            # and includes them in its next atomic checkpoint.
            try:
                write_new(target / MANIFEST, encode(dict(image_field=IMAGE_FIELD, files=carried, failures={})))
            except FileExistsError:
                pass


def carry_cache(source_package, target_package, run, report=print):
    return carry_content(source_package / CONTENT, target_package / CONTENT, run / 'card-art', report)


def import_legacy_cache(source_package, cache, report=print):
    return carry_content(source_package / CONTENT, cache, None, report, publish=copy_file)


def verified_catalogue_path(source, handles, *, optional=False):
    try:
        pin_path(handles, source)
        validated_catalogue(source, handles)
        return source / ITEMS_FILE
    except FileNotFoundError:
        if optional or not source.exists():
            return None
        raise ValueError('incomplete imported catalogue') from None
    except (ValueError, KeyError, TypeError, RecursionError, BadZipFile, EOFError, zlib.error):
        if optional:
            return None
        raise ValueError('invalid imported catalogue') from None


def carry_content(source, target, textures, report, publish=link_or_copy):
    counts = {
        'catalogue': dict(cards=0, files=0, bytes=0), 'pictures': dict(files=0, bytes=0),
        'textures': dict(files=0, bytes=0), 'linked': 0, 'copied': 0, 'skipped': 0,
    }
    for name in ('cards', 'card-art'):
        cache = source / name
        with ExitStack() as handles:
            try:
                pin_path(handles, cache)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                counts['skipped'] += 1
                report(f'card carry: skipped linked or unreadable {name} directory')
                continue
            try:
                if name == 'cards':
                    carry_catalogue(cache, target, counts, publish)
                else:
                    carry_pictures(cache, target / name, textures, counts, report, publish)
            except (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError,
                    ImportError, BadZipFile, RuntimeError, EOFError, zlib.error):
                counts['skipped'] += 1
                report(f'card carry: skipped incomplete, invalid or unavailable {name} data')

    if not any((counts['catalogue']['files'], counts['pictures']['files'],
                counts['textures']['files'], counts['skipped'])):
        return None
    report(f'card carry: {counts["catalogue"]["cards"]} cards, {counts["pictures"]["files"]} pictures, '
           f'{counts["textures"]["files"]} texture ZIPs, {counts["linked"]} files linked, '
           f'{counts["copied"]} copied, {counts["skipped"]} skipped')
    return counts


def picture_inventory(root):
    with ExitStack() as directories:
        if pin_path(directories, root, allow_absent=True) != root:
            return {}
        try:
            with ExitStack() as handle:
                record = json.loads(read_bounded(handle, root / MANIFEST, MAX_METADATA))
                manifest = record.get('files') if isinstance(record, dict) else None
        except FileNotFoundError:
            record = {}
            manifest = {}
        if not isinstance(manifest, dict):
            raise ValueError('invalid imported picture manifest')
        pictures = {}
        for path in sorted(root.iterdir()):
            if path.suffix != '.webp' or not UUID.fullmatch(path.stem):
                continue
            # A completed fetch selects the current roster. Old WebPs can
            # remain for future use without joining the new generation.
            if 'totals' in record and path.name not in manifest:
                continue
            with ExitStack() as handle:
                _, metadata = read_picture(handle, path, manifest.get(path.name))
            pictures[path.stem] = metadata['sha256']
        return pictures


def texture_inventory(folder, *, key=None, verify=False):
    with ExitStack() as handles:
        pin_path(handles, folder)
        index = json.loads(read_bounded(handles, folder / TEXTURE_INVENTORY, MAX_METADATA))
        try:
            if ((key is not None and digest(encode(index['inputs'])) != key)
                    or index['inputs']['pictures'].keys() != index['files'].keys()):
                raise ValueError(f'invalid texture inventory in {folder}')
        except (KeyError, TypeError, AttributeError):
            raise ValueError(f'invalid texture inventory in {folder}') from None
        if verify:
            if {path.stem for path in folder.glob('*.zip')} != set(index['files']):
                raise ValueError(f'prepared card ZIPs differ from the inventory in {folder}')
            for uuid, expected in index['files'].items():
                with ExitStack() as handle:
                    data = read_bounded(handle, folder / f'{uuid}.zip', MAX_ZIP)
                if digest(data) != expected:
                    raise ValueError(f'prepared card texture differs: {uuid}')
    return index


def matching_texture(folder, index, uuid, checksum):
    if not index or index['inputs']['pictures'].get(uuid) != checksum:
        return None
    try:
        with ExitStack() as handle:
            data = read_bounded(handle, folder / f'{uuid}.zip', MAX_ZIP)
        if digest(data) == index['files'][uuid]:
            return data
    except (FileNotFoundError, ValueError):
        pass
    return None


def refresh_textures(art, folder, pictures, app_identity, *, repair=False):
    """Update a package folder or repair individual files in an existing generation."""
    inputs = dict(format=TEXTURE_FORMAT, app=app_identity, pictures=pictures)
    with ExitStack() as handles:
        pin_path(handles, folder, create=True)
        try:
            index = texture_inventory(folder)
            if any(index['inputs'].get(k) != inputs[k] for k in ('app', 'format')):
                index = None
        except (FileNotFoundError, ValueError, RecursionError):
            index = None
        checksums = {}
        # A package has no generation switch. Save conversion progress
        # periodically so a stopped first run can reuse completed ZIPs.
        def checkpoint():
            known = {uuid: pictures[uuid] for uuid in checksums}
            write_atomic(folder / TEXTURE_INVENTORY, encode(dict(inputs=dict(inputs, pictures=known), files=checksums)))

        rendered = 0
        for uuid, checksum in pictures.items():
            data = matching_texture(folder, index, uuid, checksum)
            if data is None:
                with ExitStack() as handle:
                    picture = read_bounded(handle, art / f'{uuid}.webp', MAX_IMAGE)
                if digest(picture) != checksum:
                    raise ValueError(f'imported picture changed during preparation: {uuid}')
                data = publisher_texture(uuid, picture)
                write_atomic(folder / f'{uuid}.zip', data)
                rendered += 1
            checksums[uuid] = digest(data)
            if not repair and rendered == 100:
                checkpoint()
                rendered = 0
        updated = dict(inputs=inputs, files=checksums)
        if index != updated:
            write_atomic(folder / TEXTURE_INVENTORY, encode(updated))


def prepare_textures(cache, selected, legacy, *, app_identity, legacy_raw=None, verify=False, report=print):
    pictures = picture_inventory(cache / 'card-art')
    art_inputs = {'format': TEXTURE_FORMAT, 'app': app_identity, 'pictures': pictures}
    key = digest(encode(art_inputs)) if pictures else None
    counts = {'files': 0, 'bytes': 0, 'reused': 0}
    if verify and key != selected:
        raise ValueError('selected card textures do not match the imported pictures')
    if key is None:
        return None, counts
    root = cache / 'textures'
    folder = root / key
    with ExitStack() as handles:
        if pin_path(handles, folder, allow_absent=True) == folder:
            try:
                texture_inventory(folder, key=key, verify=True)
            except (FileNotFoundError, ValueError, RecursionError):
                if verify:
                    raise
                refresh_textures(cache / 'card-art', folder, pictures, app_identity, repair=True)
                texture_inventory(folder, key=key, verify=True)
            return key, counts
        if verify:
            raise ValueError('selected card textures are missing')
        previous = root / selected if selected is not None else None
        index = None
        if previous is not None:
            try:
                index = texture_inventory(previous, key=selected)
            except (FileNotFoundError, ValueError, RecursionError):
                pass
        if index and any(index['inputs'].get(name) != art_inputs[name] for name in ('format', 'app')):
            index = None
        if legacy is not None:
            try:
                pin_path(handles, legacy)
                pin_path(handles, legacy_raw)
            except (OSError, ValueError):
                legacy = None
        pin_path(handles, root, create=True)
        with tempfile.TemporaryDirectory(prefix='.textures-', dir=root) as temp:
            draft = Path(temp) / key
            draft.mkdir()

            def package(uuid):
                reused = False
                name = f'{uuid}.zip'
                data = matching_texture(previous, index, uuid, pictures[uuid])
                if data is not None:
                    link_or_copy(previous / name, draft / name, data)
                    return digest(data), len(data), True
                if legacy is not None:
                    try:
                        with ExitStack() as file:
                            source_path = legacy_raw / f'{uuid}.webp'
                            archive_path = legacy / name
                            source = read_bounded(file, source_path, MAX_IMAGE)
                            if digest(source) != pictures[uuid]:
                                raise ValueError('legacy texture has different imported picture bytes')
                            candidate = read_bounded(file, archive_path, MAX_ZIP)
                            if archive_path.stat().st_mtime_ns < source_path.stat().st_mtime_ns:
                                raise ValueError('legacy texture predates its imported picture')
                        validate_webp(read_texture_webp(candidate, web_binding(uuid)), size=256)
                        data = candidate
                        reused = True
                    except (OSError, BadZipFile, ValueError, RuntimeError, SyntaxError, EOFError):
                        pass
                if data is None:
                    with ExitStack() as file:
                        picture = read_bounded(file, cache / 'card-art' / f'{uuid}.webp', MAX_IMAGE)
                    if digest(picture) != pictures[uuid]:
                        raise ValueError(f'imported picture changed during preparation: {uuid}')
                    data = publisher_texture(uuid, picture)
                (draft / name).write_bytes(data)
                return digest(data), len(data), reused

            checksums = {}
            with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as workers:
                for uuid, (checksum, size, reused) in zip(pictures, workers.map(package, pictures)):
                    checksums[uuid] = checksum
                    counts['files'] += 1
                    counts['bytes'] += size
                    counts['reused'] += reused
            write_atomic(draft / TEXTURE_INVENTORY, encode({'inputs': art_inputs, 'files': checksums}))
            draft.rename(folder)
    report(f'Prepared {counts["files"]} local card texture ZIPs ({counts["reused"]} reused)')
    return key, counts
