"""Local Showdown catalogue, draft and settlement through the DD routes."""

import json
import unittest
from io import BytesIO
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse
from zipfile import ZipFile

import dd_affinity
import dd_conquest
import dd_conquest_catalog
import dd_conquest_field
import dd_economy as economy
import dd_exchanges
import dd_programs
import dd_progression
import dd_showdown
from card_art_runtime import ArtBundle, texture_hash
from dd import DiamondDynasty, LOCAL_ACCOUNT_ID, load_clubs, load_players, starter_catalogue
from olserver import ROSTER_SOURCE


NAMES = ('Harbor Lights', 'Warning Track Relay', 'Switchyard Series', 'High Desert Circuit',
         'Crosswind Classic', 'Night Shift', 'County Line Marathon', 'Rally Workshop',
         'Late Ferry', 'Sunday Split')
MINI_COUNTS = (1, 2, 3, 4, 5, 6, 7, 3, 4, 2)
IDS = tuple(range(29500, 29700, 20))


class ExpandedShowdownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ROSTER_SOURCE)
        cls.args = starter_catalogue(players.values()), load_clubs(ROSTER_SOURCE, players)

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'state.json'
        self.reload()
        self.call('arena_team.create', name='Local')

    def reload(self):
        self.dd = DiamondDynasty(self.path, *self.args)

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def choose(self, raid):
        team = self.call('raids.create_team', raid_id=raid).findtext('TeamId')
        self.call('raids.pay_entry_fees', team_id=team, raid_id=raid)
        offers = self.call('raids.get_picks', raid_team_id=team).findall('arena_cards/arena_card')
        self.assertEqual(len(offers), 4)
        pick = offers[0].get('item_id')
        response = self.call('raids.pick_card', raid_team_id=team, item_mlb_player_id=pick)
        self.assertEqual(response.find('raid').get('pick_accepted'), '1')
        roster = self.call('raids.view_team', raid_team_id=team).findall('arena_players/arena_player')
        self.assertEqual(len({row.get('roster_player_id') for row in roster}), 26)
        self.assertIn(pick, [row.get('item_id') for row in roster])
        return team

    def result(self, raid, team, index, won=True):
        return self.call('raids.update_progress', raid_id=raid, team_id=team, node_index=index,
                         player_id=LOCAL_ACCOUNT_ID, raid_success=won)

    def test_harbor_lights_draft_lineup_has_all_six_native_ratings(self):
        raid = IDS[0]
        team = self.call('raids.create_team', raid_id=raid).findtext('TeamId')
        self.call('raids.pay_entry_fees', team_id=team, raid_id=raid)
        offers = self.call('raids.get_picks', raid_team_id=team).findall('arena_cards/arena_card')
        self.assertEqual(len(offers), 4)
        pick = max(offers, key=lambda row: int(row.get('rank')))

        before = self.call('raids.view_lineup', raid_team_id=team).find('arena_lineups/stats')
        for field in ('ovr', 'con', 'pwr', 'spd', 'pit', 'def'):
            self.assertIn(field, before.attrib)
            self.assertIn(int(before.get(field)), range(1, 126))

        self.call('raids.pick_card', raid_team_id=team, item_mlb_player_id=pick.get('item_id'))
        self.reload()
        lineup = self.call('raids.view_lineup', raid_team_id=team).find('arena_lineups')
        pitching = lineup.findall('starters/position') + lineup.findall('relief/position')
        self.assertEqual(lineup.find('stats').get('pit'),
                         str(sum(int(row.get('rank')) for row in pitching) // len(pitching)))
        self.assertGreater(int(lineup.find('stats').get('pit')), int(before.get('pit')))

    def test_catalogue_lists_ten_original_runs_with_unique_reserved_ids(self):
        covers = self.call('raids.enter').findall('AvailableRaids/Raid')
        self.assertEqual(len(covers), 12)
        expanded = [cover for cover in covers if int(cover.get('Id')) in range(29500, 29700)]
        self.assertEqual([cover.get('Name') for cover in expanded], [f'Local: {name}' for name in NAMES])
        self.assertEqual([int(cover.get('EntryPrice')) for cover in expanded], [0, *([100] * 9)])
        actual = [int(cover.get('Id')) for cover in covers]
        missions = []
        for cover, count in zip(expanded, MINI_COUNTS):
            with self.subTest(cover=cover.get('Name')):
                rows = cover.findall('Node')
                self.assertEqual([row.get('type') for row in rows], [*(['3'] * count), '4'])
                missions.extend(row.get('MomentId') for row in rows)
        actual.extend(map(int, missions))
        self.assertEqual(len(actual), len(set(actual)))
        self.assertEqual(len(missions), 47)
        self.assertTrue(all(29500 <= int(item) < 29700 for item in missions))
        unrelated = (set(dd_programs.PROGRAMS) | set(dd_affinity.INDEX) | set(dd_progression.PROGRAMS)
                     | set(dd_exchanges.COLLECTIONS) | set(dd_exchanges.EXCHANGES)
                     | {entry[0] for entry in dd_exchanges.COLLECTION_GROUPS}
                     | set(dd_conquest_catalog.BOARDS)
                     | {dd_conquest.MAP_ID, dd_conquest.GOAL_ID, dd_conquest_field.BASE, dd_conquest_field.FIELD_MAP}
                     | {value for entry in (*dd_programs.MOMENTS, *dd_affinity.MOMENTS)
                        for value in (entry.id, entry.group_id, entry.set_id, entry.team_id, entry.situation_id)})
        self.assertFalse(set(range(29500, 29700)) & unrelated)
        definitions = self.call('singles_mission.view_missions_by_ids', moment_ids=missions)
        missions_found = definitions.findall('SinglesMissionSet/SinglesMission')
        self.assertEqual([row.get('Id') for row in missions_found], missions)
        goals = set()
        for mission in missions_found:
            goal = json.loads(mission.get('WinningCriteriaDetail'))['stat_conditions'][0]
            goals.add((goal['mode'], goal['field'], goal['value']))
            game = json.loads(mission.get('PerGameOptions'))['OptionsList'][0]
            self.assertEqual(str(game['StartingSituationData']['situationId']), mission.get('Id'))
        self.assertGreaterEqual(len(goals), 8)
        self.assertIn(('batting', 'R', 2), goals)
        self.assertFalse(any(mode == 'batting' and field == 'RUNS' for mode, field, _ in goals))
        self.assertEqual(len({row.get('Name') for row in missions_found}), len(missions))
        requested = (dd_showdown.MOMENT_ID, *dd_showdown.derby.MOMENTS, int(missions[0]))
        mixed = self.call('singles_mission.view_missions_by_ids', moment_ids=','.join(map(str, requested)))
        self.assertEqual([int(row.get('Id')) for row in mixed.findall('SinglesMissionSet/SinglesMission')],
                         list(requested))

    def test_local_cover_names_link_to_distinct_downloadable_webps(self):
        from PIL import Image

        bundle = ArtBundle.load(self.path.parent, extra_textures=dd_showdown.local.cover_textures())
        self.dd.showdown_cover_names = bundle.extra_names
        published = {tile.get('name'): tile for tile in ET.fromstring(bundle.textures)}
        covers = self.call('raids.enter').findall('AvailableRaids/Raid')[2:]
        self.assertEqual(len({texture_hash(row.get('CoverTexture')) for row in covers}), 10)
        self.assertEqual({row.get('CoverTexture') for row in covers}, set(published))
        for name, tile in published.items():
            path = urlparse(tile.get('content_url')).path
            with ZipFile(BytesIO(bundle.downloads[path])) as archive:
                self.assertEqual(archive.namelist(), [name + '.webp'])
                with Image.open(BytesIO(archive.read(name + '.webp'))) as image:
                    self.assertEqual((image.format, image.size), ('WEBP', (512, 512)))

    def test_switchyard_mini_bosses_preview_run_hitter_upgrades(self):
        board = self.call('raids.enter').find('AvailableRaids/Raid[@Id="29540"]')
        self.assertEqual(
            [[(row.get('type_id'), row.get('short_description'))
              for row in battle.findall('Rewards/RaidItems/item')]
             for battle in board.findall('Node')],
            [[('4', 'Diamond Live Series Hitter Loan')]] * 3 + [[]],
        )

    def test_mini_boss_win_awards_a_persisted_run_only_hitter_loan(self):
        raid = 29540
        team = self.choose(raid)
        original_squad = self.dd.state['squad']
        original_owned = self.dd.owned(self.dd.state)
        before = self.call('raids.view_lineup', raid_team_id=team).findall('arena_lineups/lineup/position')
        original_hitter_ids = {row.get('item_id') for row in before}
        self.call('raids.start_node', raid_id=raid, team_id=team, node_index=0)
        result = self.result(raid, team, 0)
        self.assertEqual(
            [row.get('short_description') for row in result.findall('NodeRewards/RaidItems/item')],
            ['Diamond Live Series Hitter Loan'],
        )
        self.reload()

        saved = self.path.read_bytes()
        duplicate = self.result(raid, team, 0)
        self.assertIsNone(duplicate.find('NodeRewards/RaidItems/item'))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(self.call('raids.check_for_draft', raid_team_id=team).find('raid').get('needs_draft'), '0')
        hitters = self.call('raids.view_lineup', raid_team_id=team).findall('arena_lineups/lineup/position')
        self.assertEqual(len(hitters), 9)
        added = [row for row in hitters if row.get('item_id') not in original_hitter_ids]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].get('rarity_id'), '4')
        self.assertEqual(added[0].get('series_name'), 'Live Series')
        self.assertIn(added[0].get('new_position'), (added[0].get('position'), '9'))
        roster = self.call('raids.view_team', raid_team_id=team).findall('arena_players/arena_player')
        self.assertEqual(len({row.get('roster_player_id') for row in roster}), 26)
        self.assertEqual(self.dd.state['squad'], original_squad)
        self.assertEqual(self.dd.owned(self.dd.state), original_owned)
        self.assertEqual(self.call('raids.start_node', raid_id=raid, team_id=team, node_index=1)
                         .find('raid').get('started'), '1')
        next_roster = self.call('singles_mission.view_teams').findall('arena_players/arena_player')
        self.assertIn(added[0].get('item_id'), {row.get('item_id') for row in next_roster})

    def test_every_node_awards_once_across_repeated_runs_and_restarts(self):
        original_squad = self.dd.state['squad']
        original_owned = self.dd.base_owned(self.dd.state)
        for raid, mini_count in zip(IDS, MINI_COUNTS):
            with self.subTest(raid=raid):
                for replay in (False, True):
                    before = economy.wallet(self.dd.state)
                    team = self.choose(raid)
                    fee = 0 if raid == 29500 else 100
                    self.assertEqual(economy.wallet(self.dd.state), before - fee)
                    self.call('raids.pay_entry_fees', team_id=team, raid_id=raid)
                    self.assertEqual(economy.wallet(self.dd.state), before - fee)
                    self.assertEqual(self.dd.state['squad'], original_squad)
                    self.assertEqual(self.dd.base_owned(self.dd.state), original_owned)
                    prior_lineup = {
                        row.get('item_id') for row in self.call('raids.view_lineup', raid_team_id=team)
                        .findall('arena_lineups/lineup/position')
                    }
                    loaned = set()
                    for index in range(mini_count + 1):
                        stubs = self.dd.state.get('solo_stubs', 0)
                        xp = dd_progression.current(self.dd.state)['xp']
                        packs = set(self.dd.state['packs'])
                        if index == 0:
                            with self.assertRaises(ValueError):
                                self.result(raid, team, index)
                        self.call('raids.start_node', team_id=team, raid_id=raid, node_index=index)
                        self.reload()
                        progress = self.result(raid, team, index)
                        self.assertEqual(progress.find('RaidProgress').get('State'),
                                         '3' if index == mini_count else '2')
                        self.assertEqual(progress.findall('RaidProgress/Data/Node')[index].get('State'), '1')
                        current_lineup = {
                            row.get('item_id') for row in self.call('raids.view_lineup', raid_team_id=team)
                            .findall('arena_lineups/lineup/position')
                        }
                        if index < mini_count:
                            self.assertIsNotNone(progress.find('NodeRewards/RaidItems/item'))
                            added = current_lineup - prior_lineup
                            self.assertEqual(len(added), 1)
                            self.assertTrue(loaned.isdisjoint(added))
                            loaned.update(added)
                        else:
                            self.assertIsNone(progress.find('NodeRewards/RaidItems/item'))
                            self.assertEqual(current_lineup, prior_lineup)
                        prior_lineup = current_lineup
                        stub_reward = 200 if index == mini_count else 50 + 25 * min(index, 4)
                        xp_reward = 500 if index == mini_count else 100 + 50 * index
                        credit = 0 if replay else 1
                        self.assertEqual(self.dd.state.get('solo_stubs', 0) - stubs, credit * stub_reward)
                        self.assertEqual(dd_progression.current(self.dd.state)['xp'] - xp, credit * xp_reward)
                        granted = [item['product'] for key, item in self.dd.state['packs'].items() if key not in packs]
                        reward_pack = progress.find('NodeRewards/PlayerItems/item')
                        if replay:
                            self.assertEqual(granted, [])
                            self.assertIsNone(reward_pack)
                        else:
                            self.assertIn(int(reward_pack.get('id')), granted)
                            if index < mini_count:
                                self.assertEqual(int(reward_pack.get('id')), economy.SHOW_PACK)
                        saved = self.path.read_bytes()
                        self.reload()
                        duplicate = self.result(raid, team, index)
                        self.assertIsNone(duplicate.find('NodeRewards/PlayerItems/item'))
                        self.assertEqual(self.path.read_bytes(), saved)

    def test_optional_loss_advances_and_strict_loss_ends_only_its_run(self):
        optional, strict = 29640, 29500
        optional_team = self.choose(optional)
        strict_team = self.choose(strict)
        self.reload()
        active = self.call('raids.enter').findall('InProgressRaids/Raid')
        self.assertEqual({(int(row.get('Id')), row.find('RaidProgress').get('TeamId')) for row in active},
                         {(strict, strict_team), (optional, optional_team)})
        self.call('raids.start_node', team_id=optional_team, raid_id=optional, node_index=0)
        self.call('raids.start_node', team_id=strict_team, raid_id=strict, node_index=0)
        self.reload()
        self.assertEqual(self.call('singles_mission.view_situations').find('Situation').get('id'), '29501')
        self.assertEqual(self.call('arena_team.view', team_id=13).find('arena_team').get('id'), '13')
        with self.assertRaises(ValueError):
            self.result(optional, strict_team, 0)
        stubs = self.dd.state.get('solo_stubs', 0)
        optional_loss = self.result(optional, optional_team, 0, won=False)
        strict_loss = self.result(strict, strict_team, 0, won=False)
        self.assertEqual(optional_loss.find('RaidProgress').get('State'), '2')
        self.assertEqual([row.get('State') for row in optional_loss.findall('RaidProgress/Data/Node')],
                         ['0', '3', '4', '4'])
        self.assertEqual(strict_loss.find('RaidProgress').get('State'), '4')
        self.assertEqual(self.dd.state.get('solo_stubs', 0), stubs)
        self.reload()
        self.assertEqual(self.call('raids.get_progress', team_id=optional_team).find('RaidProgress').get('State'),
                         '2')
        with self.assertRaises(ValueError):
            self.call('raids.start_node', team_id=strict_team, raid_id=strict, node_index=1)
        with self.assertRaises(ValueError):
            self.result(optional, optional_team, 0)
        self.call('raids.start_node', team_id=optional_team, raid_id=optional, node_index=1)
        self.assertEqual(self.call('arena_tutorial.singles_mission.view_situations').find('Situation').get('id'),
                         '29642')
        self.assertEqual(self.result(optional, optional_team, 1).find('RaidProgress').get('State'), '2')

    def test_failed_payment_cannot_start_and_abandonment_keeps_awards(self):
        raid = 29520
        self.dd.save(dict(self.dd.state, starting_stubs=99))
        team = self.call('raids.create_team', raid_id=raid).findtext('TeamId')
        with self.assertRaises(ValueError):
            self.call('raids.pay_entry_fees', team_id=team, raid_id=raid)
        self.assertEqual(economy.wallet(self.dd.state), 99)
        with self.assertRaises(ValueError):
            self.call('raids.start_node', raid_id=raid, team_id=team, node_index=0)
        self.dd.save(dict(self.dd.state, starting_stubs=500))
        self.assertEqual(self.choose(raid), team)
        self.call('raids.start_node', raid_id=raid, team_id=team, node_index=0)
        self.result(raid, team, 0)
        self.call('raids.abandon', team_id=team)
        self.reload()
        self.assertIsNotNone(self.result(raid, team, 0).find('RaidProgress'))
        retry = self.choose(raid)
        self.assertNotEqual(retry, team)
        self.call('raids.start_node', raid_id=raid, team_id=retry, node_index=0)
        self.assertIsNone(self.result(raid, retry, 0).find('NodeRewards/PlayerItems/item'))
