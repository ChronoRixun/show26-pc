"""Local head-to-head search for PPSA30630 01.018.000 (plan step 7d).

The first two players who search Online Rated are paired; the first searcher hosts. Layouts were read
from the Show 26 readers (image offsets; add 0x4000 for input.elf):

olChallengeMatchingStatus  reader 0x1ad2250: u16, u16, u32, u32 (12 bytes). The challenge stores
                           them at +0x288/+0x28c (0xcb70b4).
olChallengeMatchResult     reader 0x1ad29e0: success u8, u64, u32 x4, u32 (0xcd5980), vec(row)
                           (0x1ad2c60, rows of 0xe8 bytes in memory), descriptor (0x1acdcc0). Show 23
                           had an id16 between the u32s and the rows; Show 26 has none.
opponent row               reader 0x1ad2630: u64 player id, u32, u32, str (0xb9a0c0), settings
                           record (0xbaee20: varint-counted groups, 20 u16, 20 u8, 5 u32, 7 u32, u32,
                           5 u32, 7 u32, u32; 170 bytes with one-byte counts).
descriptor                 reader 0x1acd6a0 then raw 64 at +0x190: endpoint (0x1b4bfe0: u64, u64,
                           u16), id16, u64, u8, u32, u8, u32 x4, id16 (0xb9c260), vec(str, str),
                           id16, ticket (0x1a8cf90: u64, u64, str, str, id16, blob, blob), raw 64.
olChallengeCancelRequest   one byte.

The game's own H2H request (olChallengeRequestMatchH2H 0xbac0a2be, reader 0x1aceaa0) carries the
player's settings record at object +0x160, just after two u32s at +0x158/+0x15c. The record is found
by its count bytes and copied unchanged into the opponent's row, as Show 23 did.
"""

import hashlib
import struct
import time
import uuid

RECORD_SIZE = 170
CANCEL_GRACE = 5.0      # Show 23: the game cancels its own search ~0.2 s after it accepts a MatchResult


def u8(v):
    return struct.pack('<B', v & 0xff)


def u16(v):
    return struct.pack('<H', v & 0xffff)


def u32(v):
    return struct.pack('<I', v & 0xffffffff)


def u64(v):
    return struct.pack('<Q', v & 0xffffffffffffffff)


def string(s):
    data = s.encode('utf-8') if isinstance(s, str) else bytes(s)
    out = bytearray(u32(len(data)))
    if data:
        n = len(data)
        while n > 0x7f:
            out.append((n & 0x7f) | 0x80)
            n >>= 7
        out.append(n)
        out += data
    return bytes(out)


def blob(data):
    return u32(len(data)) + bytes(data)


def record_ok(record):
    return (len(record) == RECORD_SIZE and record[0] == 20 and record[41] == 20 and record[62] == 5
            and record[83] == 7 and record[116] == 5 and record[137] == 7)


def find_record(body):
    """Offset of the settings record in an H2H request, or None."""
    hits = [i for i in range(len(body) - RECORD_SIZE + 1) if record_ok(body[i:i + RECORD_SIZE])]
    return hits[0] if len(hits) == 1 else None


def parse_request(body):
    """What the pairing needs from olChallengeRequestMatchH2H: settings record, team and pitcher."""
    at = find_record(body)
    if at is None or at < 8:
        return {'record': None, 'team': 0, 'pitcher': 0, 'record_at': at}
    team, pitcher = struct.unpack_from('<II', body, at - 8)
    return {'record': body[at:at + RECORD_SIZE], 'team': team, 'pitcher': pitcher, 'record_at': at}


def matching_status(a=0, b=0, c=0, d=0):
    return u16(a) + u16(b) + u32(c) + u32(d)


def endpoint(address, port):
    octets = bytes(int(part) for part in address.split('.'))
    if len(octets) != 4:
        raise ValueError(f'not an IPv4 address: {address}')
    return octets + b'\xff\xff' + bytes(10) + struct.pack('>H', port)


def ticket(account_id, name, expiry):
    return (u64(account_id) + u64(account_id) + string(name) + string(expiry) + b'SCOUT-SESS-TKT01'
            + blob(b'scout-session') + blob(b'scout-signature'))


def descriptor(end_point, session_id, session_ticket):
    assert len(end_point) == 18 and len(session_id) == 16
    return (end_point + session_id + u64(0) + u8(0) + u32(0) + u8(0) + u32(0) * 4 + bytes(16) + u32(0)
            + bytes(16) + session_ticket + bytes(64))


def opponent_row(player_id, team, pitcher, name, record):
    if not record_ok(record):
        raise ValueError('opponent row needs a 170-byte settings record')
    return u64(player_id) + u32(team) + u32(pitcher) + string(name) + bytes(record)


def match_result(success, match_key, rows, session, values=(0, 0, 0, 0, 0)):
    assert len(values) == 5
    out = bytearray(u8(1 if success else 0) + u64(match_key))
    for v in values:
        out += u32(v)
    out += u32(len(rows))
    for row in rows:
        out += row
    return bytes(out + session)


class Player:
    def __init__(self, cid, account_id, name, send):
        self.cid, self.account_id, self.name, self.send = cid, account_id, name, send
        self.search = None          # parsed request while searching
        self.match = None           # match id once paired
        self.result_at = 0.0


class ChallengeBoard:
    """Pairs the first two searchers on this server; the first searcher hosts."""

    REQUEST = 'olChallengeRequestMatchH2H'
    CANCEL = 'olChallengeCancelRequest'

    def __init__(self, log, frame, game_control=('127.0.0.1', 10026), expiry=lambda: ''):
        self.log, self.frame, self.game_control, self.expiry = log, frame, game_control, expiry
        self.players = {}
        self.waiting = None
        self.matches = {}

    def join(self, cid, account_id, name, send):
        self.players[cid] = Player(cid, account_id, name, send)

    def leave(self, cid):
        player = self.players.pop(cid, None)
        if player is not None and self.waiting is player:
            self.waiting = None
            self.log(f'[h2h] {player.name} left while searching; the search is withdrawn')

    async def handle(self, cid, name, body, send=None):
        """Return True when the message belonged to the head-to-head search."""
        if not name.startswith(('olChallenge', 'olGameRequest', 'olUniversalProfileChallenge')):
            return False
        player = self.players.get(cid)
        if player is None and name == self.REQUEST and send is not None:
            # The search arrives on the service connection, not the sign-in connection: the request
            # starts with the player's session ticket (u64 account id, u64, name, ...).
            try:
                account_id, _ = struct.unpack_from('<QQ', body)
                (length,) = struct.unpack_from('<I', body, 16)
                player_name = body[21:21 + length].decode('utf-8', 'replace') if 0 < length < 0x80 else ''
            except struct.error:
                account_id, player_name = 0, ''
            if account_id:
                self.join(cid, account_id, player_name or f'player-{account_id:x}', send)
                player = self.players[cid]
        who = player.name if player else f'connection {cid}'
        self.log(f'[h2h] {who} <- {name} {len(body)} bytes: {body.hex()}')
        if player is None:
            return name.startswith('olChallenge')
        if name == self.REQUEST:
            await self.on_request(player, body)
        elif name == self.CANCEL:
            self.on_cancel(player)
        return name.startswith('olChallenge')

    async def send(self, player, name, body, label):
        await player.send(self.frame(name, body))
        self.log(f'[h2h] {player.name} -> {name} {label}')

    async def on_request(self, player, body):
        request = parse_request(body)
        self.log(f'[h2h] {player.name} searches: team {request["team"]}, pitcher {request["pitcher"]:#x}, '
                 f'settings record at {request["record_at"]}')
        player.search, player.match = request, None
        await self.send(player, 'olChallengeMatchingStatus', matching_status(), '(12 zero bytes: searching)')
        other = self.waiting
        if other is None or other is player or other.cid not in self.players:
            self.waiting = player
            self.log(f'[h2h] {player.name} waits for an opponent')
            return
        self.waiting = None
        await self.pair(other, player)

    def on_cancel(self, player):
        if self.waiting is player:
            self.waiting = None
            player.search = None
            self.log(f'[h2h] {player.name} cancelled the search')
        elif player.match and time.monotonic() - player.result_at < CANCEL_GRACE:
            self.log(f'[h2h] {player.name} closed its search after the MatchResult; match {player.match} stays')
        else:
            self.log(f'[h2h] {player.name} cancel with no open search')

    async def pair(self, host, joiner):
        match = uuid.uuid4()
        key = host.account_id
        self.matches[str(match)] = (host.cid, joiner.cid)
        self.log(f'[h2h] match {match}: host {host.name} ({host.account_id:#x}), '
                 f'joiner {joiner.name} ({joiner.account_id:#x})')
        for me, opponent in ((host, joiner), (joiner, host)):
            me.match, me.search, me.result_at = str(match), me.search, time.monotonic()
            request = opponent.search or {}
            rows = []
            if request.get('record'):
                rows.append(opponent_row(opponent.account_id, request['team'], request['pitcher'], opponent.name,
                                         request['record']))
            session = descriptor(endpoint(*self.game_control), match.bytes,
                                 ticket(me.account_id, me.name, self.expiry()))
            body = match_result(True, key, rows, session)
            role = 'host' if me is host else 'join'
            await self.send(me, 'olChallengeMatchResult', body,
                            f'(role {role}, key {key:#x}, opponent {opponent.name} {opponent.account_id:#x}, '
                            f'{len(rows)} row, {len(body)} bytes): {body.hex()}')


def digest(data):
    return hashlib.sha256(data).hexdigest()[:12]
