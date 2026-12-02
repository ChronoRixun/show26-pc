import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dd import DiamondDynasty, load_clubs, load_players, starter_catalogue
from olserver import ACCOUNT_ID, ROSTER_SOURCE


class LocalShowdownTest(unittest.TestCase):
    def test_draft_then_one_node_pays_once(self):
        players = load_players(ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.json'
            dd = DiamondDynasty(path, *args)

            def call(route, **params):
                return ET.fromstring(dd.reply(route, params))

            call('arena_team.create', name='Local')
            campaign = call('raids.enter').find('AvailableRaids/Raid')
            raid = campaign.get('Id')
            self.assertEqual([row.get('type') for row in campaign.findall('Node')], ['1', '4'])
            team = call('raids.create_team', raid_id=raid).findtext('TeamId')
            self.assertEqual(call('raids.create_team', raid_id=raid).findtext('TeamId'), team)
            self.assertEqual(call('raids.pay_entry_fees', team_id=team, raid_id=raid).findtext('StateId'), '1')
            offers = call('raids.get_picks', raid_team_id=team).findall('arena_cards/arena_card')
            self.assertEqual(len(offers), 4)
            result = dict(raid_id=raid, team_id=team, player_id=ACCOUNT_ID, node_index=0, raid_success=True)
            with self.assertRaises(ValueError):
                call('raids.update_progress', **result)
            pick = offers[0].get('item_id')
            self.assertEqual(call('raids.pick_card', raid_team_id=team, item_mlb_player_id=pick)
                             .find('raid').get('pick_accepted'), '1')
            roster = call('raids.view_team', raid_team_id=team).findall('arena_players/arena_player')
            self.assertIn(pick, [row.get('item_id') for row in roster])
            self.assertEqual(len({row.get('roster_player_id') for row in roster}), 26)
            nodes = call('raids.get_progress', team_id=team).findall('RaidProgress/Data/Node')
            self.assertEqual([row.get('State') for row in nodes], ['3', '4'])
            moment_id, panel_id = (row.get('MomentId') for row in nodes)
            definitions = call('singles_mission.view_missions_by_ids', moment_ids=f'{moment_id},{panel_id}')
            self.assertEqual([row.get('Id') for row in definitions.findall('SinglesMissionSet/SinglesMission')],
                             [moment_id, panel_id])
            situation = call('arena_tutorial.singles_mission.view_situations').find('Situation')
            self.assertEqual(situation.get('id'), moment_id)
            with self.assertRaises(ValueError):
                call('raids.start_node', team_id=team, raid_id=raid, node_index=1)
            call('raids.start_node', team_id=team, raid_id=raid, node_index=0)
            dd = DiamondDynasty(path, *args)
            receipt = call('raids.update_progress', **result)
            self.assertEqual(receipt.find('RaidProgress').get('State'), '3')
            self.assertEqual(dd.state['solo_stubs'], 100)
            original = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            call('raids.update_progress', **result)
            self.assertEqual(path.read_bytes(), original)
