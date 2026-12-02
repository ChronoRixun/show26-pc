import asyncio
import hashlib
import json
import ssl
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import dd_quest
import olserver as ol
from dd import DiamondDynasty, TEAM_ID, load_catalogue
from dd_economy import PACKS, SHOW_PACK, SILVER
from olserver import ACCOUNT_ID, ROSTER_SOURCE, USER_NAME, Writer, decode_cpu_report, service_reply
from test_game_report import GAME_UUID, fixture


def stadium_upload(outcome='FINISHED', game_uuid=GAME_UUID):
    data = bytearray(fixture(outcome, game_uuid))
    header = Writer().u8(0x18).string('ARENA').string(outcome).string(game_uuid).u32(0)
    struct.pack_into('<I', data, len(header.b), 8)
    return bytes(data)


class DiamondQuestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'dd.json'
        self.reconnect()
        self.call('arena_team.create', name='Local')

    def reconnect(self):
        self.dd = DiamondDynasty(self.path, self.catalogue)

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def quest(self, route, **params):
        return self.call(f'coachs_run.{route}', **params)

    def select(self):
        row = self.quest('view_challenges').find('challenges/challenge')
        return row, int(row.get('id'))

    def board(self):
        return self.quest('view').find('coachs_runs/coachs_run')

    def show_packs(self):
        return sum(row['product'] == SHOW_PACK for row in self.dd.state.get('packs', {}).values())

    def start(self):
        _, challenge = self.select()
        self.quest('update_active', challenge_id=challenge)

    def move(self, source, target):
        return self.quest('move', current_space_id=source, selected_space_id=target)

    def reach_stadium(self, *, treasure=False):
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        if treasure:
            self.move(dd_quest.PEANUT_SPACE, dd_quest.MYSTERY_SPACE)
            self.move(dd_quest.MYSTERY_SPACE, dd_quest.TREASURE_SPACE)
            self.quest('roll_dice')
            self.move(dd_quest.TREASURE_SPACE, dd_quest.STADIUM_SPACE)
        else:
            self.move(dd_quest.PEANUT_SPACE, dd_quest.STADIUM_SPACE)

    def submit_report(self, outcome='FINISHED', game_uuid=GAME_UUID, *, cpu_team=0, digest_override=None):
        data = stadium_upload(outcome, game_uuid)
        report = decode_cpu_report(data)
        report['teams']['away'] = cpu_team
        self.assertEqual(report['sub_mode'], 8)
        if outcome == 'FINISHED':
            self.assertEqual(report['line_score']['home'], {'1': 1})
        digest = digest_override or hashlib.sha256(data).hexdigest()
        return self.dd.record_cpu_report(report, digest, ACCOUNT_ID, USER_NAME, 1)

    def test_selection_and_start_are_resume_safe(self):
        before = self.path.read_bytes()
        row, challenge = self.select()
        self.assertEqual((row.get('name'), row.get('started')), ('Local Diamond Quest', '0'))
        self.assertEqual(self.board().get('challenge_id'), str(challenge))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.quest('update_active', challenge_id=challenge + 1)
        self.quest('update_active', challenge_id=challenge)
        saved = self.path.read_bytes()
        board = ET.tostring(self.board())
        self.assertEqual(self.select()[0].get('started'), '1')
        self.reconnect()
        self.quest('update_active', challenge_id=challenge)
        self.assertEqual(ET.tostring(self.board()), board)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_board_uses_dense_native_ids_and_standard_squad(self):
        _, challenge = self.select()
        self.quest('update_active', challenge_id=challenge)
        board = self.board()
        words = list(map(int, board.get('bits').split(',')))
        self.assertEqual(len(words), int(board.get('max_spaces')))
        self.assertEqual(len(words), 112)
        self.assertEqual(sum(bool(word & (1 << 27)) for word in words), 50)
        self.assertEqual(words[dd_quest.OPPONENT_SPACE] & 31, 2)
        self.assertEqual(words[dd_quest.CART_SPACE] & 31, 1)
        self.assertEqual(board.find('challenge/opponents/moments/moment').get('id'), str(dd_quest.MOMENT_ID))
        self.assertIsNotNone(board.find('challenge/opponents/teams/team'))
        start = int(board.get('STARTING_SPACE_ID'))
        self.assertEqual(words[start], (1 << 27) | (1 << 26) | (1 << 6))
        self.assertEqual(board.get('current_space'), str(start))
        self.assertEqual(board.get('uncover_progress'), '2')
        teams = board.findall('challenge/stadiums/teams/team')
        self.assertEqual(len(teams), 2)
        stadium = int(teams[0].get('space_index'))
        self.assertEqual(words[stadium], (1 << 27) | (1 << 24))
        self.assertIn(stadium, dd_quest.PLAYABLE_SPACES)
        self.assertEqual(self.call('arena_squad.view_lineup').find('arena_lineups').get('coachs_run_eligible'), '1')
        self.assertEqual(self.call('arena_team.view', team_id=TEAM_ID).find('arena_team').get('id'), str(TEAM_ID))

    def test_selector_uses_shared_service_envelope(self):
        reply = ET.fromstring(service_reply('coachs_run.view_challenges', '{}', dd=self.dd))
        self.assertIsNotNone(reply.find('response/challenges/challenge'))

    def test_roll_and_move_retry_and_resume(self):
        self.start()
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.quest('roll_dice').find('coachs_run').get('remaining_moves'), '3')
        rolled = self.path.read_bytes()
        self.reconnect()
        self.assertEqual(self.quest('roll_dice').find('coachs_run').get('remaining_moves'), '3')
        self.assertEqual(self.path.read_bytes(), rolled)
        with self.assertRaises(ValueError):
            self.move(dd_quest.START_SPACE, dd_quest.STADIUM_SPACE)
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        moved = self.path.read_bytes()
        self.reconnect()
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.assertEqual(self.path.read_bytes(), moved)
        self.assertEqual(self.board().get('current_space'), str(dd_quest.PEANUT_SPACE))
        self.assertEqual(self.board().get('remaining_moves'), '2')
        self.assertEqual(self.board().get('uncover_progress'), '4')

    def test_peanuts_mystery_and_concession_charge_once(self):
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        with self.assertRaises(ValueError):
            self.quest('grant_peanuts', peanut_amount=1000000)
        self.quest('grant_peanuts', peanut_amount=dd_quest.PEANUT_TILE_AMOUNT)
        paid = self.path.read_bytes()
        self.quest('grant_peanuts', peanut_amount=dd_quest.PEANUT_TILE_AMOUNT)
        self.assertEqual(self.path.read_bytes(), paid)
        self.move(dd_quest.PEANUT_SPACE, dd_quest.MYSTERY_SPACE)
        mystery = self.quest('grant_mystery').find('coachs_run/mystery')
        self.assertEqual(mystery.get('type'), '2')
        paid = self.path.read_bytes()
        self.reconnect()
        self.assertEqual(ET.tostring(self.quest('grant_mystery').find('coachs_run/mystery')), ET.tostring(mystery))
        self.quest('grant_peanuts', peanut_amount=int(mystery.get('peanut_gain')))
        self.assertEqual(self.path.read_bytes(), paid)
        self.move(dd_quest.MYSTERY_SPACE, dd_quest.CART_SPACE)
        offer = self.quest('view_concessions').find('coachs_cart/concession')
        with self.assertRaises(ValueError):
            self.quest('purchase', concession_id=offer.get('id'), cost=0)
        self.quest('purchase', concession_id=offer.get('id'), cost=offer.get('cost'))
        bought = self.path.read_bytes()
        self.reconnect()
        self.quest('purchase', concession_id=offer.get('id'), cost=offer.get('cost'))
        self.assertEqual(self.path.read_bytes(), bought)
        self.assertEqual(self.quest('view_concessions').find('coachs_cart/concession').get('purchased'), '1')
        self.assertIsNotNone(self.board().find('perk_inventory/perk'))

    def test_sweeper_penalty_and_cooldown_retry(self):
        self.start()
        with self.assertRaises(ValueError):
            self.quest('move_sweeper', selected_space_id=dd_quest.SWEEPER_PATH[1])
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.quest('grant_peanuts', peanut_amount=dd_quest.PEANUT_TILE_AMOUNT)
        self.move(dd_quest.PEANUT_SPACE, dd_quest.MYSTERY_SPACE)
        self.move(dd_quest.MYSTERY_SPACE, dd_quest.CART_SPACE)
        self.quest('move_sweeper', selected_space_id=dd_quest.SWEEPER_PATH[1])
        self.quest('deduct_peanuts', peanut_percentage=dd_quest.SWEEPER_PENALTY)
        self.quest('restart_sweeper_cooldown')
        changed = self.path.read_bytes()
        self.reconnect()
        self.quest('move_sweeper', selected_space_id=dd_quest.SWEEPER_PATH[1])
        self.quest('deduct_peanuts', peanut_percentage=dd_quest.SWEEPER_PENALTY)
        self.quest('restart_sweeper_cooldown')
        self.assertEqual(self.path.read_bytes(), changed)
        board = self.board()
        self.assertEqual(board.get('peanuts'), '19')
        self.assertEqual(board.get('sweeper_cooldown'), '2')

    def test_stadium_v12_result_requires_armed_game_and_is_pay_once(self):
        self.reach_stadium()
        options = self.call('game_option.view', game_type='ARENACOACHS').find('game_options')
        self.assertEqual((options.get('innings'), options.get('hitting_difficulty')), ('1', 'Rookie'))
        self.assertIsNotNone(self.quest('view_difficulties', type=0).find('challenge/drop_rate_mods'))
        self.quest('score_post', enable_debug=1)
        with self.assertRaises(ValueError):
            self.quest('stadium_defeated')
        with self.assertRaises(ValueError):
            self.submit_report()
        self.quest('enter_stadium_game')
        launched = self.path.read_bytes()
        self.reconnect()
        self.quest('enter_stadium_game')
        self.assertEqual(self.path.read_bytes(), launched)
        self.assertEqual(self.submit_report(), 'accepted')
        self.assertEqual(self.board().get('num_stadiums_defeated'), '1')
        settled = self.path.read_bytes()
        self.reconnect()
        self.assertEqual(self.submit_report(), 'duplicate')
        self.quest('stadium_defeated')
        with self.assertRaises(ValueError):
            self.submit_report(digest_override='conflict')
        self.assertEqual(self.path.read_bytes(), settled)
        summary = self.call('arena_game.summary', uuid=GAME_UUID).find('arena_game_summary')
        self.assertEqual((summary.get('game_type'), summary.get('sub_mode')), ('Diamond Quest', '8'))
        self.assertEqual(summary.find('game').get('home_runs_1'), '1')
        post_game = self.call('mlb_game.view_post_game', uuid=GAME_UUID).find('post_game')
        self.assertGreater(int(post_game.get('earned_tickets')), 0)

    def test_stadium_report_can_bind_player_as_away(self):
        self.reach_stadium()
        self.quest('enter_stadium_game')
        report = decode_cpu_report(stadium_upload())
        for field in ('teams', 'players', 'totals', 'line_score', 'progress_stats'):
            report[field] = dict(home=report[field]['away'], away=report[field]['home'])
        result = self.dd.record_cpu_report(report, 'away fixture', ACCOUNT_ID, USER_NAME, 1)
        self.assertEqual(result, 'accepted')
        summary = self.call('arena_game.summary', uuid=GAME_UUID).find('arena_game_summary')
        self.assertEqual(summary.get('is_winning_team'), 'true')
        self.assertEqual(summary.find('game').get('away_runs_1'), '1')

    def test_quit_ends_stadium_attempt_without_credit(self):
        self.reach_stadium()
        self.quest('enter_stadium_game')
        self.assertEqual(self.submit_report('QUIT'), 'accepted')
        self.assertEqual(self.dd.state['diamond_quest']['status'], 'lost')
        self.assertEqual(self.board().get('num_stadiums_defeated'), '0')
        self.assertNotIn('progression', self.dd.state)
        with self.assertRaises(ValueError):
            self.quest('stadium_defeated')

    def test_stadium_difficulty_and_packs_survive_failed_extraction_save(self):
        self.reach_stadium()
        options = self.call('game_option.view', game_type='ARENACOACHS', skill_level=9).find('game_options')
        self.assertEqual(options.get('hitting_difficulty'), 'G.O.A.T.')
        self.quest('enter_stadium_game')
        with self.assertRaises(ValueError):
            self.call('game_option.view', game_type='ARENACOACHS', skill_level=4)
        self.assertEqual(self.submit_report(), 'accepted')
        summary = self.call('arena_game.summary', uuid=GAME_UUID).find('arena_game_summary')
        self.assertEqual(summary.get('skill_level_name'), 'G.O.A.T.')
        before = self.path.read_bytes()
        packs = dict(self.dd.state['packs'])
        with patch.object(self.dd, 'save', side_effect=OSError('test disk failure')):
            with self.assertRaises(OSError):
                self.quest('extract_treasure')
        self.assertEqual(self.dd.state['packs'], packs)
        self.assertEqual(self.path.read_bytes(), before)
        self.quest('extract_treasure')
        items = self.quest('view_rewards').findall('challenge/rewards_earned/reward/item')
        self.assertIn(PACKS[SILVER].name, {item.get('name') for item in items})

    def open_opponent(self):
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.OPPONENT_SPACE)
        return self.quest('view_difficulties', type=1, moment_id=dd_quest.MOMENT_ID)

    def test_opponent_forfeit_adjusts_all_recorded_stadium_odds_once(self):
        before = self.quest('view_rewards').findall('challenge/difficulties/difficulty')
        self.assertEqual([(int(row.get('rare_drop_rate')), int(row.get('epic_drop_rate'))) for row in before],
                         [(10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70)])
        encounter = self.open_opponent()
        self.assertEqual(encounter.find('goals/criteria').get('desc'), 'Tally 4 total bases.')
        self.assertEqual(encounter.findall('challenge/perks/perk'), [])
        self.assertEqual(encounter.findall('challenge/yips/yip'), [])
        self.quest('score_post', enable_debug=1)
        self.assertEqual(self.board().get('drop_rate_delta'), '0')
        self.quest('score_post')
        changed = self.path.read_bytes()
        self.reconnect()
        self.quest('score_post')
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertEqual(self.board().get('drop_rate_delta'), '-5')
        after = self.quest('view_rewards').findall('challenge/difficulties/difficulty')
        self.assertEqual([(int(row.get('rare_drop_rate')), int(row.get('epic_drop_rate'))) for row in after],
                         [(5, 0), (15, 1), (25, 5), (40, 15), (65, 30), (95, 65)])

    def test_opponent_moment_win_adjusts_odds_once(self):
        self.open_opponent()
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=str(dd_quest.MOMENT_ID))
        definition = mission.find('SinglesMissionSet/SinglesMission')
        team_id = json.loads(definition.get('PerGameOptions'))['OptionsList'][0]['UsersTeamData']['TeamId']
        roster = self.call('singles_mission.view_teams', team_ids=str(team_id)).find('arena_team')
        self.assertEqual(roster.get('id'), str(team_id))
        self.assertNotIn('moment', self.dd.state)
        situation = self.call('singles_mission.view_situations', situation_ids=str(dd_quest.SITUATION_ID))
        self.assertIsNotNone(situation.find('Situation'))
        self.quest('score_post')
        self.assertEqual(self.board().get('drop_rate_delta'), '-5')
        params = dict(is_coachs_run_moment=True, mission_id=dd_quest.MOMENT_ID, game_id=-1,
                      game_uuid=GAME_UUID, game_state='FINISHED', winning_criteria_achieved='-1',
                      losing_criteria_achieved='', data={
                          'winning_totals': [{'id': -1, 'value': 4, 'success': True}], 'losing_totals': []})
        result = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(result.get('state'), '4')
        recorded = self.path.read_bytes()
        self.reconnect()
        self.call('singles_mission.score_post', **params)
        self.quest('score_post')
        self.assertEqual(self.path.read_bytes(), recorded)
        self.assertEqual(self.board().get('drop_rate_delta'), '3')

    def test_extraction_and_old_upload_pay_once_after_restart(self):
        before = self.path.read_bytes()
        goal = self.quest('view_rewards').find('challenge/goals/goal')
        self.assertEqual(int(goal.get('item_id')), SHOW_PACK)
        self.assertEqual(self.path.read_bytes(), before)
        self.reach_stadium(treasure=True)
        packs = self.show_packs()
        self.assertEqual(self.dd.state.get('solo_stubs', 0), 0)
        with self.assertRaises(ValueError):
            self.quest('extract_treasure')
        self.quest('enter_stadium_game')
        self.assertEqual(self.submit_report(), 'accepted')
        self.quest('stadium_defeated')
        self.assertEqual(self.dd.state.get('solo_stubs', 0), 0)
        packs_before_extraction = self.show_packs()
        self.assertGreaterEqual(packs_before_extraction, packs)
        self.quest('extract_treasure')
        expected = dd_quest.TREASURE_STUBS
        self.assertEqual(self.dd.state['solo_stubs'], expected)
        self.assertEqual(self.show_packs(), packs_before_extraction + 1)
        rewards = self.quest('view_rewards').findall('challenge/rewards_earned/reward')
        self.assertEqual(sum(int(reward.get('stubs')) for reward in rewards), expected)
        extracted = self.path.read_bytes()
        self.reconnect()
        self.quest('extract_treasure')
        self.assertEqual(self.submit_report(), 'duplicate')
        self.assertEqual(self.path.read_bytes(), extracted)

        self.quest('restart', end_reason=2)
        self.start()
        self.assertNotEqual(self.board().get('id'), '1')
        self.assertEqual(self.board().get('num_stadiums_defeated'), '0')
        new_run = self.path.read_bytes()
        self.assertEqual(self.submit_report(), 'duplicate')
        with self.assertRaises(ValueError):
            self.quest('extract_treasure')
        self.assertEqual(self.path.read_bytes(), new_run)
        self.assertEqual(self.dd.state['solo_stubs'], expected)

    def test_continuing_after_first_win_can_forfeit_both_pack_and_treasure(self):
        self.reach_stadium()
        self.quest('enter_stadium_game')
        self.assertEqual(self.submit_report(), 'accepted')
        packs = self.show_packs()
        self.move(dd_quest.STADIUM_SPACE, dd_quest.TREASURE_SPACE)
        self.quest('roll_dice')
        self.move(dd_quest.TREASURE_SPACE, dd_quest.SWEEPER_START)
        self.move(dd_quest.SWEEPER_START, dd_quest.SECOND_STADIUM_SPACE)
        self.quest('enter_stadium_game')
        second_uuid = '00000000-0000-4000-8000-000000002601'
        with self.assertRaises(ValueError):
            self.submit_report('QUIT', second_uuid)
        self.assertEqual(self.submit_report('QUIT', second_uuid, cpu_team=1), 'accepted')
        self.reconnect()
        self.assertEqual(self.dd.state['diamond_quest']['status'], 'lost')
        self.assertEqual(self.show_packs(), packs)
        self.assertEqual(self.dd.state.get('solo_stubs', 0), 0)
        self.assertEqual(self.quest('view_rewards').findall('challenge/rewards_earned/reward'), [])
        with self.assertRaises(ValueError):
            self.quest('extract_treasure')

    def test_abandon_only_retires_the_current_run(self):
        self.start()
        run_id = self.board().get('id')
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.quest('restart', end_reason=2, selected_challenge_id=dd_quest.QUEST_ID)
        retired = self.path.read_bytes()
        self.reconnect()
        self.quest('restart', end_reason=2, selected_challenge_id=dd_quest.QUEST_ID)
        self.assertEqual(self.path.read_bytes(), retired)
        self.assertEqual(self.select()[0].get('started'), '0')
        self.start()
        self.quest('restart', end_reason=2, coachs_run_id=run_id)
        self.assertEqual(self.select()[0].get('started'), '1')
        self.assertNotEqual(self.board().get('id'), run_id)
        self.assertEqual(self.board().get('current_space'), str(dd_quest.START_SPACE))


class DiamondQuestLoopbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_stadium_upload_and_extraction_over_tls(self):
        catalogue = load_catalogue(ROSTER_SOURCE)
        tls = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'dd.json'
            logs = []
            upload = stadium_upload()
            saved = None
            expected_wallet = None
            for reconnect in (False, True):
                dd = DiamondDynasty(path, catalogue)
                reports = Path(directory) / 'reports'
                async with await ol.start_binary(logs.append, port=0, dd=dd, cpu_reports=reports) as server:
                    port = server.sockets[0].getsockname()[1]
                    reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=tls)
                    frames = bytearray()
                    sequence = 0

                    async def request(route, params=None, attachment=None, *, expected_status='0'):
                        nonlocal sequence
                        sequence += 1
                        body = Writer().u32(sequence).string(route).string(json.dumps(params or {}))
                        if attachment is not None:
                            body.u32(1).string('game_data').u32(1).blob(attachment)
                        writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                        await writer.drain()
                        message, answer = await asyncio.wait_for(ol.read_frame(reader, frames), 3)
                        self.assertEqual(message, ol.IDS['olServiceResponse'])
                        reply = ol.Reader(answer)
                        self.assertEqual((reply.u32(), reply.string()), (sequence, route))
                        result = ET.fromstring(reply.string())
                        self.assertEqual(result.findtext('status/id'), expected_status)
                        return result.find('response')

                    try:
                        if not reconnect:
                            await request('arena_team.create', {'name': 'Loopback'})
                            await request('coachs_run.update_active', {'challenge_id': dd_quest.QUEST_ID})
                            await request('coachs_run.move', {'current_space_id': dd_quest.START_SPACE,
                                                              'selected_space_id': float('inf')},
                                          expected_status='1')
                            await request('coachs_run.roll_dice')
                            for source, target in ((dd_quest.START_SPACE, dd_quest.PEANUT_SPACE),
                                                   (dd_quest.PEANUT_SPACE, dd_quest.STADIUM_SPACE)):
                                await request('coachs_run.move', {'current_space_id': source,
                                                                  'selected_space_id': target})
                            await request('coachs_run.enter_stadium_game')
                        await request('mlb_game.create', attachment=upload)
                        if not reconnect:
                            wallet = await request('universal_profile.view_currency')
                            expected_wallet = int(wallet.find('wallet').get('currency'))
                        await request('coachs_run.extract_treasure')
                        rewards = await request('coachs_run.view_rewards')
                        self.assertIsNotNone(rewards.find('challenge/rewards_earned/reward/item'))
                        wallet = await request('universal_profile.view_currency')
                        self.assertEqual(int(wallet.find('wallet').get('currency')), expected_wallet)
                        if reconnect:
                            self.assertEqual(path.read_bytes(), saved)
                        else:
                            saved = path.read_bytes()
                    finally:
                        writer.close()
                        await writer.wait_closed()
            receipts = [line for line in logs if line.startswith('[cpu] receipt')]
            self.assertEqual(receipts, [f'[cpu] receipt accepted for {GAME_UUID}',
                                        f'[cpu] receipt duplicate for {GAME_UUID}'])
            self.assertEqual(len(list(reports.glob('*.bin'))), 1)


if __name__ == '__main__':
    unittest.main()
