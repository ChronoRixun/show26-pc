import hashlib
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_economy as economy
import dd_progression as progression
import olserver as ol
from dd import DiamondDynasty, load_catalogue, load_clubs, load_players
from test_game_report import GAME_UUID, fixture


class XPPathTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ol.ROSTER_SOURCE)
        cls.catalogue = load_catalogue(ol.ROSTER_SOURCE, players=players)
        cls.clubs = load_clubs(ol.ROSTER_SOURCE, players)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'profile.json'
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)
        self.call('arena_team.create', name='Local')

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def path_view(self, route='program.view'):
        return self.call(route, program_id=progression.XP_PATH).find('program[@id="26026"]')

    def test_track_has_native_faces_at_all_45_stops(self):
        header = self.path_view()
        rewards = header.findall('rewards/reward')
        self.assertEqual(len(rewards), 45)
        self.assertEqual([int(row.get('tickets_required')) for row in rewards[:7]],
                         [3000, 7500, 12500, 17500, 22500, 27500, 32500])
        self.assertEqual(rewards[-1].get('tickets_required'), '400000')
        self.assertEqual(len(header.findall('rewards/reward/item')), 45)
        for level, row in enumerate(rewards, 1):
            with self.subTest(level=level):
                self.assertEqual(row.get('stage_level_9irt____'), str(level))
                self.assertEqual(row.get('status_index'), '0')
                item = row.find('item')
                if row.get('display_index') == '2':
                    extra = row.find('extras/extra')
                    self.assertGreater(int(extra.get('amount')), 0)
                    self.assertEqual((extra.get('type_index'), extra.get('label')), ('1', 'Stubs'))
                else:
                    self.assertIn(item.get('type_id'), ('0', '4', '6'))
                    self.assertTrue(item.get('texture_name'))
        for index, texture in ((0, 'PACK_THESHOW_25_LATER'), (1, 'PACK_BALLINHABIT'),
                               (2, 'PACK_THESHOW'), (4, 'PACK_THESHOW_25_LATER')):
            self.assertEqual(rewards[index].find('item').get('texture_name'), texture)
        self.assertEqual(rewards[3].find('extras/extra').get('amount'), '500')
        ryu = rewards[5].find('item')
        self.assertEqual((ryu.get('id'), ryu.get('name'), ryu.get('rank'), ryu.get('actionshot_handle')),
                         ('68869', 'Hyun-Jin Ryu', '99', 'WBC_FA_RYU_HYUNJIN'))
        rewind = rewards[9].find('item')
        self.assertEqual((rewind.get('name'), rewind.get('type_id')), ('XP Reward Path Rewind Choice Pack', '6'))
        chase = rewards[43].find('item')
        self.assertEqual((chase.get('texture_name'), chase.get('type_id')), ('PACK_CHASE_ANY_125', '4'))

    def test_bonus_preview_shows_the_pack_awarded_at_430000(self):
        header = self.path_view()
        bonus = header.find('unlimited_rewards/unlimited_reward')
        self.assertIsNotNone(bonus)
        self.assertEqual((bonus.get('name'), bonus.get('texture_name')), ('The Show Pack', 'PACK_THESHOW'))
        self.assertEqual(header.find('bonus_loop').get('next_xp'), '430000')

    def test_task_groups_expose_missions_and_xp(self):
        groups = self.path_view().findall('stages/stage/goals')
        self.assertEqual([(row.get('name'), row.get('is_group')) for row in groups],
                         [('Gameplay XP', '0'), ('Inning Boss Collection', '1'), ('1st Drop Missions', '1')])
        self.assertTrue(groups[0].get('description'))
        for group, expected in zip(groups[1:], (
                [('9th Inning Boss Collection', '2', '1000'), ('10th Inning XP Path Voucher', '1', '30000')],
                [('10 Runs', '10', '4000'), ('20 Strikeouts in Conquest', '20', '5500'),
                 ('15 XBH in Ranked', '15', '7500'), ('25 Home Runs', '25', '7500'),
                 ('150 Total Bases', '150', '7500')])):
            self.assertEqual([(row.get('name'), row.get('progress_max'), row.get('tickets'))
                              for row in group.findall('goal')], expected)
        self.assertEqual({row.get('type') for row in groups[1].findall('goal')}, {'4'})
        self.assertEqual({row.get('type') for row in groups[2].findall('goal')}, {'0'})
        voucher = groups[1].find("goal[@name='10th Inning XP Path Voucher']/items/item")
        self.assertIsNotNone(voucher)
        self.assertEqual(voucher.get('texture_name'), 'VOUCHER_COLLECT_INNING_10')
        missions = self.call('program.mission_details', program_id=progression.XP_PATH).findall('missions/mission')
        self.assertEqual({row.get('id') for row in missions},
                         {row.get('id') for group in groups[1:] for row in group.findall('goal')})

    def test_unavailable_inning_collections_cannot_change_progress_or_grants(self):
        saved = self.path.read_bytes()
        rows = self.path_view().findall("stages/stage/goals[@name='Inning Boss Collection']/goal")
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({row.get('id') for row in rows}), 2)
        for row in rows:
            for route in ('collection.view', 'collection.view_collect_all', 'collection.advance'):
                with self.subTest(task=row.get('name'), route=route):
                    with self.assertRaisesRegex(economy.DDRequestError, 'unavailable in local Diamond Dynasty'):
                        self.call(route, collection_id=row.get('id'), item_ids='68869')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_saved_xp_matches_settlement_after_duplicate_and_restart(self):
        self.assertEqual(self.path_view().get('xp_earned_apao34n_'), '0')
        self.dd.save(dict(self.dd.state, progression={'xp': 0, 'stats': {'runs': 9}}))
        self.call('arena_squad.get_loading_screen', home_team_id=10001, away_team_id=0)
        payload = fixture(score_rows=((2, 1, 0), (2, 2, 1)))
        report = ol.decode_cpu_report(payload)
        digest = hashlib.sha256(payload).hexdigest()
        self.assertEqual(self.dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)
        self.assertEqual(self.dd.record_cpu_report(report, digest, ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
        post = self.call('mlb_game.view_post_game', uuid=GAME_UUID).find('post_game')
        self.assertEqual(post.get('earned_tickets'), '4050')
        self.assertEqual(self.dd.state['progression']['xp'], 4050)
        run_mission = self.path_view().find('.//goal[@name="10 Runs"]')
        self.assertEqual((run_mission.get('progress_current'), run_mission.get('is_complete')), ('10', '1'))
        for route in ('program.view', 'program.overview', 'program.all_progress', 'program.find_active'):
            header = self.path_view(route)
            self.assertEqual(header.get('xp_earned'), '4050')
            self.assertEqual(header.get('xp_earned_apao34n_'), '4050')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_pre_progression_save_projects_existing_xp_without_crediting_again(self):
        self.dd.save(dict(self.dd.state, cpu_progress={'xp': 7500}))
        saved = self.path.read_bytes()
        header = self.path_view()
        self.assertEqual(header.get('xp_earned_apao34n_'), '7500')
        self.assertEqual([row.get('status_index') for row in header.findall('rewards/reward')[:3]],
                         ['1', '1', '0'])
        self.assertEqual(self.path.read_bytes(), saved)
