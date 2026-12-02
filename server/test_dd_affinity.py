import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_affinity as affinity
import dd_economy as economy
from dd import DiamondDynasty, load_catalogue
from olserver import ROSTER_SOURCE


class TeamAffinityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'profile.json'
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('arena_team.create', name='Local')

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def test_leagues_tracks_provenance_and_division_moments(self):
        for group, expected in ((affinity.AL_GROUP, range(15)), (affinity.NL_GROUP, range(15, 30))):
            reply = self.call('program.team_progress', program_group_id=group)
            teams = reply.findall('teams/team')
            self.assertEqual([int(team.get('id')) for team in teams], list(expected))
            self.assertTrue(all(len(team.findall('programs/program')) == 2 for team in teams))
        for track in affinity.TRACKS:
            self.assertEqual((len(track.levels), track.levels[-1][0]), (20, 100000))
            self.assertEqual(track.provenance, 'recorded' if track.club == affinity.BLUE_JAYS else affinity.TEMPLATE)
        blue_jays = self.call('program.view', program_id=affinity.TRACK_BASE + affinity.BLUE_JAYS).find('program')
        self.assertEqual(blue_jays.find("rewards/reward[@level='11']/extras/extra").get('amount'), '4500')
        self.assertEqual(blue_jays.find(".//goal[@name='Flip the Script']").get('tickets'), '10000')
        groups = self.call('singles_mission.view_groups').findall('SinglesMissionGroups/Group')
        self.assertEqual(sum(group.get('name').startswith('Team Affinity: Jolt') for group in groups), 12)

    def test_team_build_counts_owned_editions_and_pays_once(self):
        club = affinity.BLUE_JAYS
        target = affinity.FANS[club].tasks[0].target
        base = self.dd.base_owned(self.dd.state)
        initial = affinity.owned_count(self.dd, self.dd.state, club)
        cards = [card.item for card in self.dd.cards.values() if card.team == club and card.item not in base]
        self.assertTrue(len(cards) >= target)
        state = dict(self.dd.state)
        for item in cards[:target - initial - 1]:
            economy.give_item(state, item)
        economy.give_item(state, cards[0])
        self.dd.save(state)
        program_id = affinity.FAN_BASE + club
        before = self.call('program.view', program_id=program_id).find('program')
        self.assertEqual(int(before.find('.//goal').get('progress_current')), target - 1)
        self.assertEqual(before.get('tickets_earned'), '0')
        economy.give_item(state, cards[target - initial - 1])
        self.dd.save(state)
        after = self.call('program.view', program_id=program_id).find('program')
        self.assertEqual(after.get('tickets_earned'), '10000')
        item = affinity.FANS[club].levels[0][1][0].value
        self.assertEqual(self.dd.state['owned_items'][str(item)], 1)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('program.view', program_id=program_id)
        self.assertEqual(self.path.read_bytes(), saved)
