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
from dd import DiamondDynasty, TEAM_ID, load_catalogue, load_clubs, load_players
from dd_economy import BALLIN, PACKS, SHOW_PACK
from olserver import ACCOUNT_ID, ROSTER_SOURCE, USER_NAME, Writer, decode_cpu_report, service_reply
from test_game_report import GAME_UUID, fixture


def stadium_upload(outcome='FINISHED', game_uuid=GAME_UUID, *, scheduled=6):
    log = ''.join(
        f'^c51^Inning {inning}:^c50^^n^Orioles batting. ^n^'
        'Runs: 0 Hits: 0 Walks: 0 Errors: 0 Pitches: 3^n^^n^Local batting. ^n^'
        f'Runs: {int(inning == 1)} Hits: {2 * (inning == 1)} Walks: 0 Errors: {int(inning == 1)} Pitches: 5^n^'
        for inning in range(1, scheduled + 1)
    )
    data = bytearray(fixture(outcome, game_uuid, log=log))
    header = Writer().u8(0x18).string('ARENA').string(outcome).string(game_uuid).u32(0)
    sub_mode_offset = len(header.b)
    participant_bytes = 2 * (1 + 3 * 8) + 2 * (1 + 12)
    scheduled_offset = (sub_mode_offset + struct.calcsize('<IQI32x') + participant_bytes
                        + struct.calcsize('<II10xI'))
    struct.pack_into('<I', data, sub_mode_offset, 8)
    struct.pack_into('<I', data, scheduled_offset, scheduled)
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
        row = self.quest('view_challenges').find(f'challenges/challenge[@id="{dd_quest.QUEST_ID}"]')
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
            self.assertEqual(report['line_score']['home']['1'], 1)
        digest = digest_override or hashlib.sha256(data).hexdigest()
        return self.dd.record_cpu_report(report, digest, ACCOUNT_ID, USER_NAME, 1)

    def test_selection_and_start_are_resume_safe(self):
        before = self.path.read_bytes()
        row, challenge = self.select()
        self.assertEqual((row.get('name'), row.get('started')), ('Pipeline Quest', '0'))
        self.assertEqual(self.board().get('challenge_id'), str(challenge))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.quest('update_active', challenge_id=999999999)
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
        self.assertEqual((mystery.get('type'), mystery.get('peanut_gain')), ('2', '500'))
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

    def test_zone_sweeper_loss_preserves_the_quest_and_penalizes_the_wallet_once(self):
        self.dd.save(dict(self.dd.state, diamond_quest_peanuts=1))
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.move(dd_quest.PEANUT_SPACE, dd_quest.MYSTERY_SPACE)
        self.quest('grant_mystery')
        self.move(dd_quest.MYSTERY_SPACE, dd_quest.TREASURE_SPACE)
        self.quest('roll_dice')
        self.move(dd_quest.TREASURE_SPACE, dd_quest.MYSTERY_SPACE)
        self.move(dd_quest.MYSTERY_SPACE, dd_quest.SECOND_OPPONENT_SPACE)
        spine = [dd_quest.BOARD_COORDINATES.index((column, 5)) for column in (7, 8, 9)]
        self.move(dd_quest.SECOND_OPPONENT_SPACE, spine[0])
        self.move(spine[0], spine[1])
        self.move(spine[1], spine[2])
        next_tile = dd_quest.BOARD_COORDINATES.index((9, 6))
        stadium_approach = dd_quest.BOARD_COORDINATES.index((9, 7))
        before = self.board()
        challenge = self.quest('view_difficulties', type=3)
        self.assertEqual(challenge.find('challenge/team').get('name'), 'Yankees')
        self.assertEqual(challenge.find('goals/criteria').get('desc'), 'Defeat opponent in a 3-inning game.')
        with self.assertRaises(ValueError):
            self.move(spine[2], next_tile)
        with self.assertRaises(ValueError):
            self.quest('deduct_peanuts', peanut_percentage=50)
        options = self.call('game_option.view', game_type='ARENACOACHS').find('game_options')
        self.assertEqual(options.get('innings'), '3')
        report = decode_cpu_report(stadium_upload())
        report.update(scheduled=3, teams={'home': 2, 'away': TEAM_ID}, players={'home': 0, 'away': ACCOUNT_ID})
        with self.assertRaises(ValueError):
            self.dd.record_cpu_report(dict(report, scheduled=1), 'one inning', ACCOUNT_ID, USER_NAME, 1)
        self.assertEqual(self.dd.record_cpu_report(report, 'zone loss', ACCOUNT_ID, USER_NAME, 1), 'accepted')
        board = self.board()
        self.assertEqual(board.get('peanuts'), '325')  # (526 + 123) less its floor half.
        self.assertEqual(self.quest('view_rewards').find('challenge').get('earned_peanuts'), '648')
        self.assertEqual(board.get('zone_sweeper_state'), '0')
        for key in ('current_space', 'remaining_moves', 'treasure_count', 'drop_rate_delta', 'uncover_progress',
                    'num_stadiums_defeated'):
            self.assertEqual(board.get(key), before.get(key))
        self.assertEqual(self.dd.state['diamond_quest']['status'], 'active')
        card = board.find('yip_inventory/yip')
        self.assertEqual((card.get('name'), card.get('description'), card.get('games_remaining')),
                         ('Losing Your Nerve', 'Ludicrously DECREASED Pitch Accuracy', '1'))
        changed = self.path.read_bytes()
        self.reconnect()
        self.quest('grant_peanuts', peanut_amount=123)
        self.quest('deduct_peanuts', peanut_percentage=50)
        self.quest('restart_sweeper_cooldown')
        self.quest('give_yip', yip_id=card.get('id'))
        self.assertEqual(self.dd.record_cpu_report(report, 'zone loss', ACCOUNT_ID, USER_NAME, 1), 'duplicate')
        self.assertEqual(self.path.read_bytes(), changed)
        self.move(spine[2], next_tile)
        self.quest('roll_dice')
        self.move(next_tile, stadium_approach)
        self.quest('roll_dice')
        self.move(stadium_approach, dd_quest.SECOND_STADIUM_SPACE)
        self.quest('enter_stadium_game')
        self.submit_report(game_uuid='00000000-0000-4000-8000-000000002601', cpu_team=1)
        self.assertIsNone(self.board().find('yip_inventory/yip'))
        self.assertIsNotNone(self.board().find('expired_yips/yip[@name="Losing Your Nerve"]'))

    def test_previous_sweeper_penalty_is_not_reapplied_after_upgrade(self):
        self.start()
        run = dict(self.dd.state['diamond_quest'], sweeper_encounter=dict(penalty=True, cooldown=True),
                   sweeper_cooldown=2, peanuts=19)
        self.dd.save(dict(self.dd.state, diamond_quest=run, diamond_quest_peanuts=19))
        before = self.path.read_bytes()
        self.reconnect()
        self.quest('deduct_peanuts', peanut_percentage=50)
        self.quest('restart_sweeper_cooldown')
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.board().get('peanuts'), '19')

    def test_stadium_v12_result_requires_armed_game_and_is_pay_once(self):
        self.reach_stadium()
        options = self.call('game_option.view', game_type='ARENACOACHS').find('game_options')
        self.assertEqual((options.get('innings'), options.get('hitting_difficulty')), ('6', 'Rookie'))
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
        settled = self.path.read_bytes()
        self.quest('update_active', challenge_id=dd_quest.QUEST_ID)
        self.assertEqual(self.path.read_bytes(), settled)
        self.quest('restart', end_reason=1)
        self.start()
        self.assertEqual(self.dd.state['diamond_quest']['status'], 'active')
        restarted = self.path.read_bytes()
        self.quest('restart', end_reason=1)
        self.assertEqual(self.path.read_bytes(), restarted)

    def test_selecting_a_lost_quest_after_reconnect_starts_a_new_run(self):
        self.reach_stadium()
        self.quest('enter_stadium_game')
        self.assertEqual(self.submit_report('QUIT'), 'accepted')
        before = self.board().get('id')
        self.reconnect()
        self.call('arena_squad.view_lineup', arena_team_id=TEAM_ID, coachs_run_id=dd_quest.QUEST_ID)
        self.start()
        self.assertEqual(self.dd.state['diamond_quest']['status'], 'active')
        self.assertNotEqual(self.board().get('id'), before)

    def test_stadium_options_use_six_innings_except_the_explicit_guarded_override(self):
        self.reach_stadium()
        options = lambda: self.call('game_option.view', game_type='ARENACOACHS').find('game_options').get('innings')
        with patch.dict('os.environ', {'SHOW26_DQ_TEST_STADIUM_INNINGS': '1',
                                       'LAUNCH_INPUT_GUARD': '0', 'APS5_PAD_FILE_ONLY': '0'}):
            self.assertEqual(options(), '6')
        with patch.dict('os.environ', {'SHOW26_DQ_TEST_STADIUM_INNINGS': '0',
                                       'LAUNCH_INPUT_GUARD': '1', 'APS5_PAD_FILE_ONLY': '1'}):
            self.assertEqual(options(), '6')
        with patch.dict('os.environ', {'SHOW26_DQ_TEST_STADIUM_INNINGS': '1',
                                       'LAUNCH_INPUT_GUARD': '1', 'APS5_PAD_FILE_ONLY': '1'}):
            self.assertEqual(options(), '1')
            self.quest('enter_stadium_game')
        report = decode_cpu_report(stadium_upload(scheduled=1))
        self.assertEqual(report['scheduled'], 1)
        self.assertEqual(self.dd.record_cpu_report(report, 'guarded stadium', ACCOUNT_ID, USER_NAME, 1), 'accepted')

    def test_stadium_uses_difficulty_from_the_native_report(self):
        self.reach_stadium()
        self.call('game_option.view', game_type='ARENACOACHS')
        self.quest('enter_stadium_game')
        report = decode_cpu_report(stadium_upload())
        report['log'] = f"Pitching Difficulty is G.O.A.T.^n^{report['log']}"
        self.assertEqual(self.dd.record_cpu_report(report, 'reported skill', ACCOUNT_ID, USER_NAME, 1), 'accepted')
        summary = self.call('arena_game.summary', uuid=GAME_UUID).find('arena_game_summary')
        self.assertEqual(summary.get('skill_level_name'), 'G.O.A.T.')
        self.quest('extract_treasure')
        rows = self.quest('view_rewards').findall('challenge/rewards_earned/reward')
        self.assertIn(PACKS[BALLIN].name, {row.get('name') for row in rows})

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
        self.assertIn(PACKS[BALLIN].name, {item.get('name') for item in items})

    def open_opponent(self, challenge=dd_quest.QUEST_ID):
        self.quest('update_active', challenge_id=challenge)
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.OPPONENT_SPACE)
        return self.quest('view_difficulties', type=1, moment_id=dd_quest.MOMENT_ID)

    def test_opponent_forfeit_adjusts_all_recorded_stadium_odds_once(self):
        before = self.quest('view_rewards').findall('challenge/difficulties/difficulty')
        self.assertEqual([(int(row.get('base_drop_rate')), int(row.get('rare_drop_rate'))) for row in before],
                         [(10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70)])
        encounter = self.open_opponent()
        advertised = self.board().findall('challenge/opponents/moments/moment')
        self.assertEqual([(r.get('id'), r.get('space_index')) for r in advertised],
                         [(str(dd_quest.MOMENT_ID), str(dd_quest.OPPONENT_SPACE))])
        self.assertEqual([row.get('desc') for row in encounter.findall('goals/criteria')],
                         ['Tally 1 extra-base hit (XBH).', 'Score 1 run.'])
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
        self.assertEqual([(int(row.get('base_drop_rate')), int(row.get('rare_drop_rate'))) for row in after],
                         [(5, 0), (15, 1), (25, 5), (40, 15), (65, 30), (95, 65)])

    def test_quest_odds_and_encounter_modifiers_match_frontend_bindings(self):
        def ui_key(name):
            key = 0
            for byte in name.lower().encode('ascii'):
                key = ((key << 8 | key >> 24) & 0xffffffff) ^ byte
            return key | 0x80000000

        selected, _ = self.select()
        expected = [(10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70)]
        displayed = [
            {ui_key(name): value for name, value in row.attrib.items()}
            for row in selected.findall('difficulties/difficulty')
        ]
        self.assertEqual([(row.get(0xe0762d38), row.get(0xe1763d38)) for row in displayed],
                         [(str(rare), str(epic)) for rare, epic in expected])

        encounter = self.open_opponent()
        preview = encounter.findall('challenge/forfeit_preview/difficulty')
        self.assertEqual([(int(row.get('base_drop_rate')), int(row.get('rare_drop_rate'))) for row in preview],
                         [(5, 0), (15, 1), (25, 5), (40, 15), (65, 30), (95, 65)])
        self.assertEqual(self.board().get('drop_rate_delta'), '0')
        mods = {ui_key(name): value for name, value in encounter.find('challenge/drop_rate_mods').attrib.items()}
        self.assertEqual((mods.get(0xdf1a060a), mods.get(0xdf6b7734)), ('3', '5'))
        self.assertEqual(mods.get(ui_key('quit_mod')), '5')

    def test_opponent_moment_win_adjusts_odds_once(self):
        self.open_opponent()
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=str(dd_quest.MOMENT_ID))
        definition = mission.find('SinglesMissionSet/SinglesMission')
        team_id = json.loads(definition.get('PerGameOptions'))['OptionsList'][0]['UsersTeamData']['TeamId']
        roster = self.call('singles_mission.view_teams', team_ids=str(team_id)).find('arena_team')
        self.assertEqual(roster.get('id'), str(team_id))
        self.assertNotIn('moment', self.dd.state)
        situation = self.call('singles_mission.view_situations', situation_ids=str(dd_quest.SITUATION_ID))
        setup = json.loads(situation.find('Situation').get('data'))
        self.assertEqual([setup[key] for key in ('inning', 'inningIsTop', 'outs', 'runnerOnFirst',
                                                 'runnerOnSecond', 'runnerOnThird')],
                         [1, True, 0, False, True, True])
        unfiltered = self.call('singles_mission.view_situations')
        native = unfiltered.find(f'Situation[@id="{dd_quest.SITUATION_ID}"]')
        self.assertIsNotNone(native)
        self.assertEqual(json.loads(native.get('data')), setup)
        self.quest('score_post')
        self.assertEqual(self.board().get('drop_rate_delta'), '-5')
        params = dict(is_coachs_run_moment=True, mission_id=dd_quest.MOMENT_ID, game_id=-1,
                      game_uuid=GAME_UUID, game_state='FINISHED', winning_criteria_achieved='-1,-2', losing_criteria_achieved='', data={
                          'winning_totals': [{'id': -1, 'value': 1, 'success': True},
                                             {'id': -2, 'value': 1, 'success': True}], 'losing_totals': []})
        result = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(result.get('state'), '4')
        recorded = self.path.read_bytes()
        self.reconnect()
        self.call('singles_mission.score_post', **params)
        self.quest('score_post')
        self.assertEqual(self.path.read_bytes(), recorded)
        self.assertEqual(self.board().get('drop_rate_delta'), '3')
        board = self.board()
        self.assertEqual((board.get('peanuts'), board.get('treasure_count')), ('53', '1'))
        perk = board.find('perk_inventory/perk')
        self.assertEqual((perk.get('name'), perk.get('description')),
                         ('Pulse Pounder', 'Increased Pitch Velocity while losing'))
        self.assertEqual((perk.get('type_id'), perk.get('texture_name')), ('8', 'perks_icon_dq_pulsepounder'))
        possible_perk = board.find('possible_perks/perk')
        self.assertEqual(possible_perk.get('id'), perk.get('id'))
        for effect in (perk, possible_perk):
            self.assertEqual((effect.get('quantity_tab_index'), effect.get('no_sell')), ('-1', '-1'))
        bronze = board.find('challenge/opponents/rewards/reward')
        self.assertEqual((bronze.get('name'), bronze.get('drop_rate')), ('Bronze Pack', '100'))
        self.assertEqual(bronze.find('item').get('texture_name'), 'PACK_TOPPERS_BRONZE')
        won_board = self.path.read_bytes()
        self.quest('grant_perk', perk_id=perk.get('id'))
        self.quest('grant_treasure', treasure_id=bronze.get('id'), gameplay_type=1)
        self.assertEqual(self.path.read_bytes(), won_board)
        self.assertEqual(self.dd.state['solo_stubs'], 1)
        post_game = self.call('mlb_game.view_post_game').find('post_game')
        self.assertEqual(post_game.get('earned_tickets'), '174')
        # The pack stays on the board until a stadium is won and the run is extracted.
        self.assertFalse(any(PACKS[p['product']].name == 'Bronze Pack'
                             for p in self.dd.state['packs'].values()))
        self.move(dd_quest.OPPONENT_SPACE, dd_quest.START_SPACE)
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.quest('roll_dice')
        self.assertEqual([p.get('name') for p in self.board().findall('perk_inventory/perk')],
                         ['Pulse Pounder', 'Oppo-Taco'])
        self.move(dd_quest.PEANUT_SPACE, dd_quest.STADIUM_SPACE)
        before_preview = self.path.read_bytes()
        preview = self.quest('view_difficulties', type=0)
        self.assertEqual([row.get('name') for row in preview.findall('challenge/rewards_earned/reward')],
                         ['Bronze Pack'])
        self.assertEqual(self.path.read_bytes(), before_preview)
        self.quest('enter_stadium_game')
        report_uuid = '00000000-0000-4000-8000-000000002601'
        self.assertEqual(self.submit_report(game_uuid=report_uuid), 'accepted')
        self.assertGreaterEqual(int(self.board().get('treasure_count')), 2)
        visible = self.quest('view_rewards').find('challenge')
        self.assertEqual(visible.get('earned_peanuts'), '337')  # 53 + 25 + 259 before Collect.
        self.assertEqual(visible.get('uncover_progress'), self.board().get('uncover_progress'))
        self.assertEqual(len(visible.findall('rewards_earned/reward')), int(self.board().get('treasure_count')))
        self.assertEqual(self.board().get('drop_rate_delta'), '3')
        self.assertEqual(self.show_packs(), 10)
        self.quest('extract_treasure')
        rewards = self.quest('view_rewards').findall('challenge/rewards_earned/reward')
        self.assertEqual(sum(r.get('name') == 'Bronze Pack' for r in rewards), 1)
        extracted = self.path.read_bytes()
        self.reconnect()
        self.quest('extract_treasure')
        self.assertEqual(self.path.read_bytes(), extracted)

    def test_opponent_requires_both_goals(self):
        self.open_opponent()
        params = dict(is_coachs_run_moment=True, mission_id=dd_quest.MOMENT_ID, game_id=-1,
                      game_uuid=GAME_UUID, game_state='FINISHED', winning_criteria_achieved='-1',
                      losing_criteria_achieved='', data={
                          'winning_totals': [{'id': -1, 'value': 1, 'success': True},
                                             {'id': -2, 'value': 0, 'success': False}], 'losing_totals': []})
        result = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(result.get('state'), '0')
        board = self.board()
        self.assertEqual((board.get('drop_rate_delta'), board.get('peanuts'), board.get('treasure_count')),
                         ('0', '0', '0'))
        self.assertIsNone(board.find('possible_yips/yip'))
        with self.assertRaises(ValueError):
            self.quest('give_yip', yip_id=dd_quest.YIP_ID)
        lost = self.path.read_bytes()
        self.quest('grant_peanuts', peanut_amount=7)
        self.assertEqual(self.path.read_bytes(), lost)

    def test_opponent_wire_uses_batting_run_stat(self):
        self.open_opponent()
        reply = self.call('singles_mission.view_missions_by_ids', moment_ids=str(dd_quest.MOMENT_ID))
        criteria = json.loads(reply.find('SinglesMissionSet/SinglesMission').get('WinningCriteriaDetail'))
        self.assertEqual([(row['mode'], row['field'], row['id']) for row in criteria['stat_conditions']],
                         [('batting', 'XBH', -1), ('batting', 'R', -2)])


    def test_catalogue_projects_recorded_tiers_in_carousel_order(self):
        rows = self.quest('view_challenges').findall('challenges/challenge')
        self.assertEqual(len(rows), 12)
        epic = [[r.get('name').removesuffix(' [local stand-in]') for r in row.findall('rewards/rare_card')]
                for row in rows]
        self.assertEqual(epic, [
            ['Kerry Wood', 'Bo Bichette'], ['Dennis Eckersley', 'George Springer'],
            ['Moonshot Deluxe Pack'], ['Pipeline Choice Pack'], ['All-Star Game Deluxe Pack'],
            ['Dick Allen', 'Gary Sheffield'], ['Fred McGriff', 'Luis Castillo'], ['Johnny Damon', 'Ozzie Smith'],
            ['Michael Young', 'Dave Parker'], ['Pink Egg', 'Purple Egg'], ['Garret Anderson', 'Jonathan Broxton'],
            ['Stan Musial', 'Bob Feller'],
        ])
        self.assertEqual(rows[2].get('num_stadiums'), '3')
        self.assertEqual(rows[2].find('rewards/base_card').get('quantity'), '3')
        self.assertEqual(rows[3].find('rewards/rare_card').get('quantity'), '2')
        self.assertEqual(rows[3].find('rewards/rare_card/item').get('texture_name'), 'CPACK_PIPELINE_CHOOSE3')
        self.assertEqual([item.get('no_sell') for item in rows[0].findall('rewards/rare_card')], ['1', '1'])
        tables = (
            [(85, 80), (90, 85), (95, 90), (100, 95), (100, 100), (100, 100)],
            [(15, 5), (25, 10), (35, 15), (50, 25), (75, 40), (100, 75)],
            [(10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70)],
            [(10, 2), (15, 4), (25, 6), (35, 14), (55, 28), (100, 70)],
            [(30, 24), (35, 26), (45, 34), (55, 48), (75, 60), (100, 100)],
        )
        for row, table in zip(rows, (0, 1, 1, 2, 2, 2, 2, 3, 2, 0, 4, 3), strict=True):
            actual = [(int(d.get('base_drop_rate')), int(d.get('rare_drop_rate')))
                      for d in row.findall('difficulties/difficulty')]
            self.assertEqual(actual, tables[table])
        self.quest('update_active', challenge_id=rows[2].get('id'))
        self.assertEqual(len(self.board().findall('challenge/stadiums/teams/team')), 3)

    def test_odds_clamp_each_adjustment_and_keep_run_progress_when_switching(self):
        quests = self.quest('view_challenges').findall('challenges/challenge')
        challenge = int(quests[-1].get('id'))
        self.open_opponent(challenge)
        params = dict(is_coachs_run_moment=True, mission_id=dd_quest.MOMENT_ID, game_id=-1,
                      game_uuid=GAME_UUID, game_state='FINISHED', winning_criteria_achieved='-1,-2',
                      losing_criteria_achieved='', data={
                          'winning_totals': [{'id': -1, 'value': 1, 'success': True},
                                             {'id': -2, 'value': 1, 'success': True}], 'losing_totals': []})
        self.call('singles_mission.score_post', **params)
        self.move(dd_quest.OPPONENT_SPACE, dd_quest.START_SPACE)
        self.move(dd_quest.START_SPACE, dd_quest.SECOND_OPPONENT_SPACE)
        advertised = self.board().findall('challenge/opponents/moments/moment')
        self.assertEqual([(r.get('id'), r.get('space_index')) for r in advertised],
                         [(str(dd_quest.SECOND_MOMENT_ID), str(dd_quest.SECOND_OPPONENT_SPACE))])
        self.quest('view_difficulties', type=1, moment_id=advertised[0].get('id'))
        self.quest('score_post')
        after = self.quest('view_rewards').findall('challenge/difficulties/difficulty')
        self.assertEqual([(int(r.get('base_drop_rate')), int(r.get('rare_drop_rate'))) for r in after],
                         [(8, 0), (13, 2), (23, 4), (33, 12), (53, 26), (95, 68)])
        self.quest('update_active', challenge_id=dd_quest.QUEST_ID)
        self.assertEqual((self.board().get('peanuts'), self.board().get('treasure_count')), ('53', '0'))
        self.reconnect()
        self.quest('update_active', challenge_id=challenge)
        self.assertEqual((self.board().get('peanuts'), self.board().get('treasure_count')), ('53', '1'))

    def test_cleveland_opponent_banks_life_line_and_its_recorded_peanuts(self):
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        cleveland_space = dd_quest.BOARD_COORDINATES.index((5, 7))
        self.move(dd_quest.PEANUT_SPACE, cleveland_space)
        moment = int(self.board().find('challenge/opponents/moments/moment').get('id'))
        goals = self.quest('view_difficulties', type=1, moment_id=moment)
        self.assertEqual(goals.find('goals/criteria').get('desc'), 'Score 1 run.')
        self.assertEqual(goals.find('challenge/team').get('id'), '6')
        params = dict(is_coachs_run_moment=True, mission_id=moment, game_id=-1, game_uuid=GAME_UUID,
                      game_state='FINISHED', winning_criteria_achieved='-2', losing_criteria_achieved='',
                      data={'winning_totals': [{'id': -2, 'value': 1, 'success': True}], 'losing_totals': []})
        result = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(result.get('state'), '4')
        board = self.board()
        self.assertEqual((board.get('peanuts'), board.get('treasure_count'), board.get('drop_rate_delta')),
                         ('66', '1', '3'))
        card = board.find('perk_inventory/perk')
        self.assertEqual((card.get('name'), card.get('description')),
                         ('Life Line', 'Contact boost with runners on base and 2 outs'))
        post_game = self.call('mlb_game.view_post_game').find('post_game')
        self.assertEqual(post_game.get('earned_tickets'), '137')
        self.assertEqual(self.dd.state.get('solo_stubs', 0), 0)

    def test_mini_boss_advertises_nine_outs_and_pays_silver_once(self):
        self.start()
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.OPPONENT_SPACE)
        space = dd_quest.BOARD_COORDINATES.index((4, 6))
        self.move(dd_quest.OPPONENT_SPACE, space)
        board = self.board()
        self.assertEqual(int(board.get('bits').split(',')[space]) & 31, 5)
        boss = board.find('challenge/mini_bosses/moments/moment')
        mission_id = int(boss.get('id'))
        challenge = self.quest('view_difficulties', type=2, moment_id=mission_id)
        self.assertEqual(challenge.find('goals/criteria').get('desc'), 'Take the lead before running out of outs.')
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=str(mission_id))
        definition = mission.find('SinglesMissionSet/SinglesMission')
        options = json.loads(definition.get('PerGameOptions'))['OptionsList'][0]
        self.assertEqual(options['DurationData'], {'Type': 'outs', 'Value': 9})
        self.assertEqual(options['OpponentTeamData']['TeamId'], 6)
        self.assertIn('Feller', definition.get('Name'))
        self.dd.clubs = load_clubs(ROSTER_SOURCE, load_players(ROSTER_SOURCE))
        self.call('singles_mission.view_teams', team_ids=str(dd_quest.MOMENT_TEAM_ID))
        roster = self.call('arena_team.view_by_team', team_id=6)
        starter = next(row for row in roster.findall('arena_players/arena_player')
                       if row.get('pitching_role') == '1' and row.get('pitching_position') == '0')
        if any(c.imported and c.imported['name'] == 'Bob Feller' for c in self.dd.cards.values()):
            self.assertEqual(starter.get('last_name'), 'Feller')
        else:
            self.assertEqual(int(starter.get('item_id')), self.dd.clubs[6][2]['starters'][0])
        params = dict(is_coachs_run_moment=True, mission_id=mission_id, game_id=-1, game_uuid=GAME_UUID,
                      game_state='FINISHED', winning_criteria_achieved='-2', losing_criteria_achieved='',
                      data={'winning_totals': [{'id': -2, 'value': 1, 'success': True}], 'losing_totals': []})
        receipt = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(receipt.get('state'), '4')
        board = self.board()
        self.assertEqual((board.get('peanuts'), board.get('treasure_count'), board.get('drop_rate_delta')),
                         ('38', '1', '3'))
        self.assertEqual(board.find('perk_inventory/perk').get('name'), 'Down But Not Out')
        self.assertEqual(board.find('challenge/mini_bosses/rewards/reward').get('name'), 'Silver Pack')
        paid = self.path.read_bytes()
        self.reconnect()
        self.call('singles_mission.score_post', **params)
        self.assertEqual(self.path.read_bytes(), paid)

    def test_stadium_difficulty_shows_only_that_stadiums_rewards(self):
        quests = self.quest('view_challenges').findall('challenges/challenge')
        self.quest('update_active', challenge_id=quests[-1].get('id'))
        board = self.board()
        stadium = board.find(f'challenge/stadiums/teams/team[@space_index="{dd_quest.SECOND_STADIUM_SPACE}"]')
        self.assertEqual((stadium.get('id'), stadium.get('stadium_id')), ('6', '6'))
        self.quest('roll_dice')
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.move(dd_quest.PEANUT_SPACE, dd_quest.STADIUM_SPACE)
        challenge = self.quest('view_difficulties', type=0)
        self.assertEqual(challenge.find('goals/criteria').get('desc'), 'Defeat the opposing team.')
        rare = challenge.findall('challenge/rewards/base_card')
        epic = challenge.findall('challenge/rewards/rare_card')
        self.assertEqual([r.get('name').removesuffix(' [local stand-in]') for r in rare], ['Bobby Grich'])
        self.assertEqual([r.get('name').removesuffix(' [local stand-in]') for r in epic], ['Stan Musial'])
        reward = challenge.find('challenge/rewards/guaranteed_reward')
        self.assertEqual(reward.get('name'), 'The Show Pack')

    def test_chaser_and_magnifier_follow_player_steps_once(self):
        self.start()
        old = int(self.board().get('current_sweeper_space'))
        self.assertEqual(self.board().get('zone_sweeper_state'), '1')
        self.assertEqual(self.board().get('uncover_progress'), '2')
        self.quest('roll_dice')
        self.assertEqual(int(self.board().get('current_sweeper_space')), old)
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        new = int(self.board().get('current_sweeper_space'))
        self.assertEqual(dd_quest.BOARD_COORDINATES[new],
                         (dd_quest.BOARD_COORDINATES[old][0] + 1, dd_quest.BOARD_COORDINATES[old][1]))
        self.reconnect()
        self.move(dd_quest.START_SPACE, dd_quest.PEANUT_SPACE)
        self.assertEqual(int(self.board().get('current_sweeper_space')), new)
        self.move(dd_quest.PEANUT_SPACE, dd_quest.START_SPACE)
        self.assertEqual(self.board().get('uncover_progress'), '6')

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
        self.assertEqual(self.select()[0].get('started'), '0')
        carried = self.board().get('peanuts')

        self.quest('restart', end_reason=2)
        self.start()
        self.assertNotEqual(self.board().get('id'), '1')
        self.assertEqual(self.board().get('peanuts'), carried)
        self.assertEqual(self.board().get('earned_peanuts'), '0')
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
        bend = dd_quest.BOARD_COORDINATES.index((8, 8))
        self.move(dd_quest.TREASURE_SPACE, bend)
        self.move(bend, dd_quest.SECOND_STADIUM_SPACE)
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
