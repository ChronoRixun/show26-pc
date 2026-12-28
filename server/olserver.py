"""PPSA30630 loopback startup service, adapted from the Show 23 olserver.

Only binds to 127.0.0.1. The adjacent message table comes from
notes/server/b-services-and-dd.md, Appendix B.
"""

import argparse
import asyncio
import csv
import datetime
import hashlib
import io
import itertools
import json
import os
import re
import ssl
import stat
import struct
import time
import zipfile
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET

from challenge import ChallengeBoard
from card_art_runtime import ArtBundle, PACKAGES, ROUTE as CARD_ART_ROUTE
from card_import26 import ITEMS_FILE
from dd import DDRequestError, DiamondDynasty, LOCAL_ACCOUNT_ID, load_card_records, load_catalogue, load_clubs, load_players
from dd_equipment import EquipmentCatalogue
from dd_showdown_local import cover_textures
from local_ports import BIND, HTTPS_PORT, PORT, bind_conflict_message, is_port_conflict
from player_name import LOCAL_NAME_ENV, validated_player_name

if os.name == 'nt':
    from ctypes import WinDLL, WinError, c_uint32, c_wchar_p, get_last_error

    _overlay_attributes = WinDLL('kernel32', use_last_error=True).GetFileAttributesW
    _overlay_attributes.argtypes = [c_wchar_p]
    _overlay_attributes.restype = c_uint32

TITLE = 'PPSA30630'
ROOT = Path(__file__).resolve().parent
CERTS = ROOT / 'certs'
ACCOUNT_ID = LOCAL_ACCOUNT_ID
USER_NAME = 'ScoutLocal'
AUTH_CODE = 'show26-loopback-only'
# The runtime's second local NP identity (APS5_LOCAL_NP_PLAYER=2), for a second copy on the same PC.
IDENTITIES = {AUTH_CODE: (ACCOUNT_ID, USER_NAME), AUTH_CODE + '-2': (ACCOUNT_ID + 1, USER_NAME + '2')}
ROSTER_SOURCE = ROOT.parent / 'anykyty' / 'run-online' / 'app0' / 'FRONTEND' / 'STATS'
DD_SAVE = ROOT.parent / 'anykyty' / 'run-online' / 'dd-state.json'
CPU_REPORTS = DD_SAVE.parent / 'cpu-reports'
INNING_HEADER = re.compile(r'(?:\^c\d+\^)?Inning (\d+):(?:\^c\d+\^)?')
BATTING_HEADER = re.compile(r'(?:^|\^n\^)[^^\r\n]+? batting\.\s')
HALF_TOTALS = re.compile(r'\^n\^Runs:\s*(\d+)\s+Hits:\s*(\d+)\s+Walks:\s*\d+'
                         r'\s+Errors:\s*(\d+)\s+Pitches:\s*\d+')
ROSTERS = {
    'LIVE_ROSTERS': ('roster_LIVE.dat', ('PLAYERS_LIVE.BIN', 'ROSTERS_LIVE.BIN', 'STATS_LIVE.BIN')),
    'DEFAULT_ROSTERS': ('roster.dat', ('PLAYERS.BIN', 'ROSTERS.BIN', 'STATS.BIN')),
}
with (ROOT / 'ol-messages.csv').open(encoding='utf-8', newline='') as table:
    IDS = {row['name']: int(row['type_id'], 16) for row in csv.DictReader(table)}
NAMES = {value: name for name, value in IDS.items()}


class Writer:
    def __init__(self):
        self.b = bytearray()

    def u8(self, v):
        self.b += struct.pack('<B', v & 0xff)
        return self

    def u16(self, v):
        self.b += struct.pack('<H', v & 0xffff)
        return self

    def u32(self, v):
        self.b += struct.pack('<I', v & 0xffffffff)
        return self

    def u64(self, v):
        self.b += struct.pack('<Q', v & 0xffffffffffffffff)
        return self

    def raw(self, data):
        self.b += data
        return self

    def string(self, s):
        data = s.encode('utf-8') if isinstance(s, str) else bytes(s)
        self.u32(len(data))
        if data:
            n = len(data)
            while n > 0x7f:
                self.b.append((n & 0x7f) | 0x80)
                n >>= 7
            self.b.append(n)
            self.b += data
        return self

    def blob(self, data):
        self.u32(len(data))
        self.b += data
        return self


class Reader:
    def __init__(self, data):
        self.d = data
        self.p = 0

    def left(self):
        return len(self.d) - self.p

    def take(self, n):
        if self.left() < n:
            raise ValueError(f'short read: want {n}, have {self.left()}')
        out = self.d[self.p:self.p + n]
        self.p += n
        return out

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack('<H', self.take(2))[0]

    def u32(self):
        return struct.unpack('<I', self.take(4))[0]

    def u64(self):
        return struct.unpack('<Q', self.take(8))[0]

    def string(self, check_length=False):
        n = self.u32()
        if n == 0:
            return ''
        m, shift = 0, 0
        while True:
            c = self.u8()
            m |= (c & 0x7f) << shift
            shift += 7
            if not c & 0x80:
                break
            if check_length and shift >= 35:    # repeated length must fit the preceding u32
                raise ValueError('unterminated string length')
        if check_length and m != n:
            raise ValueError('mismatched string lengths')
        return self.take(m).decode('utf-8', 'replace')

    def blob(self):
        return self.take(self.u32())


def frame(name, body):
    body = bytes(body.b if isinstance(body, Writer) else body)
    return struct.pack('<II', len(body) + 8, IDS[name]) + body


# Below the frames there is a chunk layer (connection update routine at image offset 0x16ce9d0):
# the byte stream of frames is cut into pieces of at most 0x7fc0 bytes, each sent as
# [0xa5][flags: 2, plus 4 if the piece is LZ4-compressed][u32 length][bytes]. The receiver drops
# the connection on any other first byte or a length above 0x8000.
CHUNK_MAX = 0x7fc0


def chunk(data):
    out = bytearray()
    for i in range(0, len(data), CHUNK_MAX):
        piece = data[i:i + CHUNK_MAX]
        out += b'\xa5\x02' + struct.pack('<I', len(piece)) + piece
    return bytes(out)


def lz4_block_decode(src, limit=0x8000):
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        length = token & 15
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        length += 4
        if offset == 0 or offset > len(out):
            raise ValueError('bad LZ4 offset')
        for _ in range(length):
            out.append(out[-offset])
        if len(out) > limit:
            raise ValueError('LZ4 output too long')
    return bytes(out)


async def read_chunk(reader):
    """One chunk from the wire: (flags, plain bytes)."""
    head = await reader.readexactly(6)
    length = struct.unpack_from('<I', head, 2)[0]
    if head[0] != 0xa5 or head[1] not in (2, 6) or length > 0x8000:
        raise ValueError('invalid chunk header')
    data = await reader.readexactly(length)
    return head[1], (lz4_block_decode(data) if head[1] & 4 else data)


def expiry(hours=24):
    t = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)
    return t.strftime('%Y-%m-%dT%H:%M:%S.00Z')


def auth_ticket(w):
    # expiry, 16 bytes, two blocks (they look like a token and its signature)
    return w.string(expiry()).raw(b'SCOUT-AUTH-TKT01').blob(b'scout-token').blob(b'scout-signature')


def session_ticket(w, account_id=ACCOUNT_ID, user_name=USER_NAME):
    # two 64-bit numbers, name, expiry, 16 bytes, two blocks
    return (w.u64(account_id).u64(account_id).string(user_name).string(expiry())
            .raw(b'SCOUT-SESS-TKT01').blob(b'scout-session').blob(b'scout-signature'))


def build_auth_result():
    w = Writer().u8(1)
    auth_ticket(w)
    return frame('olAuthLoginResultV3', w.u32(0).string('').u64(0))


def build_account_response(identity=(ACCOUNT_ID, USER_NAME)):
    w = Writer().u8(0)
    return frame('olAccountLoginResponse', session_ticket(w, *identity))


def build_service_answer(port):
    address = bytes((127, 0, 0, 1)) + b'\xff\xff' + bytes(10)
    body = Writer().u8(1).raw(address).raw(struct.pack('>H', port))
    return frame('olServiceAnswer', body.raw(b'SCOUT-NODE-ID-01').u64(1))


def parse_service_request(body):
    r = Reader(body)
    out = {'id': r.u32(), 'name': r.string(), 'params': r.string(), 'attachments': {}, 'blobs': {}}
    if r.left():
        names = [r.string() for _ in range(r.u32())]
        # Writer 0x16c4130: a separate blob count follows the list of names. If the bytes do not fit that
        # reading, keep the request anyway (a request that cannot be read is never answered and the game
        # would wait): the old reading counted sizes only.
        try:
            if (names or r.left()) and r.u32() != len(names):
                raise ValueError('attachment name and blob counts differ')
            for n in names:
                data = r.blob()
                out['attachments'][n] = len(data)
                out['blobs'][n] = data
        except Exception as e:
            out['attachments'] = {n: -1 for n in names}
            out['blobs'] = {}
            out['attachment_error'] = repr(e)
    return out


def decode_cpu_report(data):
    """Read the v12 header, team aggregates and game log."""
    reader = Reader(data)
    if reader.u8() != 0x18:
        raise ValueError('expected report version 12')
    game_type, outcome, game_uuid = (reader.string(check_length=True) for _ in range(3))
    reader.u32()
    sub_mode = reader.u32()
    reader.u64()
    reader.string(check_length=True)
    reader.take(32)
    players = {}
    sides = ('home', 'away')
    for side in sides:
        if reader.u8() != 3:
            raise ValueError('expected three participant entries')
        players[side] = reader.u64()
        reader.take(16)
    for _ in sides:
        if reader.u8() != 3:
            raise ValueError('expected three participant metadata entries')
        reader.take(12)
    teams = {side: reader.u32() for side in sides}
    flags = reader.take(10)
    header_word_13c = reader.u32()
    scheduled = reader.u32()
    reader.take(8)
    totals = {}
    progress_stats = {}
    aggregates = {}
    for side in sides:
        aggregates[side] = aggregate = struct.unpack('<35I', reader.take(35 * 4))
        totals[side] = dict(hits=aggregate[0], runs=aggregate[7], errors=aggregate[17])
        progress_stats[side] = dict(total_bases=aggregate[2], home_runs=aggregate[3],
                                    extra_base_hits=sum(aggregate[3:6]), batter_strikeouts=aggregate[12],
                                    pitching_outs=aggregate[15])
    if reader.u8() != 26:
        raise ValueError('unexpected report counter count')
    reader.take(26 * 4)
    log = reader.string(check_length=True)
    line_score = cpu_line_score(log, totals, outcome, scheduled) if game_type == 'ARENA' and sub_mode in (3, 6, 7, 8, 9) else {}
    from dd_programs import decode_game_card_stats
    trailing_bytes = reader.left()
    card_stats = decode_game_card_stats(reader, teams, aggregates)
    return dict(version=12, game_type=game_type, outcome=outcome, game_uuid=game_uuid,
                sub_mode=sub_mode, players=players, teams=teams, scheduled=scheduled,
                header_word_13c=header_word_13c, flags=list(flags), totals=totals, log=log, line_score=line_score,
                trailing_bytes=trailing_bytes, progress_stats=progress_stats, card_stats=card_stats)


def cpu_line_score(log, totals, outcome, scheduled):
    finished = outcome == 'FINISHED'
    scores = {'away': {}, 'home': {}}
    sums = {side: dict(runs=0, hits=0, errors=0) for side in scores}
    parts = INNING_HEADER.split(log)
    last = 0
    for label, section in zip(parts[1::2], parts[2::2], strict=True):
        inning = int(label)
        if inning != last + 1:
            raise ValueError('nonconsecutive CPU innings')
        halves = BATTING_HEADER.split(section)[1:]
        if len(halves) > 2:
            raise ValueError('too many batting halves in CPU inning')
        for side, half in zip(scores, halves):
            lines = HALF_TOTALS.findall(half)
            if not lines and not finished:
                continue
            if len(lines) != 1:
                raise ValueError('missing or repeated CPU half-inning totals')
            runs, hits, errors = map(int, lines[0])
            scores[side][label] = runs
            sums[side]['runs'] += runs
            sums[side]['hits'] += hits
            sums['away' if side == 'home' else 'home']['errors'] += errors
        if finished and (label not in scores['away'] or (inning < scheduled and label not in scores['home'])):
            raise ValueError('incomplete finished CPU inning')
        last = inning
    if finished and (last < scheduled or not scheduled or sums != totals
                     or (str(last) not in scores['home'] and totals['home']['runs'] <= totals['away']['runs'])):
        raise ValueError('finished CPU line score disagrees with aggregate or game length')
    return scores


def build_service_response(req_id, name, body):
    return frame('olServiceResponse', Writer().u32(req_id).string(name).string(body))


# The reply to a service request is an XML document with any root element and two children:
#   <status><id>0</id><message>text</message></status>   id 0 = good (validator 0xa79db0; without
#                                                         it the game shows "Response Error. Code 2.")
#   <response ...>...</response>                          what the request's handler reads; missing
#                                                         gives "Response Error. Code 1."
# Inside <response> the handlers read values from ATTRIBUTES (accessors 0xacd5a0 text, 0xacdc10
# and 0xacda50 numbers); child elements are sub-records. Run 77 sent a bare <response/> and got
# code 2.
def envelope(inner='<response/>', status=0, message='OK'):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<result><status><id>%d</id><message>%s</message></status>'
            '%s</result>\n' % (status, message, inner))


EMPTY_XML = envelope()


async def read_frame(reader, plain):
    while True:
        if len(plain) >= 8:
            length, type_id = struct.unpack_from('<II', plain)
            if not 8 <= length <= 16 * 1024 * 1024:
                raise ValueError(f'invalid frame length {length}')
            if len(plain) >= length:
                body = bytes(plain[8:length])
                del plain[:length]
                return type_id, body
        _, data = await read_chunk(reader)
        plain.extend(data)


# Same BBMODS1 limits and source checks as the Show 24 roster server.
ROSTER_MAX_BYTES = 32 * 1024 * 1024
ROSTER_PATHS = {f'FRONTEND/STATS/{name}'.encode().lower() for _, names in ROSTERS.values() for name in names}


class RosterRule(NamedTuple):
    guest: bytes
    root: Path
    source: bytes
    directory: bool


def overlay_components(path):
    """Validate BBMODS1 components before passing any of them to the host filesystem."""
    components = path.split(b'/')
    for part in components:
        if (not part or len(part) > 255 or part.endswith((b'.', b' ')) or
                any(c < 32 or c == 127 or c in b'\\:<>"|?*' for c in part)):
            raise ValueError('invalid relative path')
        stem = part.split(b'.', 1)[0].rstrip(b' ').upper()
        if (stem in (b'CON', b'AUX', b'PRN', b'NUL', b'CONIN$', b'CONOUT$') or
                stem[:3] in (b'COM', b'LPT') and
                stem[3:] in (b'0', b'1', b'2', b'3', b'4', b'5', b'6', b'7', b'8', b'9',
                             b'\xc2\xb9', b'\xc2\xb2', b'\xc2\xb3')):
            raise ValueError('reserved device name')
    return [part.decode('utf-8') for part in components]


def overlay_directory(path):
    if os.name == 'nt':
        # Inspect the reparse entry itself, including tags that lstat may follow.
        attributes = _overlay_attributes(str(path))
        if attributes == 0xffffffff:
            raise WinError(get_last_error())
        if attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DEVICE):
            raise ValueError('reparse point or device')
        return bool(attributes & stat.FILE_ATTRIBUTE_DIRECTORY)
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError('link or special file')
    return stat.S_ISDIR(info.st_mode)


def overlay_source(root, relative):
    if len(os.fsencode(root)) + 1 + len(relative) >= 1024:
        raise ValueError('host path too long')
    parts = overlay_components(relative)
    path = root
    directory = overlay_directory(path)
    for part in parts:
        if not directory:
            raise NotADirectoryError(str(path))
        child = path / part
        try:
            directory = overlay_directory(child)
        except FileNotFoundError:
            if os.name == 'nt':
                raise
            # The engine checks exact names first and folds ASCII case only on a miss.
            match = next((name for name in os.listdir(path)
                          if os.fsencode(name).lower() == part.encode('utf-8').lower()), None)
            if match is None:
                raise
            child = path / match
            directory = overlay_directory(child)
        path = child
    return path, directory


def load_roster_overlay(manifest, app0, log):
    """Validate the entire BBMODS1 snapshot, including non-roster entries."""
    if not manifest:
        return []
    manifest = Path(manifest)
    rules = []
    line_number = 1
    try:
        if not overlay_directory(manifest.parent) or overlay_directory(manifest):
            raise ValueError('manifest is a directory')
        with manifest.open('rb') as file:
            if file.readline(965).removesuffix(b'\n').removesuffix(b'\r') != b'BBMODS1':
                raise ValueError('invalid header')
            while line := file.readline(965):
                line_number += 1
                line = line.removesuffix(b'\n')
                if len(line) > 964 or len(rules) == 4096:
                    raise ValueError('overlay limit exceeded')
                kind, guest, source = line.removesuffix(b'\r').split(b'\t')
                if kind not in (b'F', b'R') or len(guest) > 480 or len(source) > 480:
                    raise ValueError('invalid overlay entry')
                overlay_components(guest)
                if kind == b'F' and (b'/' not in source or source.startswith(b'.')):
                    raise ValueError('pack source must start with its installed pack folder')
                root = manifest.parent if kind == b'F' else Path(app0)
                _, directory = overlay_source(root, source)
                if kind == b'F' and directory:
                    raise ValueError('pack source is a directory')
                rules.append(RosterRule(guest.lower(), root, source, directory))
    except (OSError, ValueError) as error:
        log(f'[mods] rejected: line {line_number} ({error})')
        return []
    return rules


def read_replacement(requested, rules, log):
    """Read only the newest matching source. Redirects never follow other rules."""
    guest = requested.lower()
    for rule in reversed(rules):
        if rule.guest.startswith(guest + b'/'):
            break  # A newer child makes the requested file a virtual directory.
        if guest != rule.guest and not guest.startswith(rule.guest + b'/'):
            continue
        suffix = requested[len(rule.guest):]
        if suffix and not rule.directory:
            break
        try:
            path, directory = overlay_source(rule.root, rule.source + suffix)
            if directory or (not suffix and rule.directory):
                break
            if guest not in ROSTER_PATHS:
                return path.read_bytes()
            # Bound replacement reads even if a file grows after validation.
            with path.open('rb') as stream:
                if os.fstat(stream.fileno()).st_size > ROSTER_MAX_BYTES:
                    raise ValueError('roster table too large')
                data = stream.read(ROSTER_MAX_BYTES + 1)
            if len(data) > ROSTER_MAX_BYTES or not data.startswith(b'LE90'):
                raise ValueError('invalid LE90 roster table')
            return data
        except (OSError, ValueError) as error:
            if not (suffix and isinstance(error, FileNotFoundError)):
                log(f'[mods] using stock {requested.decode()}: {error}')
            break
    return None


def read_effective_file(app0, relative, rules, log=print):
    """Return the effective bytes and their SHA-256 for an app0-relative file."""
    requested = relative.encode('utf-8')
    overlay_components(requested)
    data = read_replacement(requested, rules, log)
    if data is None:
        stock, _ = overlay_source(Path(app0), requested)
        data = stock.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def read_effective_roster(source, names, rules, log):
    """Snapshot the three sections and keep legacy IDs for byte-identical tables."""
    sections = []
    modified = False
    for name in names:
        stock = (source / name).read_bytes()
        replacement = read_replacement(f'FRONTEND/STATS/{name}'.encode(), rules, log)
        if replacement is not None and replacement != stock:
            sections.append(replacement)
            modified = True
        else:
            sections.append(stock)
    return sections, modified


def roster_rules(source, log):
    manifest = os.environ.get('BB_MODS_MANIFEST')
    if not manifest:
        return []
    app0 = source.parents[1]
    # Setup junctions the STATS folder and most top-level assets. Validate R
    # paths from the recorded original app0, without allowing links inside it.
    if os.name == 'nt' and source.is_junction():
        try:
            setup = json.loads((app0.parent / 'preview26.json').read_text(encoding='utf-8'))
            app0 = Path(setup['inputs']['dump'])
            if source.resolve(strict=True) != app0 / 'FRONTEND/STATS':
                raise ValueError('unexpected roster junction')
        except (KeyError, TypeError, OSError, ValueError) as error:
            log(f'[mods] rejected: invalid prepared roster source ({error})')
            return []
    return load_roster_overlay(manifest, app0, log)


def prepare_rosters(source, log):
    rules = roster_rules(source, log)
    metadata = {}
    downloads = {}
    for kind, (_, names) in ROSTERS.items():
        sections, modified = None, False
        if rules:
            sections, modified = read_effective_roster(source, names, rules, log)
        archive = build_roster(kind, source, sections=sections)
        log(f'prepared {kind} in memory ({len(archive)} ZIP bytes)')
        metadata[kind] = roster_reply(kind, archive, modified=modified)
        downloads[roster_route(kind)] = archive
    return metadata, downloads


def build_roster(kind, source=ROSTER_SOURCE, *, sections=None):
    member_name, file_names = ROSTERS[kind]
    if sections is None:
        sections = [(source / name).read_bytes() for name in file_names]
    if any(not section.startswith(b'LE90') for section in sections):
        raise ValueError('expected three LE90 roster tables')
    packed = struct.pack('<III', *(len(section) for section in sections)) + b''.join(sections)
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, 'w') as zip_file:
        member = zipfile.ZipInfo(member_name)
        zip_file.writestr(member, packed, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return memory.getvalue()


def content_kind(params):
    try:
        values = json.loads(params)
    except ValueError:
        return ''
    kind = values.get('content_update_type', '') if isinstance(values, dict) else ''
    return kind if isinstance(kind, str) and re.fullmatch(r'[A-Z0-9_]{1,70}', kind) else ''


def roster_route(kind):
    return f'/content/{kind}.zip'


def roster_reply(kind, data, https_port=HTTPS_PORT, *, modified=False):
    md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
    content_id = list(ROSTERS).index(kind) + 1
    if modified:
        # Keep stock IDs 1 and 2, and reserve the low bits for the roster kind.
        content_id |= ((int(hashlib.sha256(data).hexdigest()[:8], 16) % 0x1fffffff) + 1) << 2
    return envelope(
        f'<response><content_update uuid="50626000-0000-4000-8000-{content_id:012d}" '
        'created_at="2026-03-17T00:00:00Z" '
        f'content_url="https://localhost:{https_port}{roster_route(kind)}" md5="{md5}" '
        f'description="Local roster" id="{content_id}" name="{kind}" size="{len(data)}"/></response>'
    )


def service_reply(name, params='', roster_metadata=None, dd=None, report=None, *, art=None,
                  identity=(ACCOUNT_ID, USER_NAME)):
    if name.startswith('storylines.'):
        # The client expects a group list on success. The local service has no episode catalogue.
        return envelope(status=1, message='Storylines is not available on the local server.')
    if name == 'content_update.latest' and roster_metadata:
        return roster_metadata.get(content_kind(params), EMPTY_XML)
    if name == 'mlb_login.post_update':
        account_id, user_name = identity
        return envelope(
            f'<response is_gdpr="false" gdpr_response="0" login_time_epoch="{int(time.time())}">'
            f'<player_profile player_id="{account_id}" player_name="{user_name}" elo="0" bonus_xp_modes=""/>'
            f'{art.textures if art is not None else ""}'
            '</response>'
        )
    if name in {'policy.accept', 'policy.check', 'policy.view'}:
        return envelope('<response><policy id="1" is_accepted="true"/></response>')
    if name == 'playnow_settings.view':
        return envelope('<response><playnow_settings/></response>')
    if dd is not None:
        try:
            values = json.loads(params or '{}')
            if not isinstance(values, dict):
                return envelope(status=1, message='Invalid service request.')
            reply = dd.reply(name, values, report=report) if name == 'raids.update_progress' else dd.reply(name, values)
        except DDRequestError as exc:
            return envelope(status=1, message=str(exc))
        except (TypeError, ValueError):
            return envelope(status=1, message='Invalid service request.')
        if reply is not None:
            return envelope(reply)
    return EMPTY_XML


async def handle_binary(reader, writer, log, cid, port, auth_code, roster_metadata, dd, challenge=None,
                        *, cpu_reports=CPU_REPORTS, art=None, identities=IDENTITIES):
    log(f'[ol {cid}] TLS {writer.get_extra_info("ssl_object").version()} from loopback')
    plain = bytearray()
    ping_task = None
    primary_identity = identities[AUTH_CODE]
    identity = primary_identity

    async def send(data):
        writer.write(chunk(data))
        await writer.drain()
        _, type_id = struct.unpack_from('<II', data)
        log(f'[ol {cid}] -> {NAMES[type_id]} ({len(data) - 8} body bytes)')

    async def ping():
        while True:
            await send(frame('olServerPing', b'\x00'))
            await asyncio.sleep(10)

    try:
        while True:
            type_id, body = await read_frame(reader, plain)
            name = NAMES.get(type_id, f'unknown_{type_id:08x}')
            if name == 'olServiceRequest':
                try:
                    req = parse_service_request(body)
                except (ValueError, struct.error):
                    log(f'[ol {cid}] <- {name} ({len(body)} body bytes, invalid service request)')
                    continue
                operation = req['name']
                safe_name = operation if re.fullmatch(r'[A-Za-z0-9_.]{1,160}', operation) else '<invalid>'
                kind = content_kind(req['params']) if operation.startswith('content_update.latest') else ''
                label = f' [{kind}]' if kind else ''
                log(f'[ol {cid}] <- {name} {safe_name}{label} #{req["id"]} ({len(body)} body bytes)')
                if operation.startswith(('arena_team.', 'arena_tutorial.', 'arena_squad.', 'singles_mission.',
                                         'program.', 'mission.', 'collection.',
                                         'arena_quests.', 'arena_mini_season.', 'raids.', 'coachs_run.')) or operation in (
                        'inventory.open_pack', 'inventory.view_packs', 'game_option.view',
                        'game_player.create_game_and_join_server_cpu', 'arena_game.summary',
                        'mlb_game.create', 'mlb_game.view_post_game', 'mlb_game.view_post_game2'):
                    try:
                        fields = json.loads(req['params'] or '{}')
                        if isinstance(fields, dict):
                            selected = ('team_id', 'arena_team_id', 'squad_type', 'item_id', 'item_mlb_player_id',
                                        'slot_from', 'slot_to', 'type', 'type1', 'type2', 'slot', 'filt_pos',
                                        'game_type', 'game_id', 'game_uuid', 'team_id_home', 'team_id_away',
                                        'home_team_id', 'away_team_id',
                                        'player_id_home', 'player_id_away', 'sub_mode', 'innings', 'difficulty',
                                        'team_ids', 'mission_id', 'moment_id', 'situation_ids', 'game_state', 'challenge_id',
                                        'program_id', 'program_group_id', 'filter_id', 'collection_id',
                                        'collection_group_id', 'mission_group_category', 'mission_group_id', 'page',
                                        'terr_id', 'terr_from', 'terr_id_from', 'terr_id_to', 'skill_level',
                                        'run_id', 'mini_run_id', 'mini_cpu_idx', 'start_new', 'game_length', 'season_length',
                                        'raid_id', 'node_index', 'raid_success', 'draft_round',
                                        'coachs_run_id', 'selected_challenge_id', 'filter_team_id', 'end_reason',
                                        'current_space_id', 'selected_space_id', 'peanut_amount', 'peanut_percentage',
                                        'concession_id', 'cost', 'perk_id', 'yip_id', 'treasure_id', 'gameplay_type',
                                        'winning_criteria_achieved', 'losing_criteria_achieved', 'item_slot',
                                        'is_cpu_game', 'matchmaking', 'tournament_team', 'vs_type')
                            summary = {key: fields[key] for key in selected if key in fields
                                       and type(fields[key]) in (int, str) and len(str(fields[key])) < 32}
                            log(f'[dd] #{req["id"]} {sorted(fields)} {summary}')
                            if operation == 'singles_mission.score_post':
                                moment_keys = ('mission_id', 'game_id', 'game_uuid', 'game_state', 'data',
                                               'winning_criteria_achieved', 'losing_criteria_achieved')
                                score = json.dumps({key: fields[key] for key in moment_keys if key in fields})
                                if len(score) <= 1800:
                                    log(f'[moment] #{req["id"]} {score}')
                    except ValueError:
                        pass
                result_report = None
                upload = req['blobs'].get('game_data') if operation in ('mlb_game.create', 'raids.update_progress') else None
                if upload:
                    digest = hashlib.sha256(upload).hexdigest()
                    save_report_copy(cpu_reports / f'{digest}.bin', upload, log)
                    try:
                        decoded = decode_cpu_report(upload)
                        summary = {key: decoded[key] for key in
                                   ('game_type', 'outcome', 'sub_mode', 'teams', 'scheduled', 'totals',
                                    'header_word_13c', 'line_score', 'trailing_bytes')}
                        log(f'[cpu] v12 summary {json.dumps(summary)}')
                        if operation == 'raids.update_progress':
                            result_report = decoded
                        elif dd is not None:
                            receipt = dd.record_cpu_report(decoded, digest, *primary_identity, int(time.time()))
                            log(f'[cpu] receipt {receipt} for {decoded["game_uuid"]}')
                    except (ValueError, struct.error) as exc:
                        log(f'[cpu] report parser rejected payload: {exc}')
                        result_report = False
                reply = service_reply(operation, req['params'], roster_metadata, dd, report=result_report, art=art,
                                      identity=primary_identity)
                await send(build_service_response(req['id'], operation, reply))
                continue

            log(f'[ol {cid}] <- {name} ({len(body)} body bytes)')
            if challenge is not None and await challenge.handle(cid, name, body, send):
                continue
            if name in ('olAuthLoginPS5', 'olAuthLoginPS5V2'):
                code = Reader(body).string(check_length=True)
                if code != auth_code and (auth_code != AUTH_CODE or code not in identities):
                    log(f'[ol {cid}] invalid local authorization code')
                    return
                identity = identities.get(code, identity)
                await send(build_auth_result())
            elif name in ('olAccountLoginRequest', 'olAccountLoginWithFlagsRequest'):
                await send(build_account_response(identity))
                if challenge is not None:
                    challenge.join(cid, identity[0], identity[1], send)
                    log(f'[ol {cid}] signed in as {identity[1]} ({identity[0]:#x})')
            elif name == 'olQueryService':
                await send(build_service_answer(port))
            elif name == 'olServiceRegisterClient' and ping_task is None:
                ping_task = asyncio.create_task(ping())
    except asyncio.IncompleteReadError as exc:
        log(f'[ol {cid}] closed ({len(exc.partial)} partial chunk bytes, {len(plain)} partial frame bytes)')
    except (ConnectionError, OSError, ValueError, IndexError) as exc:
        log(f'[ol {cid}] closed ({type(exc).__name__})')
    finally:
        if challenge is not None:
            challenge.leave(cid)
        if ping_task is not None:
            ping_task.cancel()
            await asyncio.gather(ping_task, return_exceptions=True)
        writer.close()
        await asyncio.gather(writer.wait_closed(), return_exceptions=True)


def server_context(certs=CERTS):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certs / 'server.pem', certs / 'server.key')
    return context


def save_report_copy(target, upload, log):
    """Keep a copy of a finished game's report for diagnosis. The report counts with or without the copy."""
    try:
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            try:
                target.write_bytes(upload)
            except OSError:
                with suppress(OSError):
                    target.unlink()  # a partial copy would pass for a complete one next time
                raise
    except OSError as error:
        log(f'[cpu] could not save a copy of this report: {error.strerror} (error {error.errno}, '
            f'Windows error {getattr(error, "winerror", None)}); the report itself is still used')
    else:
        log(f'[cpu] saved report {target.name}, {len(upload)} bytes, prefix={upload[0]:#04x}')


async def start_binary(log, port=PORT, auth_code=AUTH_CODE, roster_metadata=None, dd=None, challenge=None,
                       *, certs=CERTS, cpu_reports=CPU_REPORTS, art=None):
    connections = itertools.count(1)
    display_name = validated_player_name(os.environ.get(LOCAL_NAME_ENV, '')) or USER_NAME
    identities = {**IDENTITIES, AUTH_CODE: (ACCOUNT_ID, display_name)}

    async def accept(reader, writer):
        listening_port = writer.get_extra_info('sockname')[1]
        await handle_binary(reader, writer, log, next(connections), listening_port, auth_code, roster_metadata, dd,
                            challenge, cpu_reports=cpu_reports, art=art, identities=identities)

    return await asyncio.start_server(accept, BIND, port, ssl=server_context(certs), ssl_handshake_timeout=5)


async def handle_https(reader, writer, log, roster_downloads=None):
    status, payload = '404 Not Found', b'{}'
    content_type = 'application/json'
    try:
        header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
        lines = header.decode('ascii').split('\r\n')
        method, path, version = lines[0].split(' ')
        size = next((int(line.split(':', 1)[1]) for line in lines if line.lower().startswith('content-length:')), 0)
        if not 0 <= size <= 1024 * 1024 or version not in ('HTTP/1.0', 'HTTP/1.1'):
            raise ValueError('invalid HTTP request')
        await asyncio.wait_for(reader.readexactly(size), 5)
        route = path.split('?', 1)[0]
        log(f'[https] <- {method} {route} ({size} body bytes)')
        if method == 'GET' and route.endswith('/maint/message.json'):
            status = '200 OK'
        if method == 'GET' and roster_downloads and route in roster_downloads:
            status, payload, content_type = '200 OK', roster_downloads[route], 'application/zip'
        writer.write(f'HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(payload)}'
                     '\r\nConnection: close\r\n\r\n'.encode('ascii'))
        writer.write(payload)
        await writer.drain()
        if route.startswith(CARD_ART_ROUTE):
            log(f'[https] -> {status} {route} ({len(payload)} body bytes)')
    except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
        log(f'[https] closed ({type(exc).__name__})')
    finally:
        writer.close()
        await asyncio.gather(writer.wait_closed(), return_exceptions=True)


async def bind_listener(start, port):
    try:
        return await start
    except OSError as error:
        if not is_port_conflict(error):
            raise
        raise SystemExit(bind_conflict_message(port)) from None


async def run(dd_save=DD_SAVE, *, roster_source=ROSTER_SOURCE, certs=CERTS, cpu_reports=CPU_REPORTS, art_dir=PACKAGES,
              unlock_setting=None, unlock_all_cards=None, download_cache=None, import_cache=None, art_key=None):
    def log(message):
        print(f'{datetime.datetime.now().isoformat(timespec="milliseconds")} {message}', flush=True)

    metadata, downloads = prepare_rosters(roster_source, log)
    # DD players, catalogue, clubs, identities and art always use stock.
    players = load_players(roster_source)
    if import_cache is None:
        records = load_card_records()
    else:
        catalogue, art_dir = imported_card_paths(import_cache, art_key)
        records = load_card_records(catalogue)
    identities = load_players(roster_source, include_non_mlb=True)
    try:
        equipment = EquipmentCatalogue(roster_source.parent / 'RTTS')
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        equipment = None
        log(f'local RTTS equipment unavailable ({error})')
    dd = DiamondDynasty(dd_save, load_catalogue(roster_source, players=players, records=records),
                        load_clubs(roster_source, players),
                        unlock_setting=unlock_setting, unlock_all_cards=unlock_all_cards, equipment=equipment)
    log(f'loaded {len(dd.cards)} LE90-backed cards for the local account')
    log(f'unlock all cards: {"on" if dd.unlock_all_cards else "off"}')
    active = {card.imported['uuid'] for card in dd.cards.values() if card.imported is not None}
    art = ArtBundle.load(art_dir, app0=roster_source.parents[1], active=active,
                         roster=dd.local_cards.values(),
                         identities=identities.values(),
                         display_only={row['uuid'] for row in records} - active,
                         port=HTTPS_PORT, log=log, extra_textures=cover_textures())
    dd.bind_card_art(art.bindings, art.roster_bindings)
    dd.bind_reward_metadata(records, identities.values(), art.roster_bindings, art.display_bindings,
                            mounted_art=art.mounted_rewards)
    dd.showdown_cover_names = art.extra_names
    downloads.update(art.downloads)
    card_downloads = len(art.downloads) - len(art.extra_names)
    log(f'prepared {card_downloads} card-art texture ZIPs, {len(art.bindings) - card_downloads} imported native '
        f'bindings, {len(art.roster_bindings)} stock Live bindings and {len(art.extra_names)} local Showdown covers')
    challenge = ChallengeBoard(log, frame, (BIND, PORT), expiry)
    binary = await bind_listener(
        start_binary(log, roster_metadata=metadata, dd=dd, challenge=challenge,
                     certs=certs, cpu_reports=cpu_reports, art=art), PORT,
    )
    async with binary:
        web = await bind_listener(
            asyncio.start_server(lambda r, w: handle_https(r, w, log, downloads),
                                 BIND, HTTPS_PORT, ssl=server_context(certs), ssl_handshake_timeout=5), HTTPS_PORT,
        )
        async with web:
            if download_cache is not None and art.downloads:
                log(f'preparing local texture cache ({len(art.downloads)} ZIPs)')
                started = time.monotonic()
                try:
                    written = art.seed_cache(download_cache, log)
                    log(f'local texture cache: seeded {written}/{len(art.downloads)} ZIPs '
                        f'in {time.monotonic() - started:.2f}s')
                except (OSError, ValueError, ET.ParseError) as error:
                    log(f'local texture cache unavailable ({error}). The game will download the textures.')
            log(f'{TITLE} listening on {BIND}:{PORT} (ol/TLS), {BIND}:{HTTPS_PORT} (HTTPS)')
            await asyncio.gather(binary.serve_forever(), web.serve_forever())


def imported_card_paths(cache, key):
    if key is not None and not re.fullmatch(r'[0-9a-f]{64}', key):
        raise ValueError('invalid prepared card art key')
    catalogue = cache / 'cards' / ITEMS_FILE
    textures = cache / 'textures'
    art = textures / key if key is not None else textures
    if any(path.resolve() != path for path in (cache, catalogue, art)):
        raise ValueError('unexpected links in the import cache')
    return catalogue, art


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=f'{TITLE} local startup service')
    parser.add_argument('--dd-save', type=Path)
    parser.add_argument('--run-dir', type=Path, help='prepared run folder with certs, app0 and local state')
    parser.add_argument('--import-cache', type=Path, help='persistent cards and pictures directory')
    parser.add_argument('--art-key', help='selected generated texture inventory in the import cache')
    parser.add_argument('--unlock-all-cards', action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    if args.art_key is not None and args.import_cache is None:
        parser.error('--art-key requires --import-cache')
    import_cache = args.import_cache.absolute() if args.import_cache is not None else None
    if args.run_dir:
        directory = args.run_dir.resolve()
        override = directory / 'card-art'
        asyncio.run(run(args.dd_save or directory / 'dd-state.json',
                        roster_source=directory / 'app0' / 'FRONTEND' / 'STATS',
                        certs=directory / 'certs', cpu_reports=directory / 'cpu-reports',
                        art_dir=override if override.is_dir() else PACKAGES,
                        download_cache=directory / 'download0',
                        import_cache=import_cache, art_key=args.art_key,
                        unlock_setting=directory / 'unlock-all-cards.json', unlock_all_cards=args.unlock_all_cards))
    else:
        save = args.dd_save or DD_SAVE
        asyncio.run(run(save, unlock_setting=save.with_name('unlock-all-cards.json'),
                        unlock_all_cards=args.unlock_all_cards, import_cache=import_cache, art_key=args.art_key))
