import asyncio
import struct
import unittest

import challenge as ch
import olserver as ol


def settings_record(team_marker):
    record = bytearray()
    record += bytes([20]) + struct.pack('<20H', *([team_marker] * 20))
    record += bytes([20]) + bytes(range(20))
    record += bytes([5]) + struct.pack('<5I', 1, 2, 3, 4, 5)
    record += bytes([7]) + struct.pack('<7I', *range(7))
    record += struct.pack('<I', 9)
    record += bytes([5]) + struct.pack('<5I', 1, 2, 3, 4, 5)
    record += bytes([7]) + struct.pack('<7I', *range(7))
    record += struct.pack('<I', 9)
    assert len(record) == ch.RECORD_SIZE
    return bytes(record)


def h2h_request(team, pitcher):
    ticket = ch.ticket(0x55, 'Someone', '2026-12-01T00:00:00.00Z')
    fixed = bytes(40) + struct.pack('<II', team, pitcher)
    return ticket + fixed + settings_record(team) + bytes(12)


class Show26Reader(ol.Reader):
    """The Show 26 MatchResult reader order, written out from 0x1ad29e0 and its callees."""

    def string(self):
        return super().string(check_length=True)

    def ticket(self):
        return dict(ids=(self.u64(), self.u64()), name=self.string(), expiry=self.string(), raw=self.take(16),
                    blobs=(self.blob(), self.blob()))

    def descriptor(self):
        out = dict(endpoint=self.take(18), session=self.take(16), value64=self.u64(), a=self.u8(), b=self.u32(),
                   c=self.u8(), values=[self.u32() for _ in range(4)], second=self.take(16))
        out['pairs'] = [(self.string(), self.string()) for _ in range(self.u32())]
        out['third'] = self.take(16)
        out['ticket'] = self.ticket()
        out['raw'] = self.take(64)
        return out

    def match_result(self):
        out = dict(success=self.u8(), key=self.u64(), values=[self.u32() for _ in range(5)])
        out['rows'] = [dict(id=self.u64(), team=self.u32(), pitcher=self.u32(), name=self.string(),
                            record=self.take(ch.RECORD_SIZE)) for _ in range(self.u32())]
        out['descriptor'] = self.descriptor()
        return out


class Recorder:
    def __init__(self, name):
        self.name = name
        self.frames = []

    async def __call__(self, data):
        length, type_id = struct.unpack_from('<II', data)
        self.frames.append((ol.NAMES[type_id], data[8:length]))


class ChallengeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logs = []
        self.board = ch.ChallengeBoard(self.logs.append, ol.frame, ('127.0.0.1', 10026), lambda: 'soon')
        self.a, self.b = Recorder('A'), Recorder('B')
        self.board.join(1, 0x100, 'A', self.a)
        self.board.join(2, 0x200, 'B', self.b)

    async def search(self, cid, team, pitcher):
        return await self.board.handle(cid, 'olChallengeRequestMatchH2H', h2h_request(team, pitcher))

    def test_request_record_and_team(self):
        parsed = ch.parse_request(h2h_request(8, 0xd2c))
        self.assertEqual((parsed['team'], parsed['pitcher']), (8, 0xd2c))
        self.assertTrue(ch.record_ok(parsed['record']))

    async def test_first_searcher_hosts_and_rows_carry_the_opponent(self):
        self.assertTrue(await self.search(1, 8, 0xd2c))
        self.assertEqual(self.a.frames, [('olChallengeMatchingStatus', bytes(12))])
        await self.search(2, 7, 0x3db3)
        self.assertEqual([name for name, _ in self.a.frames], ['olChallengeMatchingStatus', 'olChallengeMatchResult'])
        self.assertEqual([name for name, _ in self.b.frames], ['olChallengeMatchingStatus', 'olChallengeMatchResult'])
        host = Show26Reader(self.a.frames[-1][1])
        joiner = Show26Reader(self.b.frames[-1][1])
        host_result, joiner_result = host.match_result(), joiner.match_result()
        self.assertEqual((host.left(), joiner.left()), (0, 0))
        # Show 23's role rule: the u64 is the host's id; a row id equal to it means "the opponent hosts".
        self.assertEqual(host_result['key'], 0x100)
        self.assertEqual(joiner_result['key'], 0x100)
        self.assertEqual(host_result['rows'][0]['id'], 0x200)
        self.assertEqual(joiner_result['rows'][0]['id'], 0x100)
        self.assertEqual((host_result['rows'][0]['team'], host_result['rows'][0]['pitcher']), (7, 0x3db3))
        self.assertEqual((joiner_result['rows'][0]['team'], joiner_result['rows'][0]['name']), (8, 'A'))
        self.assertEqual(host_result['rows'][0]['record'], settings_record(7))
        self.assertEqual(host_result['descriptor']['endpoint'][:4], bytes((127, 0, 0, 1)))
        self.assertEqual(host_result['descriptor']['endpoint'][-2:], struct.pack('>H', 10026))
        self.assertEqual(host_result['descriptor']['session'], joiner_result['descriptor']['session'])
        self.assertEqual(joiner_result['descriptor']['ticket']['name'], 'B')

    async def test_search_on_the_service_connection_names_the_player(self):
        board = ch.ChallengeBoard(self.logs.append, ol.frame)
        c = Recorder('C')
        await board.handle(9, 'olChallengeRequestMatchH2H', h2h_request(8, 1), c)
        self.assertEqual(board.players[9].account_id, 0x55)
        self.assertEqual(board.players[9].name, 'Someone')
        self.assertEqual(c.frames, [('olChallengeMatchingStatus', bytes(12))])

    async def test_cancel_withdraws_a_waiting_search(self):
        await self.search(1, 8, 1)
        await self.board.handle(1, 'olChallengeCancelRequest', b'\x01')
        await self.search(2, 7, 2)
        self.assertEqual([name for name, _ in self.b.frames], ['olChallengeMatchingStatus'])
        self.assertIs(self.board.waiting, self.board.players[2])

    async def test_cancel_right_after_the_result_keeps_the_match(self):
        await self.search(1, 8, 1)
        await self.search(2, 7, 2)
        await self.board.handle(2, 'olChallengeCancelRequest', b'\x01')
        self.assertTrue(any('stays' in line for line in self.logs))
        self.assertIsNotNone(self.board.players[2].match)

    async def test_leaving_withdraws_the_search(self):
        await self.search(1, 8, 1)
        self.board.leave(1)
        await self.search(2, 7, 2)
        self.assertEqual([name for name, _ in self.b.frames], ['olChallengeMatchingStatus'])

    async def test_second_identity_signs_in(self):
        logs = []
        board = ch.ChallengeBoard(logs.append, ol.frame)
        server = await ol.start_binary(logs.append, port=0, challenge=board)
        port = server.sockets[0].getsockname()[1]
        import ssl
        from pathlib import Path
        trust = ssl.create_default_context(cafile=str(Path(ol.CERTS) / 'ca.pem'))
        reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=trust)
        state = bytearray()
        try:
            writer.write(ol.chunk(ol.frame('olAuthLoginPS5V2', ol.Writer().string(ol.AUTH_CODE + '-2'))))
            writer.write(ol.chunk(ol.frame('olAccountLoginRequest', b'')))
            await writer.drain()
            for expected in ('olAuthLoginResultV3', 'olAccountLoginResponse'):
                type_id, body = await asyncio.wait_for(ol.read_frame(reader, state), 2)
                self.assertEqual(ol.NAMES[type_id], expected)
            account = ol.Reader(body)
            account.u8()
            self.assertEqual(account.u64(), ol.ACCOUNT_ID + 1)
            account.u64()
            self.assertEqual(account.string(), ol.USER_NAME + '2')
            self.assertEqual([p.name for p in board.players.values()], [ol.USER_NAME + '2'])
        finally:
            writer.close()
            server.close()
            await server.wait_closed()


if __name__ == '__main__':
    unittest.main()
