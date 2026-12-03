import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dd import DiamondDynasty, load_catalogue
from olserver import ROSTER_SOURCE


class LocalConquestCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE)

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'state.json'
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('arena_team.create', name='Local')

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def test_lists_and_opens_all_original_boards(self):
        rows = self.call('arena_quests.view_challenges').findall('challenges/challenge')
        self.assertEqual(len(rows), 39)
        self.assertEqual([row.get('name') for row in rows[:2]], ['Local Conquest', 'Field of Dreams'])
        self.assertEqual(len({row.get('name') for row in rows}), 39)
        seen = set()
        for row in rows[2:]:
            identifier = row.get('id')
            with self.subTest(map=identifier):
                self.assertIn('Local', row.get('name'))
                self.call('arena_quests.update_active', challenge_id=identifier)
                board = self.call('arena_quests.view').find('quests/quest')
                self.assertEqual(board.get('chal_id'), identifier)
                bits = tuple(map(int, board.get('bits').split(',')))
                self.assertEqual(len(bits), 387)
                occupied = tuple(index for index, word in enumerate(bits) if word >> 21 & 1)
                self.assertGreater(len(occupied), 20)
                self.assertNotIn(occupied, seen)
                seen.add(occupied)

    def test_registered_ids_do_not_overlap_other_catalogs(self):
        import dd_affinity
        import dd_conquest as conquest
        import dd_conquest_field as field
        import dd_exchanges
        import dd_mini
        import dd_moments
        import dd_programs
        import dd_progression
        import dd_quest
        import dd_showdown
        from dd_conquest_local import BOARDS

        others = {conquest.MAP_ID, conquest.GOAL_ID, field.FIELD_MAP, *range(field.BASE, field.BASE + len(field.GOALS)),
                  dd_showdown.RAID_ID, dd_showdown.MOMENT_ID, dd_showdown.FINAL_PANEL_ID,
                  dd_showdown.DERBY_RAID, *dd_showdown.derby.MOMENTS, dd_mini.RUN_ID, dd_mini.GOAL_ID,
                  dd_moments.GROUP_ID, dd_moments.SET_ID, dd_moments.MISSION_ID, dd_moments.SITUATION_ID,
                  *dd_exchanges.COLLECTIONS, *dd_exchanges.EXCHANGES, *dd_programs.PROGRAMS,
                  *dd_progression.PROGRAMS}
        others.update(row[0] for row in dd_exchanges.COLLECTION_GROUPS)
        others.update(row.id for row in dd_affinity.PROGRAMS)
        others.update(value for name, value in vars(dd_quest).items()
                      if name.endswith('_ID') and isinstance(value, int))
        for moment in (*dd_programs.MOMENTS, *dd_affinity.MOMENTS):
            others.update((moment.id, moment.group_id, moment.set_id, moment.situation_id, moment.team_id))
        rows = self.call('arena_quests.view_challenges').findall('challenges/challenge')[2:]
        identifiers = [int(item.get('id')) for row in rows for item in (row, *row.findall('goals/goal'))]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertTrue(all(33000 <= identifier < 33370 for identifier in identifiers))
        self.assertEqual(set(identifiers) & others, set())
        self.assertEqual(set(map(int, BOARDS)), {int(row.get('id')) for row in rows})

    def test_every_board_goal_pays_once_and_only_repeatables_pay_after_restart(self):
        from collections import Counter

        from dd_conquest_local import BOARDS, connected, get_run, MINE
        from dd_progression import current

        def totals():
            return (self.dd.state.get('program_stubs', 0), current(self.dd.state).get('xp', 0),
                    Counter(row['product'] for row in self.dd.state.get('packs', {}).values()))

        def complete_fixture(board):
            run = get_run(self.dd.state, board.id)
            run['cells'] = {str(tile): [MINE, 1] for tile in board.coords}
            self.assertEqual(connected(board, run, board.start), set(board.coords))
            run['stolen'], run['early'] = 2, 1
            run['revision'] += 1
            # Reset the wallet between fixtures so XP-path packs do not change the goal deltas.
            self.dd.state['progression'] = {}
            self.dd.save(self.dd.state)
            before = totals()
            self.call('arena_quests.view')
            after = totals()
            return after[0] - before[0], after[1] - before[1], after[2] - before[2]

        def expected(goals):
            rewards = [reward for goal in goals for reward in goal.rewards]
            return (sum(r.value for r in rewards if r.kind == 'stubs'),
                    sum(r.value for r in rewards if r.kind == 'xp'),
                    Counter(r.value for r in rewards if r.kind == 'pack'))

        for board in BOARDS.values():
            with self.subTest(board=board.name):
                self.call('arena_quests.update_active', challenge_id=board.id)
                self.assertEqual(complete_fixture(board), expected(board.goals))
                run = get_run(self.dd.state, board.id)
                self.assertEqual(len(run['paid']) + run['repeat_paid'], len(board.goals))
                previous = self.path.read_bytes()
                self.dd = DiamondDynasty(self.path, self.catalogue)
                self.call('arena_quests.view')
                self.assertEqual(self.path.read_bytes(), previous)
                self.call('arena_quests.restart')
                restarted = self.path.read_bytes()
                self.call('arena_quests.restart')
                self.assertEqual(self.path.read_bytes(), restarted)
                self.assertEqual(complete_fixture(board), expected(goal for goal in board.goals if goal.repeatable))

    def test_board_exposes_goal_counts_used_by_completion_popup(self):
        from dd_conquest_local import BOARDS, get_run

        board = BOARDS[33000]
        self.call('arena_quests.update_active', challenge_id=board.id)
        initial = self.call('arena_quests.view').find('quests/quest')
        self.assertEqual((initial.get('goals_complete'), initial.get('num_goals')), ('0', str(len(board.goals))))
        run = get_run(self.dd.state, board.id)
        run['paid'] = [0]
        run['notices'] = [0]
        self.dd.save(self.dd.state)
        result = self.call('arena_quests.view')
        self.assertEqual(result.find('quests/quest').get('goals_complete'), '1')
        self.assertEqual(result.find('quests/completed_goals/goal').get('stubs_amount'), '75')

    def test_steal_phases_difficulty_locks_and_result_replay(self):
        from dd import TEAM_ID, load_clubs, load_players
        from dd_conquest_local import BOARDS, get_run, neighbors
        from olserver import ACCOUNT_ID, USER_NAME

        clubs = load_clubs(ROSTER_SOURCE, load_players(ROSTER_SOURCE))
        self.dd = DiamondDynasty(self.path, self.catalogue, clubs)
        board = BOARDS[33010]

        def open_board():
            return self.call('arena_quests.view').find('quests/quest')

        def report(target, game_uuid):
            return dict(game_uuid=game_uuid, game_type='ARENA', outcome='FINISHED', scheduled=3, sub_mode=9,
                        teams={'home': board.strongholds[target], 'away': TEAM_ID},
                        players={'home': 0, 'away': ACCOUNT_ID}, line_score={'home': {'1': 0}, 'away': {'1': 1}},
                        totals={'home': dict(hits=0, runs=0, errors=0), 'away': dict(hits=1, runs=1, errors=0)})

        def record(result):
            return self.dd.record_cpu_report(result, 'fixture', ACCOUNT_ID, USER_NAME, 1)

        self.call('arena_quests.update_active', challenge_id=board.id)
        self.assertEqual(open_board().get('phase'), '0')
        adjacent = next(tile for tile in neighbors(board, board.start) if tile not in board.strongholds)
        self.call('arena_quests.attack_empty', hex_id_from=board.start, hex_id_to=adjacent)
        self.assertEqual(open_board().get('cap_tally'), '2')
        self.call('arena_quests.skip_phase')
        self.assertEqual(open_board().get('phase'), '3')
        teams = self.call('arena_quests.steal_fans_view').findall('steal_fans/teams/team')
        eligible = next(row for row in teams if int(row.get('fans')) >= 3)
        target = int(eligible.get('terr_id'))
        self.call('arena_quests.challenge_team_view', terr_id_from=board.start, terr_id_to=target)
        option = self.call('game_option.view', game_type='ARENACONQ', skill_level=5).find('game_options')
        self.assertEqual(option.get('hitting_difficulty'), 'Veteran')
        with self.assertRaises(ValueError):
            self.call('arena_quests.update_active', challenge_id=33020)
        result = report(target, '41e40f8d-b784-4c34-b09e-b9376661b41e')
        self.assertEqual(record(result), 'awaiting fight')
        self.call('arena_quests.fight', terr_from=board.start, terr_id=target, action=2, skill_level=5,
                  uuid=result['game_uuid'])
        run = get_run(self.dd.state, board.id)
        self.assertEqual(run['stolen'], 2)
        self.assertEqual(run['cells'][str(target)][0], board.strongholds[target])
        self.assertEqual(self.call('arena_quests.steal_fans_view').findall('steal_fans/teams/team'), [])
        self.assertEqual(self.call('arena_game.summary', uuid=result['game_uuid'])
                         .find('arena_game_summary').get('skill_level_name'), 'Veteran')
        for phase in ('4', '5', '0'):
            open_board()
            self.call('arena_quests.skip_phase')
            view = open_board()
            self.assertEqual(view.get('phase'), phase)
            if phase == '4':
                self.call('arena_quests.reinforce', terr_id=board.start, amount=3)
            if phase == '5':
                self.call('arena_quests.move', terr_from_id=board.start, terr_to_id=adjacent, amount=3)
        self.assertEqual(view.get('turn'), '2')
        self.call('arena_quests.update_active', challenge_id=33020)
        before = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue, clubs)
        self.assertEqual(record(result), 'duplicate')
        self.assertEqual(self.path.read_bytes(), before)

        self.call('arena_quests.update_active', challenge_id=board.id)
        run = get_run(self.dd.state, board.id)
        defender = next(tile for tile in board.strongholds if tile != board.start)
        source = next(tile for tile in neighbors(board, defender) if tile not in board.strongholds)
        run['cells'][str(source)] = [30, 2]
        self.dd.save(self.dd.state)
        levels = self.call('arena_quests.challenge_team_view', terr_id_from=source,
                           terr_id_to=defender).findall('challenge/skill_level')
        self.assertEqual([row.get('locked') for row in levels], ['1', '1', '1', '1', '0'])
        with self.assertRaises(ValueError):
            self.call('game_option.view', game_type='ARENACONQ', skill_level=4)
        self.call('game_option.view', game_type='ARENACONQ', skill_level=8)
        result = report(defender, '41e40f8d-b784-4c34-b09e-b9376661b41f')
        self.call('arena_quests.fight', terr_from=source, terr_id=defender, action=1, skill_level=8,
                  uuid=result['game_uuid'])
        self.assertEqual(record(result), 'accepted')
        self.assertEqual(get_run(self.dd.state, board.id)['cells'][str(defender)], [30, 1])
