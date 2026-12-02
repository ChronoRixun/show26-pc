import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dd import DiamondDynasty, TEAM_ID, load_clubs, load_players, starter_catalogue
from olserver import ACCOUNT_ID, ROSTER_SOURCE, USER_NAME


class LocalMiniSeasonTest(unittest.TestCase):
    def test_start_and_first_standings_result(self):
        players = load_players(ROSTER_SOURCE)
        args = starter_catalogue(players.values()), load_clubs(ROSTER_SOURCE, players)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.json'
            dd = DiamondDynasty(path, *args)

            def call(route, **params):
                return ET.fromstring(dd.reply(route, params))

            call('arena_team.create', name='Bearcats', location='Arizona', abbreviation='ARI')
            challenge = call('arena_mini_season.view_challenges').find('challenge')
            first = call('arena_mini_season.enter', start_new=1, goal_id=challenge.get('mission_id')).find('mini_season')
            self.assertEqual(len(first.findall('schedule/day')), 28)
            self.assertEqual(first.get('is_new'), '1')
            self.assertEqual(call('arena_mini_season.enter', start_new=1, run_id=1)
                             .find('mini_season').get('is_new'), '0')
            call('arena_mini_season.start_game', run_id=1)
            report = dict(game_uuid='91a12cae-e178-429c-9865-6e1e9c9feaa2', game_type='ARENA', sub_mode=7,
                          outcome='FINISHED', scheduled=1, teams={'home': TEAM_ID, 'away': 0},
                          players={'home': ACCOUNT_ID, 'away': 21007},
                          line_score={'home': {'1': 0}, 'away': {'1': 1}},
                          totals={'home': dict(runs=0, hits=0, errors=0), 'away': dict(runs=1, hits=1, errors=0)})
            self.assertEqual(dd.record_cpu_report(report, 'first-game', ACCOUNT_ID, USER_NAME, 1), 'accepted')
            saved = path.read_bytes()
            dd = DiamondDynasty(path, *args)
            after = call('arena_mini_season.enter', run_id=1).find('mini_season')
            self.assertEqual(after.get('cur_game'), '1')
            self.assertEqual(after.find("team[@index='0']").get('losses'), '1')
            game = call('arena_game.summary', uuid=report['game_uuid']).find('arena_game_summary')
            self.assertEqual(game.find('game').get('home_name'), 'Bearcats')
            self.assertEqual(game.find('game').get('away_name'), 'Orioles')
            self.assertEqual(game.find('home_team').get('location'), 'Arizona')
            self.assertEqual(game.find('away_team').get('location'), 'Baltimore')
            self.assertEqual(dd.state['solo_stubs'], 100)
            self.assertEqual(dd.record_cpu_report(report, 'first-game', ACCOUNT_ID, USER_NAME, 2), 'duplicate')
            self.assertEqual(path.read_bytes(), saved)
