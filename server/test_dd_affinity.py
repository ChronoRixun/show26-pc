from dataclasses import replace
from copy import deepcopy
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_affinity as affinity
import dd_economy as economy
import dd_programs as programs
from dd import DiamondDynasty, load_catalogue
from olserver import ROSTER_SOURCE
from test_dd_programs import assert_tier_pays_once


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
            self.assertEqual(track.provenance,
                             'recorded' if track.club in (affinity.BLUE_JAYS, affinity.BRAVES) else affinity.TEMPLATE)
        blue_jays = self.call('program.view', program_id=affinity.TRACK_BASE + affinity.BLUE_JAYS).find('program')
        self.assertEqual(blue_jays.find("rewards/reward[@level='11']/extras/extra").get('amount'), '4500')
        self.assertEqual(blue_jays.find(".//goal[@name='Flip the Script']").get('tickets'), '10000')
        groups = self.call('singles_mission.view_groups').findall('SinglesMissionGroups/Group')
        self.assertEqual(sum(group.get('name').startswith('Team Affinity: Jolt') for group in groups), 12)

    def test_old_fan_icon_survives_without_skipping_the_first_pack(self):
        fan = affinity.FANS[affinity.BLUE_JAYS]
        icon = programs.local_id('item', 'Blue Jays #1 Fan Icon')
        state = dict(self.dd.state, dd_programs={str(fan.id): dict(
            points=10000, tiers=[10000], units={'team-build': 40}, receipts=['owned-40'])})
        economy.give_item(state, icon, no_sell=True)
        self.assertEqual(fan.levels[-1][1][0].value, icon)
        before = len(state['packs'])
        first, *remaining = fan.tasks
        self.assertTrue(programs.credit(self.dd, state, fan, 'first', {first.key: first.target * first.scale}))
        self.assertEqual(programs.saved_program(state, fan)['points'], 10000)
        self.assertEqual(len(state['packs']), before + 1)
        self.assertTrue(programs.credit(self.dd, state, fan, 'remaining', {
            task.key: task.target * task.scale for task in remaining}))
        self.assertEqual(programs.saved_program(state, fan)['points'], 110000)
        self.assertEqual(state['owned_items'][str(icon)], 1)
        self.dd.save(state)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('program.view', program_id=fan.id)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_braves_recorded_track_and_uniform_choice(self):
        track = affinity.TRACKS[affinity.BRAVES]
        view = self.call('program.view', program_id=track.id)
        for level, expected in ((5, 'Tom Glavine'), (8, 'Hank Aaron'), (15, 'Greg Maddux'),
                                (20, 'Terry Pendleton')):
            face = view.find(f".//reward[@level='{level}']/item")
            self.assertEqual((face.get('name'), face.get('team_id')), (expected, str(affinity.BRAVES)))
        self.assertEqual(view.find(".//reward[@level='1']/item").get('name'), 'Sizzle')
        self.assertEqual(view.find(".//reward[@level='18']/extras/extra").get('amount'), '1500')
        choice = view.find(".//reward[@level='19']/item")
        self.assertEqual(choice.get('quantity'), '2')
        self.assertEqual(len(choice.findall('item_exclusives/item_exclusive')), 13)
        self.assertEqual(programs.PACK_RULES[int(choice.get('id'))].rounds[0][0], 3)
        tasks = [(task.target, task.points) for task in track.tasks[2:]]
        self.assertEqual(tasks, [(2026, 15000), (15, 5000), (1, 5000), (10, 10000), (5, 10000),
                                 (9, 10000), (20, 10000), (500, 15000), (100, 15000)])
        self.assertEqual(sum(task.points for task in track.tasks if not task.repeatable), 100000)
        pendleton, maddux = (moment for moment in affinity.MOMENTS if moment.club == affinity.BRAVES)
        self.assertEqual(programs.moment_requirements(pendleton), ('batting', (('H', 1), ('RBI', 1)), ()))
        self.assertEqual(programs.moment_requirements(maddux),
                         ('pitching', (('IP', 1), ('K', 1)), (('H', 1),)))

    def test_braves_fan_tasks_and_local_templates(self):
        braves = affinity.FANS[affinity.BRAVES]
        self.assertEqual(braves.name, 'Atlanta Braves #1 Fan')
        self.assertEqual(braves.provenance, 'recorded')
        self.assertEqual([task.target for task in braves.tasks],
                         [500, 500, 7500, 25000, 50000, 75000, 100000, 237, 54, 417, 733])
        self.assertTrue(all(task.points == 10000 and not task.repeatable for task in braves.tasks))
        self.assertIn('Complete the Braves Live Series Collection to unlock Andruw Jones!', braves.tasks[1].description)
        for fan in affinity.FANS:
            self.assertEqual([p for p, _ in fan.levels], list(range(10000, 120000, 10000)))
            if fan is not braves:
                self.assertIn('local', fan.subtitle.lower())
                self.assertTrue(all('local' in task.provenance for task in fan.tasks[-4:]))
        for track in affinity.TRACKS:
            self.assertEqual([(t.stat, t.target, t.points) for t in track.tasks[2:]],
                             [(t.stat, t.target, t.points) for t in affinity.TRACKS[affinity.BRAVES].tasks[2:]])

    def test_only_the_fan_icon_is_no_sell_for_all_clubs(self):
        for fan in affinity.FANS:
            with self.subTest(club=fan.name):
                view = self.call('program.view', program_id=fan.id)
                rewards = view.findall('program/rewards/reward')
                self.assertEqual([row.get('no_sell') for row in rewards], ['-1'] * 10 + ['1'])
                self.assertEqual([row.find('item').get('no_sell') for row in rewards], ['-1'] * 10 + ['1'])

    def test_every_affinity_and_fan_tier_pays_once(self):
        for program in affinity.PROGRAMS:
            for stop in range(1, len(program.levels) + 1):
                with self.subTest(program=program.name, stop=stop):
                    assert_tier_pays_once(self, self.dd, program, stop)

    def test_legacy_track_receipts_still_protect_paid_tiers(self):
        track = affinity.TRACKS[affinity.BLUE_JAYS]
        state = dict(self.dd.state, dd_programs={str(track.id): dict(
            points=15000, tiers=[2500, 5000, 10000, 15000], receipts=['old-game'],
            units={'club-pxp': 6000, 'club-strikeouts': 15, 'club-innings': 15})})
        before = deepcopy(state)
        self.assertFalse(programs.credit(self.dd, state, track, 'old-game', {'club-pxp': 6000}))
        self.assertEqual(state, before)
        programs.credit(self.dd, state, track, 'new-game', {'club-pxp': 6077, 'club-strikeouts': 1})
        self.assertEqual(programs.saved_program(state, track)['points'], 15000)
        programs.credit(self.dd, state, track, 'next-game', {'club-pxp': 1, 'club-innings': 12})
        self.assertEqual(programs.saved_program(state, track)['points'], 40000)
        self.assertEqual(programs.saved_program(state, track)['tiers'],
                         [2500, 5000, 10000, 15000, 20000, 25000, 30000, 35000, 40000])

    def test_fan_card_mission_credits_only_trusted_exact_edition(self):
        fan = affinity.FANS[affinity.BRAVES]
        andrews = [card for card in self.dd.cards.values() if card.imported
                   and card.imported['name'] == 'Andruw Jones']
        exact = next(card.item for card in andrews if card.imported['series'] == 'Postseason')
        other = next(card.item for card in andrews if card.item != exact)
        totals = {'home': {'hits': 0, 'runs': 0}, 'away': {'runs': 0}}
        line = {'pitching_outs': 38}
        state = dict(self.dd.state)
        for n, item, allowed in ((1, other, (other,)), (2, exact, ()), (3, exact, (exact,))):
            report = dict(uuid=f'fan-game-{n}', totals=totals, card_stats={'home': {item: line}})
            programs.record_game(self.dd, state, report, 'home', 'Play vs CPU',
                                 extra_programs=(fan,), allowed_items=allowed)
            self.assertEqual(programs.saved_program(state, fan).get('points', 0), 10000 if n == 3 else 0)
        self.assertEqual(programs.saved_program(state, fan)['tiers'], [10000])
        self.assertEqual(programs.saved_program(state, fan)['units']['player-2'], 1500)

    def test_fan_bundle_opens_into_packs_once(self):
        fan = affinity.FANS[affinity.BRAVES]
        state = deepcopy(self.dd.state)
        bundle = fan.levels[3][1][0]
        bundle_id, _ = programs.grant(self.dd, state, bundle)
        self.dd.save(state)
        reply = self.call('inventory.open_pack', item_id=bundle_id).findall('items/item')
        self.assertEqual([row.get('no_sell') for row in reply], ['0'] * 5)
        granted = {row.get('granted_pack_id') for row in reply}
        self.assertEqual(len(granted), 5)
        self.assertEqual([self.dd.state['packs'][pick]['product'] for pick in granted], [economy.SHOW_PACK] * 5)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('inventory.open_pack', item_id=bundle_id)
        self.assertEqual(saved, self.path.read_bytes())

    def test_toronto_reward_faces_use_native_fields(self):
        reply = self.call('program.view', program_id=affinity.TRACK_BASE + affinity.BLUE_JAYS)
        for level, field, value, category in (
                (1, 'texture_name', 'UNLOCKABLE_STADIUMSOUNDS', '10001'),
                (3, 'texture_name_lg', 'ICON_TOR_RETRO_LG', '10005'),
                (4, 'texture_name_sm', 'PROFILEBANNER_TOR_SM', '10006'),
                (10, 'texture_name_lg', 'ICON_TOR_MASCOT_LG', '10005'),
                (12, 'texture_name_lg', 'ICON_TOR_CITYCONNECT_LG', '10005')):
            item = reply.find(f".//reward[@level='{level}']/item")
            self.assertEqual((item.get('type_id'), item.get('sub_category_id'), item.get(field),
                              item.get('no_sell'), item.get('quantity')), ('7', category, value, '1', '1'))
        self.assertEqual(reply.find(".//reward[@level='5']/item").get('team_id'), '4')

    def test_club_without_city_connect_uses_the_braves_reward_types(self):
        reply = self.call('program.view', program_id=affinity.TRACK_BASE + 2)
        for stop, kind in ((12, '6'), (13, '4'), (14, '4')):
            self.assertEqual(reply.find(f".//reward[@level='{stop}']/item").get('type_id'), kind)

    def test_topps_program_and_mission_group_use_a_renderable_hyphen(self):
        reply = self.call('program.view', program_id=programs.TOPPS)
        names = [value for row in reply.iter() for value in row.attrib.values()
                 if value.startswith('2026 Topps Update Series Baseball') and 'Black Gold' in value]
        self.assertTrue(names)
        self.assertEqual(set(names), {'2026 Topps Update Series Baseball - Black Gold'})

    def test_standins_keep_saved_ids_and_reuse_the_same_players_art(self):
        player = next(c for c in self.dd.cards.values() if c.team == affinity.BLUE_JAYS)
        player = replace(player, last='TestPortrait', art=('TEST_PORTRAIT', 123, 0))
        self.dd.bind_reward_metadata([], [player], {}, {})
        spec = programs.card(f'{player.first} {player.last}', 'Unlisted Series', 99).value
        face = economy.item_fields(self.dd, spec.standin)
        self.assertEqual((face['team_id'], face['actionshot_handle'], face['actionshot_id']),
                         (affinity.BLUE_JAYS, 'TEST_PORTRAIT', 123))
        previously_saved = programs.CardSpec('Blue Jays Future Stars (name unread)', 'Future Stars', 83)
        current = affinity.TRACKS[affinity.BLUE_JAYS].levels[4][1][0]
        self.assertEqual(programs.local_id('card', repr(previously_saved)), current.value.standin)

    def test_finest_baz_updates_the_legacy_standin_and_resolves_the_catalogue_edition(self):
        spec = programs.FINEST_CARDS[0].value
        legacy = programs.CardSpec('Paz', '2026 Finest', 99)
        self.assertEqual(spec.name, 'Shane Baz')
        self.assertEqual(spec.standin, programs.local_id('card', repr(legacy)))
        self.assertEqual(economy.item_fields(self.dd, spec.standin)['team_id'], 0)
        editions = [c for c in self.dd.cards.values() if c.imported and
                    (c.imported['name'], c.imported['series']) == ('Shane Baz', '2026 Finest')]
        if editions:
            self.assertEqual(programs.resolve(self.dd, spec), editions[0].item)
