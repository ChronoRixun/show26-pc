import json
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_affinity
import dd_moments
import dd_programs
from dd import DiamondDynasty, load_catalogue, load_clubs, load_players
from olserver import ROSTER_SOURCE


class MainMenuMomentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ROSTER_SOURCE)
        cls.catalogue = load_catalogue(ROSTER_SOURCE, players=players)
        cls.clubs = load_clubs(ROSTER_SOURCE, players)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'profile.json'
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)

    def call(self, route, **params):
        reply = self.dd.reply(route, params)
        self.assertIsNotNone(reply, route)
        return ET.fromstring(reply)

    def menu(self):
        group_list = self.call('singles_mission.get_groups_list', raid_groups=0).find('SinglesMissionGroups')
        ids = group_list.get('ids').split(',')
        return self.call('singles_mission.view_groups', group_ids=ids).findall('SinglesMissionGroups/Group')

    def sets(self, group):
        return self.call('singles_mission.view_sets', group_ids=group.get('id')).findall('SinglesMissionGroup/Set')

    def missions(self, *sets):
        ids = ','.join(row.get('Id') for row in sets)
        return self.call('singles_mission.view_missions', set_ids=ids).findall('SinglesMissionSet/SinglesMission')

    def test_teamless_index_preserves_recorded_categories_and_contains_playable_sets(self):
        checksum = self.call('singles_mission.get_checksum').find('Checksum').get('value')
        self.assertEqual(len(checksum), 64)
        categories = self.menu()
        self.assertEqual([row.get('name') for row in categories],
                         ['Themed Programs', 'Spotlight Programs', 'Player Programs', 'Team Affinity'])
        themed, spotlight, players, affinity = [self.sets(group) for group in categories]
        self.assertEqual([len(sets) for sets in (themed, spotlight, players, affinity)], [51, 26, 18, 12])
        self.assertEqual((themed[0].get('Name'), themed[-1].get('Name')), ('All-Time Teams Extreme', 'Starter'))
        self.assertEqual((spotlight[0].get('Name'), spotlight[-1].get('Name')),
                         ('September Spotlight Drop 4', 'April Spotlight Drop 1'))
        self.assertEqual((players[0].get('Name'), players[-1].get('Name')),
                         ('Max Scherzer Program', 'Travis Hafner Program'))
        self.assertTrue(all(row.get('NumGames') == '5' for row in affinity))
        seen = {dd_moments.GROUP_ID, dd_moments.SET_ID, dd_moments.MISSION_ID, dd_moments.SITUATION_ID}
        seen.update(identifier for entry in (*dd_programs.MOMENTS, *dd_affinity.MOMENTS)
                    for identifier in (entry.id, entry.group_id, entry.set_id, entry.team_id, entry.situation_id))
        all_ids = [int(row.get('id')) for row in categories]
        batting_run_goal = False
        for section in (themed, spotlight, players, affinity):
            all_ids.extend(int(row.get('Id')) for row in section)
            moments = self.missions(*section)
            self.assertEqual(len(moments), sum(int(row.get('NumGames')) for row in section))
            self.assertTrue(all(row.get('UnlockCriteriaInitialState') == '2' for row in moments))
            for row in moments:
                for goal in json.loads(row.get('WinningCriteriaDetail'))['stat_conditions']:
                    if goal['mode'] == 'batting':
                        self.assertNotEqual(goal['field'], 'RUNS')
                        batting_run_goal |= goal['field'] == 'R'
                options = json.loads(row.get('PerGameOptions'))['OptionsList'][0]
                all_ids.extend((int(row.get('Id')), options['UsersTeamData']['TeamId'],
                                options['StartingSituationData']['situationId']))
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertTrue(batting_run_goal)
        self.assertTrue(all(36000 <= identifier < 40000 for identifier in all_ids))
        self.assertFalse(seen.intersection(all_ids))
        self.assertFalse(self.path.exists())

    def test_native_start_and_score_pay_once_without_creating_dd_team(self):
        themed = self.sets(self.menu()[0])
        moment = self.missions(themed[-1])[0]
        options = json.loads(moment.get('PerGameOptions'))['OptionsList'][0]
        situation_id = options['StartingSituationData']['situationId']
        situations = self.call('singles_mission.view_situations').findall('Situation')
        situation = next(json.loads(row.get('data')) for row in situations if row.get('id') == str(situation_id))
        self.assertEqual((situation['balls'], situation['strikes']), (2, 1))
        self.assertEqual(options['DurationData'], {'Type': 'plate_appearances', 'Value': 1})
        criterion = json.loads(moment.get('WinningCriteriaDetail'))['stat_conditions'][0]
        losing = json.loads(moment.get('LosingCriteriaDetail'))['stat_conditions']
        params = dict(mission_id=moment.get('Id'), game_id=-1, game_state='FINISHED',
                      game_uuid=str(uuid.uuid4()), winning_criteria_achieved=str(criterion['id']),
                      losing_criteria_achieved='', bonus_criteria_achieved='',
                      data={'winning_totals': [{'id': criterion['id'], 'value': criterion['value'], 'success': True}],
                            'losing_totals': [{'id': row['id'], 'value': 0, 'success': False} for row in losing]})
        with self.assertRaises(ValueError):
            self.call('singles_mission.score_post', **params)
        team_id = options['UsersTeamData']['TeamId']
        loan = self.call('singles_mission.view_teams', team_ids=str(team_id))
        self.assertEqual(loan.find('arena_team').get('id'), str(team_id))
        roster = loan.findall('arena_players/arena_player')
        self.assertEqual(len({row.get('roster_player_id') for row in roster}), 26)
        featured = next(row for row in roster if row.get('item_id') == str(criterion['id']))
        self.assertEqual(featured.get('rwdh_ord'), '0')
        self.assertEqual(options['GameplaySetupData']['HittingDifficulty'], '4')
        opponent_id = options['OpponentTeamData']['TeamId']
        self.assertEqual(len(self.call('arena_team.view_by_team', team_id=opponent_id).findall('.//arena_player')), 26)
        self.assertEqual(self.call('raids.start_node').find('raid').get('started'), '1')
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)
        result = self.call('singles_mission.score_post', **params).find('SinglesMissionProgress')
        self.assertEqual(result.get('state'), '4')
        self.assertEqual(self.dd.state['solo_stubs'], int(moment.get('RewardsStubs')))
        self.assertGreater(self.dd.state['solo_stubs'], 0)
        self.assertFalse(self.dd.has_team)
        self.assertNotIn('dd_programs', self.dd.state)
        self.assertNotIn('dd_program_moments', self.dd.state)
        saved = self.path.read_bytes()
        self.assertEqual(self.call('singles_mission.score_post', **params).find('SinglesMissionProgress').get('state'), '4')
        self.assertEqual(self.path.read_bytes(), saved)
        with self.assertRaises(ValueError):
            self.call('singles_mission.score_post', **dict(params, game_state='QUIT'))
        self.call('singles_mission.view_teams', team_ids=team_id)
        self.call('singles_mission.score_post', **dict(params, game_uuid=str(uuid.uuid4())))
        self.assertEqual(self.dd.state['solo_stubs'], int(moment.get('RewardsStubs')))
        self.call('arena_team.create', name='Local')
        self.assertEqual(self.dd.state['solo_stubs'], int(moment.get('RewardsStubs')))
        progress = self.call('singles_mission.view_progress', mission_ids=[moment.get('Id')])
        self.assertEqual(progress.find('SinglesMissionProgress/Mission').get('state'), '4')

    def test_mixed_lookup_preserves_the_starter_and_dd_mission(self):
        self.call('arena_team.create', name='Local')
        group = next(row for row in self.menu() if row.get('name') == 'Themed Programs')
        local_set = self.sets(group)[-1]
        local_mission = self.missions(local_set)[0]
        dd_mission = dd_affinity.MOMENTS[0]
        found = self.call('singles_mission.view_missions_by_ids',
                          moment_ids=[local_mission.get('Id'), str(dd_moments.MISSION_ID), str(dd_mission.id)])
        self.assertEqual({int(row.get('Id')) for row in found.findall('.//SinglesMission')},
                         {int(local_mission.get('Id')), dd_moments.MISSION_ID, dd_mission.id})
        found = self.call('singles_mission.view_missions', set_ids=f'{local_set.get("Id")},{dd_moments.SET_ID}')
        self.assertEqual(len(found.findall('.//SinglesMission')), 6)

    def wins(self, moment):
        wins = json.loads(moment.get('WinningCriteriaDetail'))['stat_conditions']
        losses = json.loads(moment.get('LosingCriteriaDetail'))['stat_conditions']
        return dict(mission_id=moment.get('Id'), game_id=-1, game_uuid=str(uuid.uuid4()), game_state='FINISHED',
                    data=dict(winning_totals=[dict(id=rule['id'], value=rule['value'], success=True) for rule in wins],
                              losing_totals=[dict(id=rule['id'], value=0, success=False) for rule in losses]))

    def launch(self, moment):
        options = json.loads(moment.get('PerGameOptions'))['OptionsList'][0]
        return self.call('singles_mission.view_teams', team_ids=options['UsersTeamData']['TeamId'])

    def test_first_clear_rewards_and_egg_hunt_bonus_across_reloads(self):
        themed, spotlight, *_ = self.menu()
        themed_sets = {row.get('Name'): row for row in self.sets(themed)}
        starter = self.missions(themed_sets['Starter'])[0]
        veteran = self.missions(next(row for row in self.sets(spotlight) if row.get('Name') ==
                                     'September Spotlight Drop 4'))[0]
        extreme = self.missions(themed_sets['All-Time Teams Extreme'])[0]
        egg_set = themed_sets['Egg Hunt']
        eggs = self.missions(egg_set)
        self.assertEqual(len(eggs), 4)
        balance = 0
        for moment, stubs, bonus in ((starter, 25, 0), (veteran, 40, 0), (extreme, 65, 0),
                                     *((entry, 40, 150 if i == 3 else 0) for i, entry in enumerate(eggs))):
            with self.subTest(moment=moment.get('Name')):
                self.assertEqual(int(moment.get('RewardsStubs')), stubs)
                self.launch(moment)
                posted = self.wins(moment)
                finished = self.call('singles_mission.score_post', **posted)
                self.assertEqual(finished.find('SinglesMissionProgress').get('state'), '4')
                balance += stubs + bonus
                self.assertEqual(self.dd.state['solo_stubs'], balance)
                self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)
                before = self.path.read_bytes()
                self.call('singles_mission.score_post', **posted)
                self.assertEqual(self.path.read_bytes(), before)
                self.launch(moment)
                self.call('singles_mission.score_post', **self.wins(moment))
                self.assertEqual(self.dd.state['solo_stubs'], balance)
        progress = self.call('singles_mission.view_set_progress', set_ids=[egg_set.get('Id')])
        self.assertEqual(progress.find('SinglesSetProgress/Set').get('state'), '4')

    def test_each_listed_entry_loads_a_unique_26_player_club_loan(self):
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs, read_only=True)
        categories = self.menu()
        loaded = 0
        for group in categories:
            for moment in self.missions(*self.sets(group)):
                with self.subTest(moment=moment.get('Id'), name=moment.get('Name')):
                    loan = self.launch(moment)
                    players = loan.findall('arena_players/arena_player')
                    self.assertEqual(len(players), 26)
                    self.assertEqual(len({row.get('roster_player_id') for row in players}), 26)
                    self.assertEqual(loan.find('arena_team').get('jersey_team_id'), moment.get('UserJerseyTeamId'))
                    self.assertTrue(all(row.get('display_position') in ('RP', 'CP')
                                        for row in players if int(row.get('pitching_role')) > 1))
                    conditions = json.loads(moment.get('WinningCriteriaDetail'))['stat_conditions']
                    for condition in conditions:
                        if condition['id'] < 0:
                            continue
                        card = next(row for row in players if row.get('item_id') == str(condition['id']))
                        if condition['mode'] == 'pitching':
                            self.assertEqual((card.get('pitching_role'), card.get('pitching_position')), ('1', '0'))
                        else:
                            self.assertEqual(card.get('rwdh_ord'), '0')
                    loaded += 1
        self.assertEqual(loaded, 502)
        self.assertFalse(self.path.exists())
