import asyncio
import json
import ssl
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import dd_progression
import olserver as ol
from dd import TEAM_ID, DiamondDynasty, load_catalogue, load_clubs, load_players


GAME_UUID = '3bd914e2-f939-4e20-b393-9d6b9ad34cad'


def upload_fixture(mode, *, difficulty='Rookie'):
    """A one-inning home loss with the verified CPU or Mini Seasons stat line."""
    report = (ol.Writer().u8(0x18).string('ARENA').string('FINISHED').string(GAME_UUID)
              .u32(0).u32(mode).u64(0).string('').raw(bytes(32)))
    for owner in (ol.ACCOUNT_ID, 0):
        report.u8(3).u64(owner).u64(0).u64(0)
    for _ in range(2):
        report.u8(3).raw(bytes(12))
    report.u32(TEAM_ID).u32(0).raw(bytes(10)).u32(0xffffffff).u32(1).raw(bytes(8))
    runs, triples, away_k = (7, 2, 0) if mode == 3 else (4, 1, 2)
    home_errors = int(mode == 3)
    away_pa = runs + 3 + home_errors
    total_bases = runs + 7 + 2 * triples
    home = [0] * 35
    home[1], home[12], home[15], home[17] = 3, 3, 3, home_errors
    away = [0] * 35
    away[:8] = [runs, away_pa, total_bases, 2, 1, triples, runs, runs]
    away[12], away[15] = away_k, 3
    report.raw(struct.pack('<70I', *(home + away))).u8(26).raw(bytes(104))
    report.string(
        '^c51^Inning 1:^c50^^n^Orioles batting. ^n^'
        f'Runs: {runs} Hits: {runs} Walks: 0 Errors: {home_errors} Pitches: 30'
        '^n^^n^Local Nine batting. ^n^Runs: 0 Hits: 0 Walks: 0 Errors: 0 Pitches: 11'
        f'^n^^n^Hitting Difficulty is {difficulty}.^n^'
    )

    for _ in range(2):
        report.raw(bytes(8)).u8(5).raw(bytes(20)).u8(7).raw(bytes(32))
    for _ in range(3):
        report.string('').raw(bytes(12))
    for _ in range(2):
        report.string('').raw(bytes(12))
        for _ in range(3):
            report.u8(9).raw(bytes(36))
        report.u32(0).raw(bytes(24)).u32(0).u32(0).u32(0).string('').raw(bytes(20)).u32(0)
    report.raw(bytes(49)).string('').string('')
    for team, item, words, pa, strikeouts in (
        (TEAM_ID, 123, home, 3, away_k), (0, 456, away, away_pa, 3),
    ):
        batting = [0] * 46
        pitching = [0] * 44
        batting[5], batting[8], batting[9], batting[11] = words[0], words[7], words[6], words[2]
        batting[13], batting[22], batting[23], batting[24] = pa, words[4], words[5], words[3]
        pitching[12], pitching[19], pitching[22] = strikeouts, 3, 1
        report.u32(1).raw(struct.pack('<iiQi', item, -1, team, item)).raw(bytes(36)).string('')
        report.raw(struct.pack('<17h29B22h22B', *(batting + pitching))).string('')
    return bytes(report.b)


class GameplayXPReceiptTest(unittest.IsolatedAsyncioTestCase):
    async def settle_and_retry(self, mode, xp, *, break_copy=None):
        payload = upload_fixture(mode)
        players = load_players(ol.ROSTER_SOURCE)
        args = load_catalogue(ol.ROSTER_SOURCE, players=players), load_clubs(ol.ROSTER_SOURCE, players)
        trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile.json'
            logs = []
            if break_copy == 'folder':  # a file where the report folder belongs
                (Path(folder) / 'reports').write_text('in the way', encoding='utf-8')
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {'name': 'Local Nine'})
            if mode == 3:
                dd.reply('arena_squad.get_loading_screen', {'home_team_id': TEAM_ID, 'away_team_id': 0})
            else:
                dd.reply('arena_mini_season.enter', {})
                dd.reply('arena_mini_season.start_game', {'run_id': 1})

            async def upload():
                server = await ol.start_binary(logs.append, port=0, dd=DiamondDynasty(path, *args),
                                               cpu_reports=Path(folder) / 'reports')
                async with server:
                    port = server.sockets[0].getsockname()[1]
                    reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=trust)
                    try:
                        plain = bytearray()
                        body = (ol.Writer().u32(1).string('mlb_game.create').string('{}')
                                .u32(1).string('game_data').u32(1).blob(payload))
                        writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                        await writer.drain()
                        message, reply = await asyncio.wait_for(ol.read_frame(reader, plain), 3)
                        self.assertEqual(message, ol.IDS['olServiceResponse'])
                        response = ol.Reader(reply)
                        self.assertEqual((response.u32(), response.string()), (1, 'mlb_game.create'))
                        self.assertEqual(ET.fromstring(response.string()).findtext('status/id'), '0')
                    finally:
                        writer.close()
                        await writer.wait_closed()

            await upload()
            original = path.read_bytes()
            self.assertEqual(json.loads(original)['progression']['xp'], xp)
            await upload()
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(sum(f'receipt accepted for {GAME_UUID}' in line for line in logs), 1)
            self.assertEqual(sum(f'receipt duplicate for {GAME_UUID}' in line for line in logs), 1)
            if mode == 3:
                saved = DiamondDynasty(path, *args)
                post = ET.fromstring(saved.reply('mlb_game.view_post_game', {'uuid': GAME_UUID})).find('post_game')
                self.assertEqual(post.get('earned_tickets'), str(xp))
            return logs, Path(folder) / 'reports'

    async def test_cpu_upload_pays_115_xp_once(self):
        await self.settle_and_retry(3, 115)

    async def test_mini_seasons_upload_pays_185_xp_once(self):
        await self.settle_and_retry(6, 185)

    async def test_a_report_copy_that_cannot_be_saved_keeps_the_connection_and_the_result(self):
        write = Path.write_bytes

        def locked(self, data):
            if self.suffix != '.bin':
                return write(self, data)
            write(self, data[:9])  # Windows can fail after the file was created
            raise PermissionError(13, 'The process cannot access the file', str(self), 32)

        for broken in ('folder', 'write'):
            with self.subTest(broken=broken), (patch.object(Path, 'write_bytes', locked) if broken == 'write'
                                               else nullcontext()):
                logs, reports = await self.settle_and_retry(3, 115, break_copy=broken)
                failed = [line for line in logs if 'could not save a copy of this report' in line]
                self.assertEqual(len(failed), 2)
                self.assertNotIn(str(reports.parent), ''.join(failed))
                self.assertFalse(any('saved report' in line or 'closed (' in line and 'Error' in line for line in logs))
                if broken == 'write':
                    self.assertIn('Windows error 32', failed[0])

    def test_incomplete_or_unverified_stats_use_the_local_credit(self):
        rookie = ol.decode_cpu_report(upload_fixture(3))
        veteran = ol.decode_cpu_report(upload_fixture(3, difficulty='Veteran'))
        for report in (dict(rookie, card_stats={}), veteran,
                       dict(rookie, log=rookie['log'] + 'A batter was hit by pitch.')):
            with self.subTest(report=report['log']):
                state = {}
                self.assertEqual(dd_progression.record_game(state, report, 'home'), 50)
                self.assertEqual(state['progression']['xp'], 50)
