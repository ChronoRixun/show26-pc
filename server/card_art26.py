"""Cache one full-size publisher card picture per imported Show 26 card."""

import argparse
import json
import shutil
import sys
import time
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener
from zipfile import ZipFile

from card_import26 import CARD_ROOT, ITEMS_FILE, UUID, NoRedirect, digest, encode, write_atomic


ART_ROOT = CARD_ROOT.with_name('card-art')
IMAGE_ROOT = 'https://cards.theshow.com/mlb26/'
IMAGE_FIELD = 'baked_img_lg'
MAX_IMAGE = 8 * 1024 * 1024
MIN_FREE = 2 * 1024**3
REQUEST_INTERVAL = 0.51


def catalogue_urls(root):
    manifest = json.loads((root / 'manifest.json').read_bytes())
    items = (root / ITEMS_FILE).read_bytes()
    if digest(items) != manifest['sha256'][ITEMS_FILE]:
        raise ValueError('normalized catalogue checksum mismatch')
    card_ids = {card['uuid'] for card in json.loads(items)}
    if len(card_ids) != manifest['item_count']:
        raise ValueError('normalized catalogue count mismatch')
    archive = root / manifest['raw_archive']
    if digest(archive.read_bytes()) != manifest['sha256'][archive.name]:
        raise ValueError('API archive checksum mismatch')
    # Raw pages retain rejected rows, including rows with unusable UUIDs.
    skipped = {(item['page'], item['row']) for item in manifest.get('skipped_cards', [])}
    urls = {}
    with ZipFile(archive) as source:
        for page in range(1, manifest['page_count'] + 1):
            name = f'items-mlb_card-p{page:03}.json'
            data = source.read(name)
            if digest(data) != manifest['sha256'][name]:
                raise ValueError(f'API page checksum mismatch: {name}')
            for row, card in enumerate(json.loads(data)['items'], 1):
                if (page, row) in skipped:
                    skipped.remove((page, row))
                    continue
                uuid = card['uuid']
                expected = f'{IMAGE_ROOT}{uuid}-baked-lg.webp'
                if (uuid not in card_ids or uuid in urls or not UUID.fullmatch(uuid)
                        or card['type'] != 'mlb_card' or card.get(IMAGE_FIELD) != expected):
                    raise ValueError(f'unexpected card or image URL on page {page}: {uuid}')
                urls[uuid] = card[IMAGE_FIELD]
    if skipped or urls.keys() != card_ids:
        raise ValueError('API archive does not cover the normalized catalogue')
    return urls


def is_webp(data):
    return (20 <= len(data) <= MAX_IMAGE and data[:4] == b'RIFF'
            and int.from_bytes(data[4:8], 'little') + 8 == len(data)
            and data[8:12] == b'WEBP' and data[12:16] in (b'VP8 ', b'VP8L', b'VP8X'))


def retry_delay(value, fallback):
    if value.isdecimal():
        return max(fallback, int(value))
    if value:
        try:
            return max(fallback, parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            pass
    return fallback


class FetchImage:
    def __init__(self):
        self.opener = build_opener(NoRedirect())
        self.last_start = float('-inf')
        self.requests = 0

    def __call__(self, url):
        for attempt in range(3):
            time.sleep(max(0, REQUEST_INTERVAL - (time.monotonic() - self.last_start)))
            self.last_start = time.monotonic()
            self.requests += 1
            delay = 2 ** (attempt + 1)
            try:
                request = Request(url, headers={'User-Agent': 'show-pc-card-import/1.0',
                                                'Accept': 'image/webp'})
                with self.opener.open(request, timeout=30) as response:
                    data = response.read(MAX_IMAGE + 1)
                    if not is_webp(data):
                        raise ValueError('response is not a complete WebP container')
                    return data
            except HTTPError as error:
                error.close()
                delay = retry_delay(error.headers.get('Retry-After', ''), delay)
                if attempt == 2 or error.code not in (408, 425, 429, 500, 502, 503, 504) or delay > 300:
                    raise
            except (URLError, TimeoutError, ConnectionError, HTTPException, ValueError):
                if attempt == 2:
                    raise
            time.sleep(delay)


def collect(output, urls, fetch, report=print, *, validate=None):
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / 'manifest.json'
    try:
        saved = json.loads(manifest_path.read_bytes())
        previous = saved['files']
        pending = saved.get('retry', {})
        if not isinstance(previous, dict) or not isinstance(pending, dict):
            raise ValueError('invalid picture manifest')
    except FileNotFoundError:
        previous, pending = {}, {}
    except (ValueError, TypeError, KeyError, RecursionError):
        # An unreadable index cannot vouch for any existing file.
        previous, pending = {}, {f'{uuid}.webp': True for uuid in urls}
    files, failures = {}, {}
    retry = {}
    manifest = dict(image_field=IMAGE_FIELD, files=files, failures=failures, retry=retry)
    downloaded = reused = consecutive_failures = reused_bytes = downloaded_bytes = 0
    stop_reason = None

    def checkpoint():
        manifest['totals'] = dict(requested=len(urls), saved=len(files), failed=len(failures),
                                  pending=len(urls) - len(files) - len(failures),
                                  bytes=reused_bytes + downloaded_bytes,
                                  downloaded_this_run=downloaded, reused_this_run=reused,
                                  http_requests_this_run=getattr(fetch, 'requests', None))
        manifest['stop_reason'] = stop_reason
        write_atomic(manifest_path, encode(manifest))

    missing = []
    scanned = False
    try:
        for uuid, url in urls.items():
            path = output / f'{uuid}.webp'
            data = path.read_bytes() if path.is_file() and path.stat().st_size <= MAX_IMAGE else b''
            checksum = digest(data) if is_webp(data) else None
            record = dict(url=url, size=len(data), sha256=checksum)
            try:
                if (checksum is None or path.name in pending
                        or previous.get(path.name, record) != record):
                    raise ValueError('missing or changed picture')
                if validate:
                    validate(data)
            except (OSError, ValueError, SyntaxError):
                # Keep rejected files rejected across checkpoints, even if
                # they are still valid WebPs with the wrong content.
                if data:
                    retry[path.name] = True
                missing.append((path, url))
                continue
            reused += 1
            files[path.name] = record
            reused_bytes += len(data)

        scanned = True
        total = len(missing)
        if reused:
            report(f'import: reused {reused} pictures')
        report(f'import: pictures 0/{total} 0 bytes')
        for index, (path, url) in enumerate(missing, 1):
            try:
                data = fetch(url)
                if not is_webp(data):
                    raise ValueError('invalid WebP container')
                if validate:
                    validate(data)
            except (HTTPError, URLError, TimeoutError, ConnectionError, HTTPException, ValueError) as error:
                failures[path.name] = dict(url=url, error=str(error))
                print(f'{path.name}: {error}', file=sys.stderr, flush=True)
                consecutive_failures += 1
                if (isinstance(error, HTTPError) and error.code in (401, 403, 407, 429)
                        or consecutive_failures >= 3):
                    stop_reason = 'publisher access or rate-limit error, or three consecutive failures'
                    break
                continue
            write_atomic(path, data)
            retry.pop(path.name, None)
            consecutive_failures = 0
            downloaded += 1
            downloaded_bytes += len(data)
            files[path.name] = dict(url=url, size=len(data), sha256=digest(data))
            report(f'import: pictures {downloaded}/{total} {downloaded_bytes} bytes')
            if index % 100 == 0:
                checkpoint()
    finally:
        if scanned:
            checkpoint()
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if shutil.disk_usage(ART_ROOT.parent).free < MIN_FREE:
        parser.error('less than 2 GiB free on the destination volume')
    urls = catalogue_urls(CARD_ROOT)
    result = collect(ART_ROOT, urls, FetchImage(), lambda message: print(message, flush=True))
    print(json.dumps(result['totals'], sort_keys=True), flush=True)
    if result['stop_reason']:
        print(result['stop_reason'], file=sys.stderr)
    return int(bool(result['totals']['failed'] or result['totals']['pending']))


if __name__ == '__main__':
    sys.exit(main())
