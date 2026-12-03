"""Carry validated optional card content between Windows packages."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
import zlib

from card_art26 import IMAGE_FIELD, IMAGE_ROOT, MAX_IMAGE, is_webp
from card_art_runtime import publisher_texture
from card_import26 import ITEMS_FILE, RAW_ARCHIVE, UUID, digest, encode, read_archived_catalogue, write_atomic
from carry26 import pin_directory, pin_path, stream


CONTENT = Path('server/content/PPSA30630')
MANIFEST = 'manifest.json'
MAX_METADATA = 16 * 1024**2
MAX_CATALOGUE = 64 * 1024**2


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


def carry_catalogue(source, target, counts):
    with ExitStack() as handles:
        # Preserve a catalogue that the new package already has, including
        # when making another run in the same package.
        if pin_path(handles, target / source.name, allow_absent=True) == target / source.name:
            return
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
        _, cards, pages, _, _ = read_archived_catalogue(payloads[archive], checksums, lambda _: None)
        if (manifest['item_count'] != len(cards) or manifest['page_count'] != pages
                or digest(encode(cards)) != checksums[ITEMS_FILE]):
            raise ValueError('catalogue contents disagree with the archived pages')

        pin_path(handles, target, create=True)
        modes = []
        with tempfile.TemporaryDirectory(prefix='.carry-catalogue-', dir=target) as scratch:
            incoming = Path(scratch) / source.name
            incoming.mkdir()
            for name, data in payloads.items():
                modes.append(link_or_copy(source / name, incoming / name, data))
            try:
                incoming.rename(target / source.name)
            except FileExistsError:
                return

    counts['catalogue'] = dict(cards=len(cards), files=len(payloads), bytes=sum(map(len, payloads.values())))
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


def carry_pictures(source, target, textures, counts, report):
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
                    texture = publisher_texture(source_path.stem, data)
                    if source == target:
                        mode = None
                    else:
                        try:
                            mode = link_or_copy(source_path, target / name, data)
                        except FileExistsError:
                            mode = None
                            present, _ = read_picture(files, target / name, None)
                            if present != data:
                                texture = publisher_texture(source_path.stem, present)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                return None, None, None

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
                else:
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
    source = source_package / CONTENT
    target = target_package / CONTENT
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
                    carry_catalogue(cache, target, counts)
                else:
                    carry_pictures(cache, target / name, run / name, counts, report)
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
