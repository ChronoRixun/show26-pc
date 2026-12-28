"""Copy a Road to the Show career saved by the Switch version of MLB The Show 26 into this port's save folder.

The Switch and PS5 versions store a career the same way: one zlib stream (SAVE_000) that unpacks to the same tables.
Only the small files around it differ. The Switch keeps the title and a SHA-256 of SAVE_000 together in SAVEINFO;
the PS5 version keeps the title in TITLE and the hash in META. This tool checks the Switch files and writes a NEW
career slot with TITLE, META and an unchanged copy of SAVE_000. It never changes or replaces an existing slot (a
career that is already there is skipped), and it leaves settings, audio and every other kind of save alone.

Usage:
    switch_save26.py check <Switch CARR folder or the folder that holds them>
    switch_save26.py convert <Switch CARR folder or the folder that holds them> <port savedata folder>
    switch_save26.py --json check|convert ...    one JSON line for the launcher; exit code 0 or 1 as without it
"""
import argparse
import hashlib
import json
import os
import re
import sys
import zlib
from pathlib import Path

SLOT = re.compile(r'CARR[0-9A-F]{16}')
INFO_SIZE = 168            # 128 bytes title, 8 bytes time, 32 bytes SHA-256 of SAVE_000
TITLE_SIZE = 128
MAX_PACKED = 32 << 20      # Switch careers seen: 2.1 and 3.2 MB packed
CAREER_SIZE = 34_201_600   # unpacked size of every Show 26 career, Switch and PS5
CAREER_HEAD = b'LE90\xa6\x9a\x00\x00[DESC]'
# SHA-256 over each [DESC]..[DATA] table description with its offset. The same for both Switch careers we have seen
# and for a career written by this port (PPSA30630 01.018.000).
LAYOUT_SHA256 = '2b977fcd8aa176d09448eace3d4d1a04c4010dbfaa3380d99b66353c49bc94e1'


class SaveError(Exception):
    """The files are not a Show 26 career this tool can copy."""


def layout_hash(career):
    digest, found = hashlib.sha256(), 0
    for match in re.finditer(rb'\[DESC\]', career):
        end = career.find(b'[DATA]', match.start())
        if end < 0:
            raise SaveError('a table description has no data block')
        digest.update(match.start().to_bytes(8, 'little'))
        digest.update(career[match.start():end])
        found += 1
    return found, digest.hexdigest()


def unpack(packed):
    stream = zlib.decompressobj()
    try:
        career = stream.decompress(packed, CAREER_SIZE + 1)
    except zlib.error as error:
        raise SaveError(f'SAVE_000 is not a valid packed save ({error})') from None
    if len(career) != CAREER_SIZE or not stream.eof or stream.unconsumed_tail or stream.unused_data:
        raise SaveError(f'SAVE_000 does not unpack to exactly {CAREER_SIZE:,} bytes')
    return career


def read_switch_career(folder, layout=None):
    """Check one Switch CARR folder and return (title bytes, SHA-256 bytes, packed SAVE_000)."""
    folder = Path(folder)
    if not SLOT.fullmatch(folder.name):
        raise SaveError(f'{folder.name} is not a career folder (CARR and 16 hex digits)')
    info_path, save_path = folder / 'SAVEINFO', folder / 'SAVE_000'
    if not info_path.is_file() or not save_path.is_file():
        raise SaveError(f'{folder.name} needs SAVEINFO and SAVE_000')
    if info_path.stat().st_size != INFO_SIZE:
        raise SaveError(f'{folder.name}/SAVEINFO is not {INFO_SIZE} bytes')
    if not 0 < save_path.stat().st_size <= MAX_PACKED:
        raise SaveError(f'{folder.name}/SAVE_000 is empty or larger than {MAX_PACKED >> 20} MB')
    info, packed = info_path.read_bytes(), save_path.read_bytes()
    digest = info[-32:]
    if hashlib.sha256(packed).digest() != digest:
        raise SaveError(f'{folder.name}: SAVE_000 does not match the hash in SAVEINFO (damaged or changed)')
    title = info[:TITLE_SIZE].split(b'\0', 1)[0]
    if not title or any(byte < 32 for byte in title):
        raise SaveError(f'{folder.name}: the title in SAVEINFO is empty or not text')
    career = unpack(packed)
    if not career.startswith(CAREER_HEAD):
        raise SaveError(f'{folder.name}: not a Road to the Show career in the expected format')
    blocks, found = layout_hash(career)
    if blocks != 3 or found != (layout or LAYOUT_SHA256):
        raise SaveError(f'{folder.name}: the career tables differ from this game version')
    return title, digest, packed


def careers(source):
    source = Path(source)
    if SLOT.fullmatch(source.name):
        return [source]
    found = sorted(path for path in source.iterdir() if path.is_dir() and SLOT.fullmatch(path.name))
    if not found:
        raise SaveError(f'no career folder (CARR...) in {source}')
    return found


def check_target(savedata, name):
    """Return (target, staging) for a new slot; raise if anything is in the way. Writes nothing."""
    savedata = Path(savedata)
    if not savedata.is_dir():
        raise SaveError(f'{savedata} is not a folder (the port creates it after the game has saved once)')
    target, staging = savedata / name, savedata / f'.{name}.partial'
    if target.exists():
        raise SaveError(f'{name} already exists in {savedata}')
    if staging.exists():
        raise SaveError(f'{staging.name} is left from an earlier attempt; remove it first')
    return target, staging


def write_slot(savedata, name, title, digest, packed):
    """Write a new slot folder; fail without touching anything if it exists. Returns the new folder."""
    target, staging = check_target(savedata, name)
    staging.mkdir()
    for file, data in (('TITLE', title + b'\0'), ('META', digest), ('SAVE_000', packed)):
        with open(staging / file, 'xb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    os.rename(staging, target)  # fails if the target appeared meanwhile
    return target


def run(command, source, savedata, say):
    """Check or convert. Returns (rows, error); each row is a dict for one career with its result."""
    rows, checked = [], []
    try:
        for folder in careers(source):
            title, digest, packed = read_switch_career(folder)
            rows.append({'slot': folder.name, 'title': title.decode('utf-8', 'replace'), 'bytes': len(packed), 'result': 'ok'})
            checked.append((rows[-1], title, digest, packed))
        for row in rows:
            say(f'OK {row["slot"]}: {row["title"]} ({row["bytes"]:,} bytes)')
        if command == 'check':
            return rows, None
        for row, _, digest, _ in checked:  # look at every slot before the first one is written
            row['result'] = 'not-added'
            target = Path(savedata) / row['slot']
            if target.exists():
                same = (target / 'META').is_file() and (target / 'META').read_bytes() == digest
                row['result'] = 'already-there' if same else 'different-save-there'
                say(f'Already there, not changed: {row["slot"]}' + ('' if same else ' (the save there is a different one)'))
            else:
                check_target(savedata, row['slot'])
        for row, title, digest, packed in checked:
            if row['result'] == 'not-added':
                target = write_slot(savedata, row['slot'], title, digest, packed)
                row['result'] = 'added'
                say(f'Added {target}')
    except (SaveError, OSError) as error:
        return rows, str(error)
    added = sum(row['result'] == 'added' for row in rows)
    say(f'Done: {added} added, {len(rows) - added} already there.')
    return rows, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--json', action='store_true', help='print one JSON line with the result (for the launcher)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check').add_argument('source')
    convert = sub.add_parser('convert')
    convert.add_argument('source')
    convert.add_argument('savedata')
    args = parser.parse_args(argv)
    rows, error = run(args.command, args.source, getattr(args, 'savedata', None), (lambda text: None) if args.json else print)
    if args.json:
        print(json.dumps({'schema': 1, 'command': args.command, 'ok': error is None, 'error': error, 'careers': rows}))
    elif error is not None:
        added = [row['slot'] for row in rows if row['result'] == 'added']
        if added:
            print(f'Stopped: {error}. Already added: {", ".join(added)}. The other careers were not added.', file=sys.stderr)
        else:
            print(f'Not converted: {error}. No career was added.', file=sys.stderr)
    return 0 if error is None else 1


if __name__ == '__main__':
    sys.exit(main())
