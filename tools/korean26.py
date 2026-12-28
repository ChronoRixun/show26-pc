"""Build a local Show 26 mod pack from the Korean PS5 community translation, version 066.

You supply the community's own ZIP and your own game folder. The pack is made on this PC from both. The ZIP's scripts are never run,
and the game folder is never changed. Commentary captions are not included yet.

korean26.py <MLB26_KR_066_FINAL.zip> <app0> <new pack folder>

When it can't build the pack it ends with 1 and says why on the error stream. The line after the sentence is for programs that call it:
[korean26] reason=WORD, with one of other-version, zip-damaged, game-folder, game-not-original, no-space, target-exists or other. The
words stay the same when a sentence changes; treat a word you don't know as other. The launcher also relies on the three arguments and
on the lines 'Building the Korean translation: 40%'.
"""

import argparse
import base64
import binascii
import errno
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import zipfile

# The one supported release. Its manifest lists the SHA-256 and size of every input, change list and result.
MANIFEST_SHA256 = '8dd647c7366427a5326bcbf76dea0b64f8a46509db6ab3eab4b3ea1ae763b12b'
SKIPPED = {'FILELIST_PS5.BIN', 'ampr_emu.index'}  # the mod runtime makes its own list
CAPTIONS = '.SKX'  # 8.6 GB of sound banks, not supported yet
FONT_LICENSE = 'LICENSE_Galmuri.txt'
TITLE = 'Korean PS5 community translation (통합 한글패치 066)'
CREDITS = '''Korean PS5 community translation for MLB The Show 26 (통합 한글패치 066)
Translation and images: a Korean PS5 community. Thank you.
Korean font: Galmuri by Lee Minseo, SIL Open Font License 1.1, see LICENSE_Galmuri.txt.

This pack was built on this PC from the community's ZIP and your own copy of the game.
It contains parts of the game, so please don't share the pack. Share the community's ZIP instead.

Changed against the community's version: the size of a few short texts, for example the names of the player attributes,
because the game leaves them blank or cuts them off otherwise. No wording was changed.
'''
# Some texts are set to one line and start larger than their box is high. If the first letter doesn't fit, the game steps back one byte; in
# Korean that is the middle of a letter, which it takes for the end of the text. The text is then blank or only its first letter shows,
# and it never shrinks. A smaller start (attribute names) or no fixed line (the others) avoids that; both then shrink as usual.
# File: (offset, before, after) of each byte, SHA-256 of the result.
CORRECTIONS = {
    'PS5/UI/FRONTEND/FRONTEND.PS5': ((
        (0xb48fd0, 0x30, 0x00), (0xb48fd8, 0x30, 0x00),  # names of the player attributes, size 19 to 16
        (0xa2a620, 0x45, 0x05),  # badge "Complete" or "Equipped"
        (0xae49f0, 0x45, 0x05),  # capsule with positions, "New" and states
        (0xab1410, 0x42, 0x02),  # title of a submenu
    ), '6b08798780f86d01b9a6276e6a2638ff2a75f7b3394afffc9128326304a79693'),
    'PS5/UI/GAME/GAME.PS5': ((
        (0x3999d0, 0x45, 0x05),  # "Win", "Loss" and best player after the game
        (0x311940, 0x45, 0x05),  # badge "Complete" in a game
    ), 'b110997c73d85fa1dfc2ee261bc96085918e427e2d76d1354e0aded863a52af5'),
    'PS5/UI/HRDERBY/HRDERBY.PS5': ((
        (0x115e50, 0x62, 0x22), (0x116270, 0x53, 0x13),  # names of the numbers in the Home Run Derby
    ), 'f59670d63bf862fe99e4d8eb41c48eac59b7bde3a4474ca9a447405d31912256'),
}
REVISION = 2  # of the finished files, for the launcher; raise it by 1 whenever they change. A pack without it counts as 1.
CHUNK = 4 * 1024 * 1024
JSON_LIMIT = 128 * 1024 * 1024
SPARE = 512 * 1024 * 1024


class Refused(ValueError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def reason_for(error):
    if isinstance(error, Refused):
        return error.reason
    if isinstance(error, (zipfile.BadZipFile, binascii.Error)):
        return 'zip-damaged'
    if isinstance(error, OSError) and (error.errno == errno.ENOSPC or getattr(error, 'winerror', None) in (39, 112)):
        return 'no-space'
    return 'other'


def safe_name(name):
    path = PurePosixPath(name)
    return (name == path.as_posix() and not path.is_absolute() and '..' not in path.parts and path.parts
            and not any(c in name for c in '\\:<>"|?*') and name.isprintable())


class Patch:
    def __init__(self, archive):
        self.archive = archive
        self.members = {}
        for info in archive.infolist():
            if not info.is_dir() and self.members.setdefault(info.filename, info) is not info:
                raise Refused('zip-damaged', f'the ZIP contains {info.filename} twice')
        found = [name for name in self.members if name.rpartition('/')[2] == 'manifest.json']
        for name in found:
            self.root = name[:-len('manifest.json')]
            if self.members[name].file_size > JSON_LIMIT:
                continue
            data = self.read(self.members[name])
            if hashlib.sha256(data).hexdigest() == MANIFEST_SHA256:
                self.manifest = json.loads(data.decode('utf-8-sig'))
                return
        raise Refused('other-version', 'this is not the supported Korean translation (version 066), or the ZIP was changed')

    def read(self, info):
        if info.flag_bits & 1:
            raise Refused('zip-damaged', 'the ZIP is protected with a password')
        return self.archive.read(info)

    def member(self, name, limit, sha256):
        info = self.members.get(self.root + name)
        if info is None:
            raise Refused('zip-damaged', f'{name} is missing from the ZIP')
        if info.file_size > limit:
            raise Refused('zip-damaged', f'{name} in the ZIP is too large')
        data = self.read(info)
        if hashlib.sha256(data).hexdigest() != sha256:
            raise Refused('zip-damaged', f'{name} in the ZIP is damaged')
        return data

    def files(self):
        return [row for row in self.manifest['files'] if row['file'] not in SKIPPED and not row['file'].upper().endswith(CAPTIONS)]

    def changes(self, row):
        """Return the result as ('data', bytes) and ('copy', offset, length) steps, in order."""
        kind, size = row['kind'], row['output_size']
        record = json.loads(self.member(row['delta'], JSON_LIMIT, row['delta_sha256']).decode('utf-8-sig'))
        if record['file'] != row['file'] or record['output_sha256'] != row['output_sha256']:
            raise ValueError(f'{row["delta"]} belongs to another file')
        if kind == 'image_relayout':
            for step in record['ops']:
                if step['kind'] == 'copy':
                    yield 'copy', int(step['source_offset']), int(step['length'])
                elif step['kind'] == 'data':
                    yield 'data', base64.b64decode(step['data'], validate=True)
                else:
                    raise ValueError(f'{row["delta"]} has an unknown step')
            return
        if kind not in ('image_delta', 'presentation_delta'):
            raise ValueError(f'{row["file"]} has an unknown change type')
        position = 0
        for edit in record['edits']:
            offset, data = int(edit['offset']), base64.b64decode(edit['new'], validate=True)
            if offset < position:
                raise ValueError(f'{row["delta"]} has overlapping changes')
            if offset > position:
                yield 'copy', position, offset - position
            yield 'data', data
            position = offset + len(data)
        if position < size:
            yield 'copy', position, size - position


def write_result(steps, source, target, size, sha256, name):
    """Write one file and accept it only when it is exactly the result the translation's authors made."""
    digest, written = hashlib.sha256(), 0

    def put(data):
        nonlocal written
        written += len(data)
        if written > size:
            raise ValueError(f'{name} became larger than expected')
        digest.update(data)
        output.write(data)

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as output:
        for step in steps:
            if step[0] == 'data':
                put(step[1])
                continue
            _, offset, length = step
            if offset < 0 or length < 1:
                raise ValueError(f'{name} has an invalid change')
            source.seek(offset)
            while length:
                data = source.read(min(length, CHUNK))
                if not data:
                    raise Refused('game-not-original', f'your game file {name} is shorter than the original')
                put(data)
                length -= len(data)
    if written != size or digest.hexdigest() != sha256:
        raise Refused('game-not-original', f'your game file {name} is not the original one, so the translation cannot be applied to it')


def correct(target, name):
    """Change a few bytes of a file that is already known to be the authors' exact result."""
    changes, sha256 = CORRECTIONS[name]
    data = bytearray(target.read_bytes())
    for offset, before, after in changes:
        if data[offset] != before:
            raise ValueError(f'{name} is not as expected at {offset:#x}')
        data[offset] = after
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f'the correction of {name} failed')
    target.write_bytes(data)


def build(archive_path, dump, pack, *, progress=print):
    pack = Path(pack).absolute()
    dump = Path(dump).absolute()
    if pack.exists():
        raise Refused('target-exists', f'choose a new pack folder, this one already exists: {pack}')
    if pack.is_relative_to(dump):
        raise ValueError('choose a pack folder outside the game folder')
    if not (dump / 'PS5').is_dir():
        raise Refused('game-folder', 'choose your PS5 app0 game folder')
    with zipfile.ZipFile(archive_path) as archive:
        patch = Patch(archive)
        rows = patch.files()
        if not all(safe_name(row['file']) and safe_name(row.get('payload', row.get('delta'))) for row in rows):
            raise ValueError('the translation lists an unsafe path')
        total = sum(row['output_size'] for row in rows)
        pack.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(pack.parent).free < total + SPARE:
            raise Refused('no-space', f'not enough free space: about {(total + SPARE) / 2 ** 30:.1f} GB is needed')
        with tempfile.TemporaryDirectory(prefix='.korean-', dir=pack.parent) as scratch:
            draft = Path(scratch) / 'pack'
            draft.mkdir()
            done = shown = 0
            for row in rows:
                name, target = row['file'], draft / row['file']
                if row['kind'] == 'payload':
                    data = patch.member(row['payload'], row['output_size'], row['output_sha256'])
                    write_result([('data', data)], None, target, row['output_size'], row['output_sha256'], name)
                else:
                    original = dump / name
                    if not original.is_file():
                        raise Refused('game-not-original', f'your game folder has no {name}')
                    with original.open('rb') as source:
                        write_result(patch.changes(row), source, target, row['output_size'], row['output_sha256'], name)
                if name in CORRECTIONS:
                    correct(target, name)
                done += row['output_size']
                if (percent := done * 100 // total) >= shown + 10 or done == total:
                    shown = percent
                    progress(f'Building the Korean translation: {percent}%')
            license_info = patch.members.get(patch.root + FONT_LICENSE)
            if license_info is None or license_info.file_size > 1024 * 1024:
                raise Refused('zip-damaged', f'{FONT_LICENSE} is missing from the ZIP')
            (draft / FONT_LICENSE).write_bytes(patch.read(license_info))
            (draft / 'CREDITS.txt').write_text(CREDITS, encoding='utf-8', newline='\n')
            (draft / 'pack.json').write_text(json.dumps({
                'name': TITLE, 'version': '066', 'author': 'Korean PS5 community',
                'description': 'Korean text, subtitles, fonts and menu images. Commentary captions are not included. Built on this PC.',
                'game': 'show26', 'korean26_revision': REVISION,
                'files': [{'path': row['file'], 'source': row['file']} for row in rows],
            }, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
            draft.rename(pack)
    return len(rows), total


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('zip', type=Path, help="the community's MLB26_KR_066_FINAL.zip")
    parser.add_argument('app0', type=Path, help='your original PS5 game folder, only read')
    parser.add_argument('pack', type=Path, help='new folder for the mod pack')
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='backslashreplace')  # a folder name the console cannot show must not stop the import
    try:
        count, total = build(args.zip, args.app0, args.pack, progress=lambda text: print(text, flush=True))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, binascii.Error, zipfile.BadZipFile) as error:
        parser.exit(1, f'Korean translation import failed: {error}\n[korean26] reason={reason_for(error)}\n')
    print(f'Built {count} files, {total / 2 ** 30:.1f} GB: {args.pack}')


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    main()
