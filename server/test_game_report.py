import hashlib
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from pathlib import Path

import olserver as ol
from dd import TEAM_ID, DiamondDynasty, club_catalogue, load_clubs, load_players, starter_catalogue

GAME_UUID = '50c024c7-64fb-606d-4c5e-bcda4dd3dec5'


def fixture(outcome='FINISHED', game_uuid=GAME_UUID, log=None,
            score_rows=((2, 1, 0), (0, 0, 1)), *,
            clubs=(TEAM_ID, 0), participants=(ol.ACCOUNT_ID, 0)):
    report = (ol.Writer().u8(0x18).string('ARENA').string(outcome).string(game_uuid)
              .u32(0).u32(3).u64(0).string('').raw(bytes(32)))
    for account in participants:
        report.u8(3).u64(account).u64(0).u64(0)
    for _ in range(2):
        report.u8(3).raw(bytes(12))
    report.u32(clubs[0]).u32(clubs[1]).raw(bytes(10)).u32(0xffffffff).u32(1).u32(0).u32(0)
    for hits, runs, errors in score_rows:
        stats = [0] * 35
        stats[0], stats[7], stats[17] = hits, runs, errors
        for value in stats:
            report.u32(value)
    report.u8(26).raw(bytes(26 * 4))
    if log is None:
        (home_hits, home_runs, home_errors), (away_hits, away_runs, away_errors) = score_rows
        log = ('^c51^Inning 1:^c50^^n^Orioles batting. ^n^'
               f'Runs: {away_runs} Hits: {away_hits} Walks: 0 Errors: {home_errors} Pitches: 3'
               '^n^^n^bdtd batting. ^n^'
               f'Runs: {home_runs} Hits: {home_hits} Walks: 0 Errors: {away_errors} Pitches: 5')
    report.string(log)
    return bytes(report.b)


class CPUIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ol.ROSTER_SOURCE)
        cls.catalogues = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)

    def setup_match(self, path, clubs):
        dd = DiamondDynasty(path, *self.catalogues)
        dd.reply('arena_team.create', {'name': 'bdtd'})
        dd.reply('arena_squad.get_loading_screen', dict(home_team_id=clubs[0], away_team_id=clubs[1]))
        return dd

    def settle(self, dd, data):
        return dd.record_cpu_report(ol.decode_cpu_report(data), hashlib.sha256(data).hexdigest(),
                                    ol.ACCOUNT_ID, ol.USER_NAME, 1)

    def test_cpu_markers_on_both_sides_pay_once(self):
        for club in (3, 29):
            for cpu_id in (0, club):
                for local_side in ('home', 'away'):
                    with self.subTest(club=club, cpu_id=cpu_id, local_side=local_side), \
                            tempfile.TemporaryDirectory() as temporary:
                        path = Path(temporary) / 'state.json'
                        clubs = (TEAM_ID, club)
                        participants = (ol.ACCOUNT_ID, cpu_id)
                        score_rows = ((2, 1, 0), (0, 0, 1))
                        if local_side == 'away':
                            clubs = clubs[::-1]
                            participants = participants[::-1]
                            score_rows = score_rows[::-1]
                        dd = self.setup_match(path, clubs)
                        data = fixture(clubs=clubs, participants=participants, score_rows=score_rows)
                        with patch('dd_economy.randbelow', return_value=0):
                            self.assertEqual(self.settle(dd, data), 'accepted')
                        receipt = dd.state['cpu_receipts'][GAME_UUID]
                        self.assertGreater(receipt['xp'], 0)
                        self.assertIn('rookie_reward', receipt)
                        cpu_side = 'away' if local_side == 'home' else 'home'
                        self.assertEqual(receipt['teams'][cpu_side]['owner_id'], 0)
                        self.assertEqual(receipt['teams'][local_side]['owner_id'], ol.ACCOUNT_ID)
                        before = path.read_bytes()
                        dd = DiamondDynasty(path, *self.catalogues)
                        self.assertEqual(self.settle(dd, data), 'duplicate')
                        alternate = fixture(clubs=clubs, participants=tuple(
                            ol.ACCOUNT_ID if team == TEAM_ID else (0 if cpu_id else club)
                            for team in clubs), score_rows=score_rows)
                        with self.assertRaisesRegex(ValueError, 'conflicting CPU report'):
                            self.settle(dd, alternate)
                        self.assertEqual(path.read_bytes(), before)

    def test_invalid_identity_or_club_leaves_pending_match_and_save_untouched(self):
        for clubs in ((TEAM_ID, 3), (3, TEAM_ID)):
            with self.subTest(clubs=clubs), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / 'state.json'
                dd = self.setup_match(path, clubs)
                before = path.read_bytes()
                for local_id, cpu_id in ((0, 3), (TEAM_ID, 3), (ol.ACCOUNT_ID + 1, 3),
                                         (ol.ACCOUNT_ID, 29), (ol.ACCOUNT_ID, ol.ACCOUNT_ID),
                                         (ol.ACCOUNT_ID, TEAM_ID)):
                    with self.subTest(local_id=local_id, cpu_id=cpu_id):
                        participants = tuple(local_id if team == TEAM_ID else cpu_id for team in clubs)
                        with self.assertRaisesRegex(ValueError, 'report player does not match'):
                            self.settle(dd, fixture(clubs=clubs, participants=participants))
                other_clubs = tuple(TEAM_ID if team == TEAM_ID else 29 for team in clubs)
                other_participants = tuple(ol.ACCOUNT_ID if team == TEAM_ID else 29 for team in other_clubs)
                with self.assertRaisesRegex(ValueError, 'does not match the selected CPU matchup'):
                    self.settle(dd, fixture(clubs=other_clubs, participants=other_participants))
                self.assertEqual(path.read_bytes(), before)


class GameReportTest(unittest.TestCase):
    def test_v12_header_score_and_game_log(self):
        record = ol.decode_cpu_report(fixture())
        self.assertEqual(record['version'], 12)
        self.assertEqual(record['players']['home'], ol.ACCOUNT_ID)
        self.assertEqual(record['teams'], {'home': 10001, 'away': 0})
        self.assertEqual(record['scheduled'], 1)
        self.assertEqual(record['totals']['home'], dict(runs=1, hits=2, errors=0))
        self.assertEqual(record['totals']['away'], dict(runs=0, hits=0, errors=1))
        self.assertIn('Inning 1', record['log'])
        self.assertEqual(record['line_score'], {'home': {'1': 1}, 'away': {'1': 0}})

    def test_cpu_receipt_and_summary_survive_restart(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {'name': 'bdtd'})
            upload = fixture()
            report = ol.decode_cpu_report(upload)
            digest = hashlib.sha256(upload).hexdigest()
            with self.assertRaises(ValueError):
                dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1)
            dd.reply('arena_squad.get_loading_screen', {'home_team_id': 10001, 'away_team_id': 0})
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
            with self.assertRaises(ValueError):
                dd.record_cpu_report(report, 'different', ol.ACCOUNT_ID, ol.USER_NAME, 2)
            self.assertEqual(path.read_bytes(), saved)
            reply = ET.fromstring(dd.reply('arena_game.summary', {'uuid': GAME_UUID}))
            stats = reply.find('arena_game_summary/game')
            self.assertEqual([stats.get(k) for k in ('innings', 'away_name', 'away_runs_1',
                                                    'home_name', 'home_runs', 'home_hits')],
                             ['1', 'Orioles', '0', 'bdtd', '1', '2'])
            self.assertEqual(reply.find('arena_game_summary/away_team').get('rating_change'), '0')

    def test_legacy_receipt_and_wallet_survive_transition(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            _, squad, _ = club_catalogue(card for card in players.values() if card.team < 30)
            existing = dict(digest=hashlib.sha256(fixture()).hexdigest(), xp=100, xp_total=100,
                            mission_awarded=True, tier_awarded=True)
            dd.save(dict(version=1, team=dict(name='bdtd', location='Local'), squad=squad, opened=True,
                         cpu_receipts={GAME_UUID: existing}, last_cpu_game=GAME_UUID,
                         cpu_progress=dict(xp=100, mission_complete=True, tier_claimed=True, stubs=100)))
            dd = DiamondDynasty(path, *args)
            self.assertIn(dd.reward, dd.owned(dd.state))
            self.assertEqual(ET.fromstring(dd.reply('universal_profile.view_currency', {}))
                             .find('wallet').get('currency'), '100')

            def upload(data):
                return dd.record_cpu_report(ol.decode_cpu_report(data), hashlib.sha256(data).hexdigest(),
                                            ol.ACCOUNT_ID, ol.USER_NAME, 1)

            def setup():
                dd.reply('arena_squad.get_loading_screen', {'home_team_id': 10001, 'away_team_id': 0})

            original = path.read_bytes()
            self.assertEqual(upload(fixture()), 'duplicate')
            post = ET.fromstring(dd.reply('mlb_game.view_post_game', {})).find('post_game')
            self.assertEqual(post.get('earned_tickets'), '100')
            self.assertEqual(post.find('program/xp_reward/extra_reward/reward').get('amount'), '100')
            self.assertEqual(path.read_bytes(), original)
            setup()
            self.assertEqual(upload(fixture('QUIT', '00000000-0000-0000-0000-000000000001')), 'accepted')
            self.assertNotIn('progression', dd.state)
            setup()
            self.assertEqual(upload(fixture('FINISHED', '00000000-0000-0000-0000-000000000002')), 'accepted')
            self.assertEqual(dd.state['progression']['xp'], 3650)
            self.assertEqual(dd.state['cpu_receipts'][GAME_UUID], existing)

    def test_aligned_cpu_receipt_pays_starter_and_xp_tiers_once(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {'name': 'bdtd'})
            opponents = ET.fromstring(dd.reply('arena_team.view_cpu_teams', {}))
            rookie = opponents.find('vscpu_value/skill_level/team')
            self.assertEqual([rookie.get(grade) for grade in ('common', 'bronze', 'silver', 'gold', 'diamond')],
                             ['40.00', '37.99', '20.32', '1.48', '0.21'])
            dd.reply('arena_squad.get_loading_screen', {'home_team_id': 10001, 'away_team_id': 0})
            data = fixture()
            report, digest = ol.decode_cpu_report(data), hashlib.sha256(data).hexdigest()
            with patch('dd_economy.randbelow', return_value=0):
                self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
            self.assertEqual(dd.state['progression']['stars'], 3)
            post = ET.fromstring(dd.reply('mlb_game.view_post_game', {})).find('post_game')
            self.assertEqual(post.get('earned_tickets'), '3550')
            self.assertEqual(post.get('earned_stubs'), '200')
            draw = dd.state['cpu_receipts'][GAME_UUID]['rookie_reward']['item']
            self.assertEqual(post.find(f'rewards/reward[@id="{draw}"]').get('rarity_id'), '0')
            self.assertIsNotNone(post.find('rewards/reward[@id="542001"]'))
            self.assertEqual(post.find('program/xp_reward').get('tickets_required'), '3000')
            self.assertIsNotNone(post.find('program/xp_reward/reward/item[@type_id="4"]'))
            self.assertIsNone(post.find('rewards/reward[@type_id="4"]'))
            wallet = ET.fromstring(dd.reply('universal_profile.view_currency', {})).find('wallet')
            self.assertEqual(wallet.get('currency'), '5200')
            before = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
            self.assertEqual(path.read_bytes(), before)

    def test_bad_version_and_truncation(self):
        for body in (b'\x16' + fixture()[1:], fixture()[:-1]):
            with self.assertRaises(ValueError):
                ol.decode_cpu_report(body)

    def test_cpu_win_draw_uses_reported_difficulty_and_pays_once(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {})
            dd.reply('arena_squad.get_loading_screen', {'home_team_id': 10001, 'away_team_id': 0})
            log = ol.decode_cpu_report(fixture())['log'] + '^n^Hitting Difficulty is G.O.A.T..^n^'
            upload = fixture(log=log)
            report, digest = ol.decode_cpu_report(upload), hashlib.sha256(upload).hexdigest()
            with patch('dd_economy.randbelow', return_value=0):
                self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
            post = ET.fromstring(dd.reply('mlb_game.view_post_game', {'uuid': GAME_UUID}))
            draw = dd.state['cpu_receipts'][GAME_UUID]['rookie_reward']['item']
            self.assertEqual(post.find(f'post_game/rewards/reward[@id="{draw}"]').get('rarity_id'), '2')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
            self.assertEqual(path.read_bytes(), saved)

    def test_postgame_reports_the_wallet_credit_on_an_away_loss(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {})
            dd.save(dict(dd.state, progression={'xp': 17499}))
            dd.reply('arena_squad.get_loading_screen', {'home_team_id': 29, 'away_team_id': TEAM_ID})
            upload = fixture(clubs=(29, TEAM_ID), participants=(29, ol.ACCOUNT_ID))
            report = ol.decode_cpu_report(upload)
            digest = hashlib.sha256(upload).hexdigest()
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
            post = ET.fromstring(dd.reply('mlb_game.view_post_game', {'uuid': GAME_UUID})).find('post_game')
            self.assertEqual((post.get('earned_tickets'), post.get('earned_stubs')), ('50', '500'))
            self.assertEqual(post.findall('rewards/reward'), [])
            tier = post.find('program/xp_reward/extra_reward/reward')
            self.assertEqual((tier.get('amount'), tier.get('type_index')), ('500', '1'))
            self.assertEqual(path.read_bytes(), saved)

    def test_finished_cpu_gameplay_xp_matches_postgame_receipt_after_retry(self):
        players = load_players(ol.ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ol.ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'
            dd = DiamondDynasty(path, *args)
            dd.reply('arena_team.create', {})
            dd.reply('arena_squad.get_loading_screen', {'home_team_id': 10001, 'away_team_id': 0})
            upload = fixture(score_rows=((2, 1, 0), (2, 2, 1)))
            report = ol.decode_cpu_report(upload)
            digest = hashlib.sha256(upload).hexdigest()
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1),
                             'accepted')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            self.assertEqual(dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2),
                             'duplicate')
            post = ET.fromstring(dd.reply('mlb_game.view_post_game', {'uuid': GAME_UUID})).find('post_game')
            self.assertEqual(dd.state['progression']['xp'], 50)
            self.assertEqual(post.get('earned_tickets'), '50')
            self.assertEqual(path.read_bytes(), saved)

    def test_quit_can_end_during_a_half_inning(self):
        partial = ('^c51^Inning 1:^c50^^n^Orioles batting. ^n^Runs: 0 Hits: 0 Walks: 0 Errors: 0 Pitches: 3'
                   '^n^^n^bdtd batting. Batter reached first.')
        with self.assertRaises(ValueError):
            ol.decode_cpu_report(fixture(log=partial))
        record = ol.decode_cpu_report(fixture(outcome='QUIT', log=partial))
        self.assertEqual(record['line_score'], {'away': {'1': 0}, 'home': {}})
        self.assertEqual(record['totals']['home']['runs'], 1)
