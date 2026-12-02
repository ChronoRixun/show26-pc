import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dd import DiamondDynasty, TEAM_ID, load_catalogue
from olserver import ACCOUNT_ID, ROSTER_SOURCE, USER_NAME


class LocalConquestTest(unittest.TestCase):
    def test_turn_and_finished_game_persist_without_duplicate_reward(self):
        catalogue = load_catalogue(ROSTER_SOURCE)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.json'
            dd = DiamondDynasty(path, catalogue)

            def call(route, **params):
                return ET.fromstring(dd.reply(route, params))

            call('arena_team.create', name='Local')
            campaign = call('arena_quests.view_challenges').find('challenges/challenge')
            call('arena_quests.update_active', challenge_id=campaign.get('id'))
            board = call('arena_quests.view').find('quests/quest')
            self.assertEqual(len(board.get('bits').split(',')), 387)
            for phase in ('3', '4', '5', '0'):
                call('arena_quests.skip_phase')
                changed = path.read_bytes()
                call('arena_quests.skip_phase')
                self.assertEqual(path.read_bytes(), changed)
                board = call('arena_quests.view').find('quests/quest')
                self.assertEqual(board.get('phase'), phase)
            self.assertEqual(board.get('turn'), '2')
            self.assertIsNotNone(call('arena_quests.challenge_team_view', terr_id_from=107,
                                      terr_id_to=108).find('challenge/skill_level'))
            call('game_option.view', game_type='ARENACONQ')
            game_uuid = '41e40f8d-b784-4c34-b09e-b9376661b41e'
            report = dict(game_uuid=game_uuid, game_type='ARENA', outcome='FINISHED', scheduled=1,
                          sub_mode=9, teams={'home': 0, 'away': TEAM_ID},
                          players={'home': 0, 'away': ACCOUNT_ID}, line_score={'home': {'1': 0}, 'away': {'1': 1}},
                          totals={'home': dict(hits=0, runs=0, errors=0), 'away': dict(hits=1, runs=1, errors=0)})
            self.assertEqual(dd.record_cpu_report(report, 'fixture', ACCOUNT_ID, USER_NAME, 1), 'awaiting fight')
            self.assertEqual(dd.state.get('solo_stubs', 0), 0)
            call('arena_quests.fight', terr_from=107, terr_id=108, action=1, skill_level=4, uuid=game_uuid)
            self.assertEqual(dd.state['conquest']['cells']['108'][0], 30)
            self.assertEqual(dd.state['solo_stubs'], 100)
            summary = call('arena_game.summary', uuid=game_uuid).find('arena_game_summary')
            self.assertEqual(summary.get('game_type'), 'Conquest')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, catalogue)
            self.assertEqual(dd.record_cpu_report(report, 'fixture', ACCOUNT_ID, USER_NAME, 2), 'duplicate')
            self.assertEqual(path.read_bytes(), saved)
