"""Download and validate the public MLB The Show 26 player catalogue."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from bisect import bisect_right
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


VERSION = 1
SITE = 'https://mlb26.theshow.com'
ITEMS_URL = SITE + '/apis/items.json?type=mlb_card&page={page}'
META_URL = SITE + '/apis/meta_data.json'
CARD_ROOT = Path(__file__).resolve().parent / 'content' / 'PPSA30630' / 'cards'
ITEMS_FILE = 'items-mlb_card.json'
META_FILE = 'meta_data.json'
RARITIES = ('Common', 'Bronze', 'Silver', 'Gold', 'Diamond', 'Red Diamond')
RARITY_THRESHOLDS = (65, 75, 80, 85, 95)
POSITIONS = ('SP', 'RP', 'CP', 'C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH')
UUID = re.compile(r'[a-f0-9]{32}')
RAW_ARCHIVE = re.compile(r'raw-pages-[a-f0-9]{64}\.zip')
MAX_RESPONSE = 2 * 1024 * 1024
MAX_SKIPPED = 50
SERIES_ALIASES = {
    '2026 Topps Chrome Update Series Baseball': '2026 Topps Update Series Baseball',
}

RATINGS = (
    'stamina', 'pitching_clutch', 'bb_per_bf', 'hr_per_bf', 'pitch_velocity',
    'pitch_control', 'pitch_movement', 'contact_left', 'contact_right', 'power_left',
    'power_right', 'plate_vision', 'plate_discipline', 'batting_clutch',
    'bunting_ability', 'drag_bunting_ability', 'hitting_durability', 'fielding_durability',
    'fielding_ability', 'arm_strength', 'arm_accuracy', 'blocking', 'speed',
    'baserunning_ability', 'baserunning_aggression', 'hits_per_bf_left', 'hits_per_bf_right',
    'k_per_bf_left', 'k_per_bf_right', 'reaction_left', 'reaction_right', 'reaction_forward',
    'reaction_back', 'pop_time', 'base_stealing', 'contact_rating', 'power_rating',
    'speed_rating', 'arm_rating', 'fielding_rating', 'catcher_fielding_rating',
    'intangibles_rating',
)
CARD_FIELDS = (
    'series_texture_name', 'series_year', 'set_name', 'is_live_set', 'ui_anim_index',
    'jersey_number', 'age', 'bat_hand', 'throw_hand', 'weight', 'height', 'born',
    'is_hitter', 'two_way', 'is_sellable', 'locations', 'new_rank', 'has_rank_change',
    'current_attributes', 'pitches',
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Fetch:
    def __init__(self, *, attempts=3):
        self.attempts = attempts
        self.opener = build_opener(NoRedirect())
        self.last_request = None

    def __call__(self, url):
        for attempt in range(self.attempts):
            if self.last_request is not None:
                time.sleep(max(0, 1 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            delay = 2 ** (attempt + 1)
            try:
                request = Request(url, headers={'User-Agent': 'show-pc-card-import/1.0',
                                                'Accept': 'application/json'})
                with self.opener.open(request, timeout=30) as response:
                    data = response.read(MAX_RESPONSE + 1)
                if len(data) > MAX_RESPONSE:
                    raise ValueError(f'API response exceeds size limit: {url}')
                return data
            except HTTPError as error:
                if attempt + 1 == self.attempts or (error.code != 429 and error.code < 500):
                    raise
                retry_after = error.headers.get('Retry-After', '')
                if retry_after.isdecimal():
                    delay = max(delay, int(retry_after))
                elif retry_after:
                    try:
                        delay = max(delay, parsedate_to_datetime(retry_after).timestamp() - time.time())
                    except (TypeError, ValueError, OverflowError):
                        pass
                if delay > 300:
                    raise
            except (URLError, TimeoutError, ConnectionError, HTTPException):
                if attempt + 1 == self.attempts:
                    raise
            time.sleep(delay)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def write_atomic(path, data):
    file = tempfile.NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}-', delete=False)
    scratch = Path(file.name)
    try:
        with file:
            file.write(data)
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def read_metadata(data):
    meta = json.loads(data)
    if not isinstance(meta, dict) or not isinstance(meta.get('series'), list):
        raise ValueError('missing series metadata')
    series = {}
    for entry in meta['series']:
        if not isinstance(entry, dict):
            raise ValueError('invalid series metadata')
        name, identifier = entry.get('name'), entry.get('series_id')
        if not isinstance(name, str) or not name.strip() or type(identifier) is not int:
            raise ValueError('invalid series metadata')
        name = name.strip()
        if name in series or identifier in series.values():
            raise ValueError(f'duplicate series metadata: {name}')
        series[name] = identifier
    sets = meta.get('sets')
    if not any(identifier >= 0 for identifier in series.values()):
        raise ValueError('missing usable series metadata')
    if not isinstance(sets, list) or not sets or any(not isinstance(name, str) for name in sets):
        raise ValueError('invalid set metadata')
    return series, sets


def display_series(name, series):
    if name in series:
        if series[name] < 0:
            raise ValueError(f'invalid card series: {name}')
        return name
    # Only borrow a numeric ID. Live eligibility and collections use the
    # original series name. Milestone is also used by local edition cards.
    if name == 'Live':
        raise ValueError('missing Live series metadata')
    alias = SERIES_ALIASES.get(name)
    if alias and series.get(alias, -1) > 0:
        return alias
    if series.get('Milestone', -1) > 0:
        return 'Milestone'
    candidates = [label for label, identifier in series.items()
                  if identifier > 0 and label not in ('All', 'Live')]
    if not candidates:
        raise ValueError(f'no non-Live series ID available for {name}')
    return min(candidates, key=series.get)


class InvalidCard(ValueError):
    """A bad individual value that can be isolated to one catalogue row."""


def normalize(card, series):
    if not isinstance(card, dict) or card.get('type') != 'mlb_card':
        raise ValueError('expected an mlb_card item')
    result = {'type': 'mlb_card'}
    for field in ('name', 'series', 'rarity', 'team', 'team_short_name'):
        value = card.get(field)
        if not isinstance(value, str) or (not value.strip() and field not in ('team', 'team_short_name')):
            raise ValueError(f'invalid {field} on card {card.get("uuid")}')
        result[field] = value.strip()
    if result['rarity'] not in RARITIES:
        raise ValueError(f'unrecognized rarity on {result["name"]}')
    result['series_id'] = series[display_series(result['series'], series)]
    uuid = card.get('uuid')
    if not isinstance(uuid, str) or not UUID.fullmatch(uuid):
        raise InvalidCard('invalid UUID')
    result['uuid'] = uuid
    position = card.get('display_position')
    if not isinstance(position, str) or position.strip() not in POSITIONS:
        raise InvalidCard('invalid primary position')
    result['display_position'] = position.strip()
    ovr = card.get('ovr')
    if type(ovr) is not int or not 0 <= ovr <= 99:
        raise InvalidCard('invalid OVR')
    result['ovr'] = ovr
    secondary = card.get('display_secondary_positions')
    if secondary is None:
        secondary = ''
    if not isinstance(secondary, str):
        raise InvalidCard('invalid secondary positions')
    result['secondary_positions'] = [part.strip() for part in secondary.split(',') if part.strip()]
    if any(part not in POSITIONS for part in result['secondary_positions']):
        raise InvalidCard('invalid secondary positions')
    result.update((field, card[field]) for field in CARD_FIELDS if field in card)
    for field in RATINGS:
        value = card.get(field)
        if value is not None:
            if type(value) is not int or not 0 <= value <= 255:
                raise InvalidCard(f'invalid {field}')
            result[field] = value
    return result


def page_name(number):
    return f'items-mlb_card-p{number:03d}.json'


def read_page(data, page, pagination=None):
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError(f'invalid catalogue page {page}')
    total, size, batch = value.get('total_pages'), value.get('per_page'), value.get('items')
    if (value.get('page') != page or type(total) is not int or not page <= total <= 1000
            or type(size) is not int or size <= 0 or not isinstance(batch, list)
            or not 0 < len(batch) <= size or (page < total and len(batch) != size)
            or (pagination is not None and pagination != (total, size))):
        raise ValueError(f'invalid pagination on catalogue page {page}')
    return total, size, batch


def skip_limit(total):
    # Never round a small or incomplete response up to one allowed skip.
    return min(MAX_SKIPPED, total // 100)


def check_new_cards(manifest, fetch=None):
    fetch = fetch or Fetch(attempts=1)
    local = manifest['item_count']
    if type(local) is not int or local < 0 or not isinstance(manifest['series_metadata'], dict):
        raise ValueError('invalid local catalogue metadata')
    # The public page count includes malformed rows. They are already
    # accounted for, even though they are absent from the playable list.
    skipped = manifest.get('skipped_cards', [])
    if not isinstance(skipped, list) or len(skipped) > skip_limit(local + len(skipped)):
        raise ValueError('invalid skipped card count')
    total, size, batch = read_page(fetch(ITEMS_URL.format(page=1)), 1)
    if total > 1:
        _, _, batch = read_page(fetch(ITEMS_URL.format(page=total)), total, (total, size))
    remote = (total - 1) * size + len(batch)
    series, _ = read_metadata(fetch(META_URL))
    return dict(schema=1, local_cards=local, remote_cards=remote, new_cards=max(0, remote - local - len(skipped)),
                local_list_date=manifest['fetched_utc'], series_changed=series != manifest['series_metadata'])


def report_skipped(skipped, total, report):
    examples = ', '.join(f"{row['name']} ({row['reason']})" for row in skipped[:5])
    noun = 'card' if len(skipped) == 1 else 'cards'
    message = f'import: skipped {len(skipped)} malformed {noun}: {examples}'
    report(message)
    if len(skipped) > skip_limit(total):
        raise ValueError(f'{message} (exceeds 1% or {MAX_SKIPPED} cards)')


def report_unknown_series(cards, series, report):
    unknown = {}
    counts = Counter(card['series'] for card in cards if card['series'] not in series)
    for name, count in counts.items():
        label = display_series(name, series)
        unknown[name] = dict(count=count, shown_as=label, series_id=series[label])
        noun = 'card' if count == 1 else 'cards'
        report(f"import: series not in the site's list: {name} ({count} {noun}), shown as {label}")
    return unknown


def collect(read, report):
    files = {META_FILE: read(META_FILE, META_URL)}
    series, sets = read_metadata(files[META_FILE])
    cards = []
    seen = set()
    skipped = []
    page = 1
    pagination = None
    while pagination is None or page <= pagination[0]:
        filename = page_name(page)
        files[filename] = read(filename, ITEMS_URL.format(page=page))
        total, size, batch = read_page(files[filename], page, pagination)
        pagination = total, size
        for row, entry in enumerate(batch, 1):
            if not isinstance(entry, dict) or entry.get('type') != 'mlb_card':
                raise ValueError(f'expected an mlb_card item on page {page}')
            if (entry.get('set_name') or '') not in sets:
                raise ValueError(f'unrecognized set on {entry.get("name")}: {entry.get("set_name")}')
            uuid = entry.get('uuid')
            if isinstance(uuid, str) and UUID.fullmatch(uuid):
                if uuid in seen:
                    raise ValueError(f'duplicate card {uuid} on page {page}')
                seen.add(uuid)
            try:
                card = normalize(entry, series)
            except InvalidCard as error:
                skipped.append(dict(page=page, row=row, name=entry['name'].strip(), reason=str(error)))
                # Stop early if even a full final page cannot save this run.
                if len(skipped) > skip_limit(total * size):
                    report_skipped(skipped, total * size, report)
                continue
            cards.append(card)
        report(f'import: page {page}/{total}')
        page += 1
    if skipped:
        report_skipped(skipped, len(cards) + len(skipped), report)
    issues = dict(unknown_series=report_unknown_series(cards, series, report), skipped_cards=skipped)
    return files, cards, total, series, sets, issues


def read_archived_catalogue(archive_data, checksums, report):
    with ZipFile(BytesIO(archive_data)) as archive:
        def read(name, _url):
            if archive.getinfo(name).file_size > MAX_RESPONSE:
                raise ValueError('archived API response exceeds size limit')
            data = archive.read(name)
            if digest(data) != checksums.get(name):
                raise ValueError('raw page SHA-256 mismatch')
            return data

        return collect(read, report)


def import_catalogue(root=CARD_ROOT, *, offline=False, fetch=None, report=lambda message: None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / 'manifest.json'
    if offline:
        saved = json.loads(manifest_path.read_bytes())
        archive = saved['raw_archive']
        if not RAW_ARCHIVE.fullmatch(archive):
            raise ValueError('invalid raw archive name')
        archive_data = (root / archive).read_bytes()
        if digest(archive_data) != saved['sha256'][archive]:
            raise ValueError('raw archive SHA-256 mismatch')
        files, cards, pages, series, sets, issues = read_archived_catalogue(archive_data, saved['sha256'], report)
        fetched = saved['fetched_utc']
    else:
        fetch = fetch or Fetch()
        files, cards, pages, series, sets, issues = collect(lambda name, url: fetch(url), report)
        fetched = datetime.now(timezone.utc).isoformat(timespec='seconds')
        buffer = BytesIO()
        with ZipFile(buffer, 'w', ZIP_DEFLATED) as zip_file:
            for name, data in files.items():
                zip_file.writestr(name, data)
        archive_data = buffer.getvalue()
        archive = f'raw-pages-{digest(archive_data)}.zip'
        write_atomic(root / archive, archive_data)

    output = encode(cards)
    manifest = dict(importer_version=VERSION, fetched_utc=fetched, source_url_pattern=ITEMS_URL,
                    metadata_url=META_URL, page_count=pages, item_count=len(cards), raw_archive=archive,
                    sha256={name: digest(data) for name, data in files.items()} | {
                        archive: digest(archive_data), ITEMS_FILE: digest(output)},
                    rarity_counts=Counter(card['rarity'] for card in cards),
                    series_counts=Counter(card['series'] for card in cards),
                    set_counts=Counter(card.get('set_name') or '' for card in cards),
                    series_metadata=series, set_metadata=sets, **issues,
                    rarity_ovr_mismatches=[
                        {field: card[field] for field in ('uuid', 'name', 'rarity', 'ovr')}
                        for card in cards if card['rarity'] != RARITIES[bisect_right(RARITY_THRESHOLDS, card['ovr'])]
                    ])
    write_atomic(root / ITEMS_FILE, output)
    write_atomic(manifest_path, encode(manifest))
    return manifest


def mapping_report(records, roster_source):
    from dd import map_imported_cards

    cards, missed = map_imported_cards(roster_source, records)
    native_ids = {card.imported['uuid']: card.player_id for card in cards.values()}
    rows = []
    for record in records:
        identifier = record['uuid']
        row = {field: record[field] for field in ('uuid', 'name', 'series', 'rarity', 'ovr')}
        if identifier in native_ids:
            row['roster_player_id'] = native_ids[identifier]
        else:
            row['reason'] = missed[identifier]
        rows.append(row)
    return dict(mapped=len(cards), unmapped=len(missed),
                unmapped_by_reason=Counter(missed.values()), rows=rows)


def write_mapping_report(root, roster_source):
    root = Path(root)
    report = mapping_report(json.loads((root / ITEMS_FILE).read_bytes()), roster_source)
    write_atomic(root / 'roster-mapping.json', encode(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='rebuild from the archived raw responses')
    parser.add_argument('--output', type=Path, default=CARD_ROOT, help='catalogue directory')
    parser.add_argument('--roster-source', type=Path, help='LE90 stats directory for a roster-mapping report')
    args = parser.parse_args()
    try:
        manifest = import_catalogue(args.output, offline=args.offline, report=lambda text: print(text, flush=True))
        mapping = write_mapping_report(args.output, args.roster_source) if args.roster_source else None
    except (OSError, ValueError, HTTPException, BadZipFile, KeyError) as error:
        print(f'Card import failed: {error}', file=sys.stderr)
        return 1
    print(f'Validated {manifest["item_count"]} cards from {manifest["page_count"]} pages.')
    print('Rarities:', json.dumps(manifest['rarity_counts'], sort_keys=True))
    print('Series:', json.dumps(manifest['series_counts'], sort_keys=True))
    if mapping is not None:
        print(f'LE90 mapping: {mapping["mapped"]} matched and {mapping["unmapped"]} unmatched.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
