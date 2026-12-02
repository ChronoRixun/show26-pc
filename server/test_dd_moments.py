import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dd import DiamondDynasty, TEAM_ID, load_catalogue
from olserver import ROSTER_SOURCE


class LocalMomentTest(unittest.TestCase):
    def test_launch_criteria_and_single_reward(self):
        catalogue = load_catalogue(ROSTER_SOURCE)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.json'
            dd = DiamondDynasty(path, catalogue)

            def call(route, **params):
                return ET.fromstring(dd.reply(route, params))

            call('arena_team.create', name='Local')
            group = call('singles_mission.view_groups').find('SinglesMissionGroups/Group')
            self.assertEqual(group.get('unlockCriteriaInitialState'), '2')
            tile = call('singles_mission.view_sets', group_ids=group.get('id')).find('SinglesMissionGroup/Set')
            self.assertEqual(tile.get('UnlockCriteriaInitialState'), '2')
            mission = call('singles_mission.view_missions', set_ids=tile.get('Id')).find(
                'SinglesMissionSet/SinglesMission')
            opts = json.loads(mission.get('PerGameOptions'))['OptionsList'][0]
            situation = call('singles_mission.view_situations',
                             situation_ids=opts['StartingSituationData']['situationId']).find('Situation')
            self.assertEqual(json.loads(situation.get('data'))['strikes'], 2)
            params = dict(mission_id=mission.get('Id'), game_id=-1,
                          game_state='FINISHED', game_uuid='6e751933-7f29-49da-ba5c-ecc97f7c8d6d',
                          winning_criteria_achieved='-1', losing_criteria_achieved='',
                          data={'winning_totals': [{'id': -1, 'value': 1, 'success': True}], 'losing_totals': []})
            with self.assertRaises(ValueError):
                call('singles_mission.score_post', **params)
            call('singles_mission.view_teams', team_ids=TEAM_ID)
            call('raids.start_node')
            dd = DiamondDynasty(path, catalogue)
            won = call('singles_mission.score_post', **params)
            self.assertEqual(won.find('SinglesMissionProgress').get('state'), '4')
            self.assertEqual(dd.state['solo_stubs'], 100)
            saved = path.read_bytes()
            dd = DiamondDynasty(path, catalogue)
            call('singles_mission.score_post', **params)
            self.assertEqual(path.read_bytes(), saved)
