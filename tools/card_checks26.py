"""Read-only launcher checks for the public Show 26 card cache."""

from contextlib import ExitStack
from http.client import HTTPException
import json
import sys
from zipfile import BadZipFile
import zlib

import card_art26
import card_import26
import prepare26 as prep
from carry26 import pin_path
from carry_cards26 import (
    MANIFEST, MAX_METADATA, MAX_ZIP, TEXTURE_FORMAT, read_bounded, read_picture,
    texture_inventory, validate_webp, validated_catalogue,
)
from card_art_runtime import publisher_texture
from card_import26 import ITEMS_FILE, digest
from install26 import Install


INVALID = (ValueError, KeyError, TypeError, RecursionError, BadZipFile, EOFError, zlib.error)


def read_manifest(root):
    with ExitStack() as handles:
        pin_path(handles, root)
        record = json.loads(read_bounded(handles, root / MANIFEST, MAX_METADATA))
        if not isinstance(record, dict):
            raise ValueError('invalid card manifest')
        return record


def prepared_index(output, install, handles):
    key = None
    if install:
        active = install.selection(optional=True)
        key = active and active.get('art_key')
        if not key:
            raise FileNotFoundError('no selected card texture generation')
        folder = prep.extended_path(install.cache) / 'textures' / key
    else:
        folder = output / 'card-art'
    pin_path(handles, folder)
    try:
        index = texture_inventory(folder, key=key)
    except FileNotFoundError:
        if install:
            raise
        # Older packages have no inventory. Compare the deterministic ZIP
        # against a conversion in memory, without populating the cache.
        return folder, None
    inputs = index['inputs']
    if (inputs['format'] != TEXTURE_FORMAT
            or inputs['app'] != [prep.TITLE, prep.VERSION, prep.EBOOT_SHA256]):
        raise ValueError('card texture inputs differ')
    return folder, index


def check_texture(folder, index, uuid, record, picture):
    with ExitStack() as handle:
        data = read_bounded(handle, folder / f'{uuid}.zip', MAX_ZIP)
    if index is None:
        if picture is None or data != publisher_texture(uuid, picture):
            raise ValueError('unverified legacy texture')
    elif (digest(data) != index['files'][uuid]
          or index['inputs']['pictures'][uuid] != record['sha256']):
        raise ValueError('card texture differs from its inputs')


def check_pictures(result, selected, rows, art, output, install, progress):
    counts = result['pictures']
    counts['needed'] = len(selected)
    if not selected:
        return
    with ExitStack() as handles:
        pin_path(handles, art, allow_absent=True)
        try:
            files = read_manifest(art)['files']
            if not isinstance(files, dict):
                raise ValueError('invalid picture index')
        except (FileNotFoundError, *INVALID):
            files = {}
        folder = None
        try:
            folder, index = prepared_index(output, install, handles)
            result['prepared'] = 'ok'
        except FileNotFoundError:
            result['prepared'] = 'missing'
        except INVALID:
            result['prepared'] = 'damaged'

        for number, (uuid, url) in enumerate(selected.items(), 1):
            path = art / f'{uuid}.webp'
            record = files.get(path.name)
            picture = None
            try:
                with ExitStack() as handle:
                    data, _ = read_picture(handle, path, record)
                if not record or record['url'] != url:
                    raise ValueError('unverified picture')
                validate_webp(data)
                picture = data
                state = 'present'
            except FileNotFoundError:
                state = 'missing'
            except (OSError, ValueError):
                state = 'damaged'
            counts[state] += 1
            if state != 'present':
                if len(result['items']) < 200:
                    row = rows[uuid]
                    name = f"{row['name']} ({row['series']} {row['ovr']})"
                    result['items'].append(dict(card=name, state=state))
                else:
                    result['items_truncated'] = True
            if folder is not None:
                try:
                    check_texture(folder, index, uuid, record, picture)
                except FileNotFoundError:
                    if result['prepared'] == 'ok':
                        result['prepared'] = 'missing'
                except (OSError, *INVALID):
                    result['prepared'] = 'damaged'
            if number % 100 == 0 or number == len(selected):
                progress(f'verify: pictures {number}/{len(selected)}')


def verify_cards(cards, art, dump, output, install):
    stop = output / 'launch.stop'
    # Play may have left a stop file from a previous session.
    initial = stop.stat().st_mtime_ns if stop.exists() else None

    def progress(message):
        if stop.exists() and stop.stat().st_mtime_ns != initial:
            raise KeyboardInterrupt
        print(message, flush=True)

    result = dict(schema=1, list='missing', list_date=None, cards=0, prepared=None, items=[],
                  pictures=dict(needed=0, present=0, missing=0, damaged=0))
    progress('verify: card list')
    try:
        with ExitStack() as handles:
            manifest = read_manifest(cards)
            date = manifest['fetched_utc']
            if not isinstance(date, str) or not date:
                raise ValueError('invalid list date')
            result['list_date'] = date
            pin_path(handles, cards)
            payloads, count = validated_catalogue(cards, handles)
            urls = card_art26.catalogue_urls(cards)
    except FileNotFoundError:
        return result
    except INVALID:
        result['list'] = 'damaged'
        return result
    result.update(list='ok', cards=count)
    # Carried catalogues may lack a mapping report. Use the current dump
    # even when an older report was left behind by an interrupted refresh.
    records = json.loads(payloads[ITEMS_FILE])
    mapping = card_import26.mapping_report(records, dump.resolve() / 'FRONTEND' / 'STATS')
    selected = prep.selected_pictures(mapping, urls)
    check_pictures(result, selected, {row['uuid']: row for row in records}, art, output, install, progress)
    return result


def check_cards(args):
    try:
        install = None
        if args.import_cache is None:
            cards, art = card_import26.CARD_ROOT, card_art26.ART_ROOT
        else:
            install = Install(args.output, args.import_cache)
            cache = prep.extended_path(install.cache)
            cards, art = cache / 'cards', cache / 'card-art'
        if args.check_new_cards:
            try:
                manifest = read_manifest(cards)
            except FileNotFoundError:
                manifest = dict(item_count=0, fetched_utc=None, series_metadata={})
            result = card_import26.check_new_cards(manifest)
            attention = result['new_cards'] or result['series_changed']
        else:
            result = verify_cards(cards, art, args.dump, prep.extended_path(args.output), install)
            pictures = result['pictures']
            attention = (result['list'] != 'ok' or pictures['present'] != pictures['needed']
                         or result['prepared'] not in ('ok', None))
        print(json.dumps(result, separators=(',', ':')), flush=True)
        return 3 if attention else 0
    except KeyboardInterrupt:
        print('Card check canceled.', file=sys.stderr)
    except (OSError, HTTPException, ImportError, *INVALID) as error:
        print(f'Card check failed: {error}', file=sys.stderr)
    return 1
