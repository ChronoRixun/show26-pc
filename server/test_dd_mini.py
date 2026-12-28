import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from copy import deepcopy
from pathlib import Path

from dd import DiamondDynasty, TEAM_ID, load_clubs, load_players, starter_catalogue
from olserver import ACCOUNT_ID, ROSTER_SOURCE, USER_NAME

# The card pictured on each season's cover (name, series, OVR), and the last season-specific goal that pays it.
COVER_PRIZES = {
    34450: (('Joe Mauer', 'Awards', 96), 34456),
    34500: (('Jeromy Burnitz', 'Summer', 95), 34505),
    34550: (('Mitch Garver', 'Vintage', 93), 34555),
    34600: (('George Springer', 'Mural', 92), 34605),
    34650: (('Edgar Martinez', 'Cityscapes', 91), 34655),
    34700: (('Brandon Nimmo', 'New Threads', 89), 34706),
}
# Player Cards in the picker's reward summary: stock beta.4, then with the cover card.
COVER_CARD_TOTALS = {34450: (1, 2), 34500: (0, 1), 34550: (2, 3), 34600: (1, 2), 34650: (2, 3), 34700: (3, 4)}
PRIOR_REWARDS = {
    34450: {
        ('item', 118526): 1,
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 2,
        ('pack', 510024): 1,
        ('pack', 510025): 1,
        ('pack', 510028): 1,
        ('stubs', 300): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 5000): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
    34500: {
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 2,
        ('pack', 510022): 1,
        ('pack', 510024): 1,
        ('stubs', 300): 1,
        ('stubs', 600): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
    34550: {
        ('item', 114259): 1,
        ('item', 114687): 1,
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 1,
        ('pack', 510023): 1,
        ('pack', 510024): 1,
        ('stubs', 300): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
    34600: {
        ('item', 121478): 1,
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 2,
        ('pack', 510024): 2,
        ('stubs', 300): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
    34650: {
        ('item', 115356): 1,
        ('item', 116577): 1,
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 2,
        ('pack', 510024): 1,
        ('stubs', 300): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
    34700: {
        ('item', 115532): 1,
        ('item', 116350): 1,
        ('item', 116488): 1,
        ('pack', 510010): 2,
        ('pack', 510016): 1,
        ('pack', 510017): 1,
        ('pack', 510021): 1,
        ('pack', 510024): 1,
        ('stubs', 300): 1,
        ('stubs', 750): 1,
        ('stubs', 1250): 1,
        ('xp', 5000): 1,
        ('xp', 6500): 1,
        ('xp', 12000): 1,
    },
}


class MiniSeasonCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ROSTER_SOURCE)
        cls.args = starter_catalogue(players.values()), load_clubs(ROSTER_SOURCE, players)

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'state.json'
        self.dd = DiamondDynasty(self.path, *self.args)
        self.call('arena_team.create', name='Bearcats', location='Arizona', abbreviation='ARI')

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def challenges(self):
        return self.call('arena_mini_season.view_challenges').findall('challenge')

    def enter(self, challenge=None, **params):
        if challenge is not None:
            params['goal_id'] = challenge.get('mission_id')
        return self.call('arena_mini_season.enter', **params)

    def play(self, run_id, *, win=True, skill='Rookie', number=0, outcome='FINISHED', card_stats=None):
        root = self.enter(run_id=run_id).find('mini_season')
        day = int(root.get('cur_game'))
        match = root.findall('schedule/day')[day].find('game')
        slots = {side: int(match.get(f'{side}_team')) for side in ('home', 'away')}
        clubs = {side: self.call('arena_team.view', mini_run_id=run_id, mini_cpu_idx=slot)
                 .find('arena_team') for side, slot in slots.items()}
        game_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'{run_id}/{day}/{number}'))
        self.call('arena_mini_season.start_game', run_id=run_id)
        report = dict(game_uuid=game_uuid, game_type='ARENA', sub_mode=6, outcome=outcome,
                      scheduled=int(root.get('game_length')),
                      teams={side: int(club.get('id')) for side, club in clubs.items()},
                      players={side: ACCOUNT_ID if slot == 0 else 0 for side, slot in slots.items()},
                      totals={side: dict(runs=int((slot == 0) == win), hits=1, errors=0)
                              for side, slot in slots.items()},
                      line_score={side: {'1': int((slot == 0) == win)} for side, slot in slots.items()},
                      log=f'^n^Hitting Difficulty is {skill}.^n^')
        if card_stats is not None:
            side = next(side for side, slot in slots.items() if slot == 0)
            report['card_stats'] = {side: card_stats}
        self.assertEqual(self.dd.record_cpu_report(report, game_uuid, ACCOUNT_ID, USER_NAME, day), 'accepted')
        return report

    def test_picker_covers_by_theme(self):
        expected = {
            0: 'CLASSIC', 34050: 'CLASSIC', 34100: 'CLASSIC', 34150: 'CLASSIC',
            34200: 'MOONSHOT', 34250: 'PIPELINE', 34300: 'TRADEDEADLINE', 34350: 'HOF',
            34400: 'ASG', 34450: 'GAUNTLET', 34500: 'SUMMER', 34550: 'VINTAGE',
            34600: 'MURAL', 34650: 'CITYSCAPES', 34700: 'NEWTHREADS', 34750: 'CLASSIC',
        }
        covers = {int(row.get('theme_id')): row.get('texture') for row in self.challenges()}
        self.assertEqual(covers.pop(34800), 'ICON_WBC26_LG')
        self.assertEqual(covers, {theme: 'MINISEASONS_' + cover for theme, cover in expected.items()})

    def test_picker_has_distinct_local_seasons_and_reward_goals(self):
        challenges = self.challenges()
        self.assertEqual(len(challenges), 17)
        self.assertEqual(challenges[0].get('name'), 'Local Classic')
        self.assertEqual(len({row.get('theme_id') for row in challenges}), 17)
        self.assertEqual(len({row.get('mission_id') for row in challenges}), 17)
        goals = [goal for row in challenges for goal in row.findall('missions/mission')]
        self.assertEqual(len(goals), len({goal.get('id') for goal in goals}))
        self.assertTrue(all(34000 <= int(goal.get('id')) < 35000 or goal.get('id') == '26401'
                            for goal in goals))
        for row in challenges:
            self.assertGreaterEqual(len(row.findall('missions/mission')), 6)
            self.assertGreater(int(row.find('missions').get('total_xp')), 0)
            self.assertGreater(int(row.find('missions').get('total_items')), 0)
        self.assertNotIn(b'"mini_season"', self.path.read_bytes())
        for row in challenges:
            with self.subTest(season=row.get('name')):
                league = self.enter(row).find('mini_season')
                self.assertEqual(league.get('theme_id'), row.get('theme_id'))
                self.assertEqual(len(league.findall('team')), 8)
                self.assertEqual(len(league.findall('schedule/day')), 28)

    def test_separate_runs_restore_options_and_lookup_prior_game(self):
        first, second = self.challenges()[1:3]
        first_id = int(self.enter(first, game_length=9).find('mini_season').get('run_id'))
        self.assertEqual(self.call('game_option.view', game_type='ARENAMINIS9')
                         .find('game_options').get('innings'), '9')
        report = self.play(first_id)
        second_id = int(self.enter(second, game_length=3).find('mini_season').get('run_id'))
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(self.call('game_option.view', game_type='ARENAMINIS')
                         .find('game_options').get('innings'), '3')
        self.dd = DiamondDynasty(self.path, *self.args)
        self.assertEqual(self.enter().find('mini_season').get('run_id'), str(second_id))
        self.assertEqual(self.enter(first).find('mini_season').get('cur_game'), '1')
        self.enter(second)
        self.assertIsNotNone(self.call('arena_game.summary', uuid=report['game_uuid']).find('arena_game_summary'))
        saved = self.path.read_bytes()
        self.assertEqual(self.dd.record_cpu_report(report, report['game_uuid'], ACCOUNT_ID, USER_NAME, 0),
                         'duplicate')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_picker_exposes_the_native_schedule_and_goal_counts(self):
        for challenge in self.challenges():
            with self.subTest(season=challenge.get('name')):
                self.assertEqual(challenge.get('max_games'), '28')
                missions = challenge.find('missions')
                self.assertEqual(int(missions.get('ms__aadabexac__p')), len(missions.findall('mission')))

    def test_picker_projects_reward_totals_on_the_native_missions_node(self):
        fields = ('total_xp', 'total_stubs', 'total_packs', 'total_player_cards')
        for challenge, expected in zip(self.challenges()[:3], (
                ('18500', '2900', '13', '0'), ('18500', '2300', '19', '0'), ('28000', '3200', '17', '4')),
                strict=True):
            with self.subTest(season=challenge.get('name')):
                missions = challenge.find('missions')
                self.assertEqual(tuple(missions.get(key) for key in fields), expected)

    def test_classic_goal_views_list_pack_rewards(self):
        from dd_economy import BATSKIN, LIVE90, SHOW_PACK

        challenge = self.challenges()[0]
        views = {'picker': challenge, 'hub': self.enter(challenge)}
        for view, response in views.items():
            with self.subTest(view=view):
                goals = {goal.get('name'): goal for goal in response.findall('missions/mission')}
                finalist = goals['Finalist']
                trophy = goals['League Trophy']
                for goal, product, kind, texture in (
                        (finalist, BATSKIN, '6', 'CPACK_BATSKINS'),
                        (trophy, LIVE90, '4', 'PACK_LIVE_DIAMOND_90')):
                    item = goal.find('item')
                    self.assertEqual(goal.get('has_item'), '1', goal.get('name'))
                    self.assertEqual((item.get('id'), item.get('type_id'), item.get('texture_name'),
                                      item.get('quantity')), (str(product), kind, texture, '1'))
                self.assertEqual(trophy.get('stubs_amount'), '750')
                self.assertIn('Live Series 90+', trophy.get('description'))
                self.assertIn('2 x The Show Pack', trophy.get('description'))
                extras = trophy.find('additional_rewards/item')
                self.assertEqual((extras.get('id'), extras.get('quantity')), (str(SHOW_PACK), '2'))
                first_game = goals['First Game']
                self.assertEqual((first_game.get('has_item'), first_game.get('stubs_amount')), ('0', '100'))

    def test_win_goals_pay_once_and_advance_through_postseason(self):
        from dd_mini_catalog import CLASSIC

        self.enter()
        repeated = next(goal for goal in CLASSIC.goals if goal.stat == 'wins' and goal.repeat == 'cycle')
        single = next(goal for goal in CLASSIC.goals if goal.stat == 'qualify' and goal.repeat == 'once')
        before = len(self.dd.state['packs'])
        for _ in range(repeated.target):
            self.play(1, skill='All-Star')
        first = self.enter(run_id=1)
        condition = first.find(f"missions/mission[@id='{repeated.id}']")
        self.assertEqual(condition.get('completions'), '1')
        all_star = next(goal for goal in CLASSIC.goals if goal.stat == 'wins:All-Star')
        self.assertEqual(first.find(f"missions/mission[@id='{all_star.id}']").get('current_progress'),
                         str(repeated.target))
        self.assertGreater(len(self.dd.state['packs']), before)
        for _ in range(28 - repeated.target):
            self.play(1, skill='All-Star')
        after = self.enter(run_id=1)
        self.assertEqual(after.find('mini_season').get('cur_game'), '28')
        self.assertEqual(after.find('mini_season').get('round'), 'semifinal')
        self.assertEqual(after.find(f"missions/mission[@id='{single.id}']").get('completions'), '1')
        for _ in range(4):
            self.play(1, skill='All-Star')
        finish = self.enter(run_id=1)
        self.assertEqual(finish.find('mini_season').get('round'), 'champion')
        self.assertEqual(finish.find('mini_season').get('state'), '5')
        self.assertEqual(self.enter(run_id=1, start_new=1).find('mini_season').get('cur_game'), '0')
        once = self.enter(run_id=1).find(f"missions/mission[@id='{single.id}']")
        self.assertEqual(once.get('completions'), '1')

    def test_wbc_tournament_grants_each_stage_and_repeats_only_the_two_season_goals(self):
        import dd_programs as programs
        from dd_mini_catalog import CHAMPIONSHIP, WORLD_BASEBALL_CLASSIC as season

        tile = next(row for row in self.challenges() if row.get('name') == 'World Baseball Classic')
        missions = tile.find('missions')
        self.assertEqual((tile.get('max_games'), len(missions), missions.get('num_complete')), ('28', 14, '0'))
        self.assertEqual((missions.get('total_player_cards'), missions.get('total_xp'),
                          missions.get('total_stubs')), ('4', '16000', '1000'))
        self.assertEqual([int(row.get('max_progress')) for row in missions], [1] * 6 + [20, 10, 2500, 56, 71, 9, 15, 10])
        self.assertEqual([row.get('name') for row in missions if row.get('is_repeatable') == '1'],
                         ['Win One Game', 'Championship Glory'])
        packs = lambda product: sum(pack['product'] == product for pack in self.dd.state['packs'].values())
        for number in (1, 2):
            self.enter(tile, start_new=1)
            self.play(season.id, win=False, number=number)
            self.assertEqual(packs(programs.WBC_UNIFORMS), number - 1)
            for _ in range(27):
                self.play(season.id, number=number)
            self.assertEqual(packs(programs.WBC_UNIFORMS), number)
            rivals = set()
            for phase, index, name, rank, payout in (
                    ('quarterfinal', 1, 'Cal Raleigh', 85, 3000),
                    ('semifinal', 2, 'Bobby Witt Jr.', 85, 3000),
                    ('final', 3, 'Hyun-Jin Ryu', 86, 5000),
                    ('champion', 5, 'Alex Bregman', 88, 5000)):
                self.dd = DiamondDynasty(self.path, *self.args)
                view = self.enter(tile)
                root = view.find('mini_season')
                self.assertEqual(root.get('round'), phase)
                row = view.findall('missions/mission')[index]
                self.assertEqual((row.get('completions'), row.get('xp_amount'), row.get('stubs_amount')),
                                 ('1', str(payout), '250'))
                item = row.get('item_id')
                self.assertEqual(self.dd.state['owned_items'][item], 1)
                self.assertEqual(self.dd.state['no_sell_items'][item], 1)
                detail = self.call('inventory.view_item', item_id=item).find('player')
                self.assertEqual((detail.get('name'), detail.get('rank'), detail.get('series_id')),
                                 (name, str(rank), '10028'))
                if name == 'Hyun-Jin Ryu':
                    self.assertEqual((detail.get('roster_player_id'), detail.get('stamina'),
                                      detail.get('throw_hand')), ('0', '91', '1'))
                    self.assertNotIn(int(item), self.dd.cards)
                else:
                    self.assertIn(int(item), self.dd.owned(self.dd.state))
                if phase == 'champion':
                    self.assertEqual(root.get('state'), '5')
                    break
                rival = int(root.findall('schedule/day')[-1].find('game').get('away_team'))
                self.assertNotIn(rival, rivals | {0})
                rivals.add(rival)
                for win in (False, True, True):
                    report = self.play(season.id, win=win, number=number)
            self.assertEqual(packs(CHAMPIONSHIP), number)
            self.assertEqual(self.dd.state['solo_stubs'], 1000)
            before = self.path.read_bytes()
            self.assertEqual(self.dd.record_cpu_report(report, report['game_uuid'], ACCOUNT_ID, USER_NAME, 0),
                             'duplicate')
            self.assertEqual(self.path.read_bytes(), before)

    def test_wbc_last_seed_can_advance_or_be_eliminated_in_each_round(self):
        from dd_mini import DAYS, postseason
        from dd_mini_catalog import WORLD_BASEBALL_CLASSIC as season

        order = [1, 2, 3, 4, 5, 6, 7, 0]
        results = [{}] * len(DAYS)
        for phase, opponent in (('quarterfinal', 1), ('semifinal', 4), ('final', 2)):
            self.assertEqual(postseason(dict(results=results), order, season)[:2], (phase, (0, opponent)))
            loss = dict(winner=opponent, loser=0)
            self.assertEqual(postseason(dict(results=results + [loss, loss]), order, season)[:2],
                             ('eliminated', None))
            results.extend([dict(winner=0, loser=opponent)] * 2)
        self.assertEqual(postseason(dict(results=results), order, season)[0], 'champion')
        self.assertEqual(postseason(dict(results=results), order)[0], 'eliminated')

    def test_wbc_catalogue_and_local_edition_stats_count_only_for_squad_appearances(self):
        import dd_programs as programs
        from dd import load_card_records, load_catalogue
        from dd_mini_catalog import WORLD_BASEBALL_CLASSIC as season
        from dd_mini_progress import record_goals
        from dd_shop_local import LOCAL_EDITIONS, WBC_REWARDS

        specs = [r.value for g in season.goals for r in g.rewards if r.kind == 'card']
        records = [r for r in load_card_records() if r['uuid'] in WBC_REWARDS]
        if not records:
            records = list(WBC_REWARDS.values())
        imported = DiamondDynasty(self.path, load_catalogue(ROSTER_SOURCE, records=records))
        for spec in specs:
            if spec.name == 'Hyun-Jin Ryu':
                self.assertEqual(programs.resolve(imported, spec), spec.standin)
                continue
            catalogue = imported.cards[programs.resolve(imported, spec)]
            self.assertEqual(catalogue.imported['uuid'], spec.catalogue_uuid)
            edition = LOCAL_EDITIONS[spec.catalogue_uuid]
            self.assertEqual(programs.resolve(self.dd, spec), edition.item)
            self.assertEqual(self.dd.make_local_edition(edition).attributes, catalogue.attributes)
        state = deepcopy(self.dd.state)
        item, _ = programs.grant(self.dd, state, season.goals[1].rewards[0])
        self.dd.save(state)
        self.dd = DiamondDynasty(self.path, *self.args)
        squad = deepcopy(self.dd.state['squad'])
        squad['lineup'][0][0] = item
        self.assertTrue(self.dd.legal(squad, self.dd.state))
        from dataclasses import replace
        pitcher = self.dd.cards[squad['starters'][0]]
        wbc_pitcher = replace(pitcher, imported=dict(uuid='11111111' * 4, series=programs.WBC_SERIES))
        self.dd.cards[wbc_pitcher.item] = wbc_pitcher
        squad['starters'][0] = wbc_pitcher.item
        run = dict(squad=squad)
        hitting = dict(hits=20, plate_appearances=30, doubles=0, triples=0, home_runs=0, runs=0,
                       rbi=0, stolen_bases=0, walks=0)
        pitching = dict(strikeouts=10, pitching_outs=9)
        report = dict(totals=dict(home=dict(hits=20, runs=1), away=dict(runs=0)),
                      card_stats={'home': {item: hitting, squad['bench'][0]: hitting,
                                           wbc_pitcher.item: pitching}})
        record_goals(self.dd, run, season, report, 'home', (), 'Rookie')
        units = run['goal_units']
        self.assertEqual([units[str(season.goals[i].id)] for i in (6, 7, 8, 11)], [20, 10, 1860, 9])
        squad['lineup'][0][0] = 118526
        squad['starters'][0] = pitcher.item
        record_goals(self.dd, run, season, report, 'home', (), 'Rookie')
        self.assertEqual(units[str(season.goals[8].id)], 1860)

    def test_classic_v1_save_keeps_first_game_receipt_and_award(self):
        self.enter()
        report = self.play(1)
        state = deepcopy(self.dd.state)
        run = state['mini_season']
        keys = {'squad', 'results', 'pending', 'receipts', 'game_length'}
        state['mini_season'] = {key: value for key, value in run.items() if key in keys}
        state['mini_season']['results'] = [dict(winner=0, loser=7)]
        receipt = state['mini_season']['receipts'][report['game_uuid']]
        for field in ('goal_awards', 'run_id', 'xp', 'aligned_progress'):
            del receipt[field]
        state.pop('mini_active')
        self.dd.save(state)
        self.dd = DiamondDynasty(self.path, *self.args)
        saved = self.path.read_bytes()
        view = self.enter(run_id=1)
        self.assertEqual(view.find("missions/mission[@id='26401']").get('completions'), '1')
        self.assertEqual(self.path.read_bytes(), saved)
        self.play(1)
        self.assertEqual(self.dd.state['solo_stubs'], 100)
        saved = self.path.read_bytes()
        self.assertEqual(self.dd.record_cpu_report(report, report['game_uuid'], ACCOUNT_ID, USER_NAME, 0),
                         'duplicate')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_postgame_receipts_keep_game_currency_and_goal_pack(self):
        from dd_economy import SHOW_PACK

        self.enter()
        club = self.call('arena_team.view', mini_run_id=1, mini_cpu_idx=7).find('arena_team')
        self.assertEqual((club.get('id'), club.get('location'), club.get('name')), ('0', 'Tokyo', 'Kaiju'))
        self.assertEqual((club.get('home_uniform_team_id'), club.get('away_uniform_team_id')), ('0', '0'))
        loss = self.play(1, win=False)
        first = self.call('mlb_game.view_post_game', uuid=loss['game_uuid']).find('post_game')
        self.assertEqual((first.get('earned_tickets'), first.get('earned_stubs')), ('50', '100'))
        self.assertEqual(first.findall('rewards/reward'), [])
        summary = self.call('arena_game.summary', uuid=loss['game_uuid']).find('arena_game_summary')
        visitor = summary.find('away_team')
        self.assertEqual((visitor.get('id'), visitor.get('location'), visitor.get('name')), ('0', 'Tokyo', 'Kaiju'))
        self.assertEqual(summary.find('game').get('away_name'), 'Kaiju')
        self.assertEqual(summary.get('winning_team'), 'Kaiju')

        away_win = self.play(1)
        summary = self.call('arena_game.summary', uuid=away_win['game_uuid']).find('arena_game_summary')
        host = summary.find('home_team')
        self.assertEqual((host.get('id'), host.get('location'), host.get('name')), ('6', 'Seoul', 'Singers'))
        self.assertEqual(summary.find('game').get('away_name'), 'Bearcats')
        for _ in range(3):
            win = self.play(1)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, *self.args)
        self.assertEqual(self.dd.record_cpu_report(win, win['game_uuid'], ACCOUNT_ID, USER_NAME, 4), 'duplicate')
        finish = self.call('mlb_game.view_post_game', uuid=win['game_uuid']).find('post_game')
        self.assertEqual((finish.get('earned_tickets'), finish.get('earned_stubs')), ('50', '0'))
        packs = {item.get('id') for item in finish.findall('rewards/reward[@type_id="4"]')}
        self.assertTrue(any(pack in packs and entry['product'] == SHOW_PACK
                            for pack, entry in self.dd.state['packs'].items()))
        original = self.call('mlb_game.view_post_game', uuid=loss['game_uuid']).find('post_game')
        self.assertEqual(ET.tostring(original), ET.tostring(first))
        self.assertEqual(self.path.read_bytes(), saved)

    def test_quit_leaves_progress_intact_and_pending_run_cannot_be_switched(self):
        from dd_mini_catalog import SEASONS

        first, second = self.challenges()[1:3]
        run_id = int(self.enter(first).find('mini_season').get('run_id'))
        self.play(run_id, outcome='QUIT')
        self.assertEqual(self.enter(first).find('mini_season').get('cur_game'), '0')
        self.assertEqual(self.enter(first).find('missions').get('num_complete'), '0')
        self.call('arena_mini_season.start_game', run_id=run_id)
        saved = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.enter(second)
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.call('arena_mini_season.start_game', run_id=list(SEASONS)[2])
        self.assertEqual(self.path.read_bytes(), saved)

    def test_each_goal_grants_listed_rewards_and_rechecks_are_byte_stable(self):
        import dd_economy as economy
        from dd_mini_catalog import SEASONS
        from dd_mini_progress import grant_goals

        for season in SEASONS.values():
            for goal in season.goals:
                with self.subTest(season=season.name, goal=goal.name):
                    state = deepcopy(self.dd.state)
                    state['progression'] = {'xp': 401000}
                    fresh = deepcopy(state)
                    run = {'goal_units': {str(goal.id): goal.target * goal.scale}}
                    self.assertEqual(grant_goals(self.dd, state, run, season), [goal.id])
                    sums = Counter({kind: sum(reward.value for reward in goal.rewards if reward.kind == kind)
                                    for kind in ('xp', 'stubs')})
                    self.assertEqual(state['progression']['xp'] - 401000, sums['xp'])
                    self.assertEqual(economy.wallet(state) - economy.wallet(fresh), sums['stubs'])
                    packs = Counter(row['product'] for row in state['packs'].values())
                    packs.subtract(row['product'] for row in fresh['packs'].values())
                    self.assertEqual(+packs, Counter(r.value for r in goal.rewards if r.kind == 'pack'))
                    for reward in goal.rewards:
                        if reward.kind == 'item':
                            item = str(reward.value)
                            self.assertEqual(state['owned_items'][item], 1)
                            self.assertEqual(state['no_sell_items'][item], 1)
                    settled = deepcopy((state, run))
                    self.assertEqual(grant_goals(self.dd, state, run, season), [])
                    self.assertEqual((state, run), settled)

    def test_every_awarded_pack_opens_through_the_normal_inventory_route(self):
        import dd_economy as economy
        from dd_mini_catalog import SEASONS

        products = {reward.value for season in SEASONS.values() for goal in season.goals
                    for reward in goal.rewards if reward.kind == 'pack'}
        for product in sorted(products):
            with self.subTest(product=economy.PACKS[product].name):
                state = deepcopy(self.dd.state)
                identifier = economy.give_packs(state, product, no_sell=True)
                self.dd.save(state)
                if economy.PACKS[product].is_choice:
                    view = self.call('inventory.draft_pack_open', item_draft_pack_id=identifier)
                    route = 'inventory.draft_pack_submit_picks'
                    for round_index in range(int(view.find('draft').get('round_total'))):
                        size = int(view.find('draft').get('picks_total'))
                        options = view.findall('draft/picks_current/item')
                        picks = ','.join(row.get('id') for row in options[:size])
                        args = dict(item_draft_pack_id=identifier, current_round=round_index, item_pick_ids=picks)
                        view = self.call(route, **args)
                        self.assertIsNotNone(view.find('draft/picks_previous/item'))
                else:
                    route, args = 'inventory.open_pack', {'item_id': identifier}
                    self.assertIsNotNone(self.call(route, **args).find('items/item'))
                self.assertNotIn(identifier, self.dd.state['packs'])
                saved = self.path.read_bytes()
                self.call(route, **args)
                self.assertEqual(self.path.read_bytes(), saved)

    def test_scoped_squad_edit_does_not_edit_the_base_squad(self):
        self.enter()
        original = self.dd.state['squad']['lineup'][:]
        self.call('arena_squad.swap_position', mini_run_id=1, type1='lineup', type2='lineup',
                  slot_from=0, slot_to=1)
        self.assertEqual(self.dd.state['squad']['lineup'], original)
        switched = self.call('arena_squad.view_lineup', mini_run_id=1).findall('arena_lineups/lineup/position')
        self.assertEqual([int(row.get('item_id')) for row in switched[:2]], [original[1][0], original[0][0]])

    def test_player_goal_requires_the_awarded_card_in_the_season_squad(self):
        import dd_economy as economy
        from dd_mini_catalog import SEASONS

        season = SEASONS[34100]
        goal = next(goal for goal in season.goals if goal.selector == ('items', (119228,)))
        state = deepcopy(self.dd.state)
        economy.give_item(state, 119228, no_sell=True)
        self.dd.save(state)
        self.enter(goal_id=season.challenge_id)
        stats = {119228: {'strikeouts': goal.target}}
        self.play(season.id, card_stats=stats)
        self.assertNotIn(str(goal.rewards[0].value), self.dd.state['owned_items'])
        self.call('arena_squad.assign_player', mini_run_id=season.id, type='starters',
                  slot=0, item_mlb_player_id=119228)
        self.play(season.id, card_stats=stats)
        self.assertEqual(self.dd.state['owned_items'][str(goal.rewards[0].value)], 1)

    def test_capped_theme_filters_and_rejects_owned_high_rated_cards(self):
        import dd_economy as economy
        from dd_mini_catalog import SEASONS

        season = SEASONS[34250]
        state = deepcopy(self.dd.state)
        economy.give_item(state, 121937)
        self.dd.save(state)
        self.enter(goal_id=season.challenge_id)
        view = self.call('arena_squad.filter_inventory', mini_run_id=season.id)
        self.assertIsNone(view.find("arena_cards/arena_card[@item_id='121937']"))
        # Cards above the limit must not leave gaps or empty pages in front of the allowed ones.
        state = deepcopy(self.dd.state)
        for card in sorted((c for c in self.dd.cards.values() if c.position == 6), key=lambda c: -c.rank)[:12]:
            economy.give_item(state, card.item)
        for card in [c for c in self.dd.cards.values() if c.position == 6 and c.rank <= season.max_rank][:12]:
            economy.give_item(state, card.item)
        self.dd.save(state)
        seen, page, pages = [], 0, 1
        while page < pages:
            view = self.call('arena_squad.filter_inventory', mini_run_id=season.id, filt_pos=6, page=page)
            stats, rows = view.find('page_stats'), view.findall('arena_cards/arena_card')
            pages, page = int(stats.get('max_page')), page + 1
            self.assertEqual(len(rows), 7 if page < pages else int(stats.get('total')) - 7 * (pages - 1))
            seen += [int(row.get('item_id')) for row in rows]
        self.assertGreater(pages, 1)
        self.assertEqual(len(set(seen)), len(seen))
        self.assertTrue(all(self.dd.cards[item].rank <= season.max_rank for item in seen))
        saved = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, '79 OVR'):
            self.call('arena_squad.assign_player', mini_run_id=season.id, type='starters',
                      slot=0, item_mlb_player_id=121937)
        self.assertEqual(self.path.read_bytes(), saved)

    def cover_reward(self, season_id):
        import dd_mini_catalog as catalog

        (name, series, rank), goal_id = COVER_PRIZES[season_id]
        season = catalog.SEASONS[season_id]
        goal = next(goal for goal in season.goals if goal.id == goal_id)
        reward = next(reward for reward in goal.rewards if reward.kind == 'card')
        self.assertEqual((reward.value.name, reward.value.series, reward.value.rank), (name, series, rank))
        return season, goal, reward

    def test_cover_cards_join_the_last_season_objective(self):
        for season_id in COVER_PRIZES:
            with self.subTest(season=season_id):
                season, goal, reward = self.cover_reward(season_id)
                self.assertIs(goal.rewards[0], reward)
                self.assertEqual(season.goals[season.goals.index(goal) + 1].name, 'October Berth')
                rewards = Counter((reward.kind, reward.value)
                                  for goal in season.goals for reward in goal.rewards)
                self.assertFalse(Counter(PRIOR_REWARDS[season_id]) - rewards)
                self.assertEqual(rewards - Counter(PRIOR_REWARDS[season_id]),
                                 Counter({('card', reward.value): 1}))

    def test_picker_shows_the_cover_card_and_counts_it(self):
        import dd_programs as programs

        for season_id, (_, goal_id) in COVER_PRIZES.items():
            with self.subTest(season=season_id):
                _, _, reward = self.cover_reward(season_id)
                challenge = next(row for row in self.challenges()
                                 if row.get('mission_id') == str(season_id))
                goal = challenge.find(f"missions/mission[@id='{goal_id}']")
                self.assertEqual(goal.get('item_id'), str(programs.resolve(self.dd, reward.value)))
                self.assertEqual(goal.get('has_item'), '1')
                self.assertEqual(challenge.find('missions').get('total_player_cards'),
                                 str(COVER_CARD_TOTALS[season_id][1]))

    def test_cover_card_without_import_is_its_stand_in(self):
        import dd_economy as economy
        import dd_programs as programs

        for season_id, ((name, series, rank), _) in COVER_PRIZES.items():
            with self.subTest(season=season_id):
                _, _, reward = self.cover_reward(season_id)
                item = programs.resolve(self.dd, reward.value)
                self.assertEqual(item, reward.value.standin)
                face = economy.item_fields(self.dd, item)
                self.assertEqual((face['name'], face['series'], face['rank']),
                                 (name, series, rank))

    def test_standin_card_detail_without_a_donor_has_its_own_identity(self):
        _, _, reward = self.cover_reward(34450)
        player = self.call('inventory.view_item', item_id=reward.value.standin).find('player')
        self.assertEqual(player.get('roster_player_id'), '0')
        self.assertEqual((player.get('name'), player.get('first_name'), player.get('last_name')),
                         ('Joe Mauer', 'Joe', 'Mauer'))
        self.assertEqual((player.get('display_position'), player.get('position'), player.get('role')),
                         ('C', '1', '7'))
        biography = next(iter(self.dd.cards.values())).biography()
        self.assertLessEqual(set(biography), set(player.attrib))
        values = [int(value) for token in player.get('player_attributes').split('|')
                  for value in token.split(',')]
        self.assertEqual(values[0], 96)
        self.assertEqual(set(values[1:]), {0})
        self.assertEqual((player.get('ovr'), player.get('stat_names'), player.get('remaining_time')),
                         ('96', 'ENERGY', '0'))
        self.assertTrue(player.get('appearance_names') and player.get('attribute_names'))
        self.assertTrue(player.get('player_appearances'))


class StandinCardDetailTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ROSTER_SOURCE)
        cls.args = starter_catalogue(players.values()), load_clubs(ROSTER_SOURCE, players)
        cls.identities = load_players(ROSTER_SOURCE, include_non_mlb=True).values()

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.dd = DiamondDynasty(Path(folder) / 'state.json', *self.args)
        self.dd.bind_reward_metadata([], self.identities, {}, {})
        self.call('arena_team.create', name='Bearcats', location='Arizona', abbreviation='ARI')

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def cover_reward(self, season_id):
        import dd_mini_catalog as catalog

        (name, series, rank), goal_id = COVER_PRIZES[season_id]
        season = catalog.SEASONS[season_id]
        goal = next(goal for goal in season.goals if goal.id == goal_id)
        reward = next(reward for reward in goal.rewards if reward.kind == 'card')
        self.assertEqual((reward.value.name, reward.value.series, reward.value.rank), (name, series, rank))
        return reward

    def test_forever_marte_detail_keeps_reward_identity_and_empty_ratings(self):
        from dd import RATINGS

        live = self.call('inventory.view_item', item_id=115865).find('player')
        reward = self.call('inventory.view_item', item_id=768865829).find('player')
        self.assertEqual(reward.get('roster_player_id'), live.get('roster_player_id'))
        self.assertEqual(reward.get('roster_player_id'), '15865')
        for key in ('id', 'item_id', 'item_mlb_player_id'):
            self.assertEqual(reward.get(key), '768865829')
        self.assertNotEqual(reward.get('uuid'), live.get('uuid'))
        self.assertEqual((reward.get('name'), reward.get('display_position'), reward.get('jersey_number')),
                         ('Ketel Marte', '2B', '4'))
        self.assertTrue(RATINGS.keys().isdisjoint(reward.attrib))
        values = reward.get('player_attributes').replace(',', '|').split('|')
        self.assertEqual(values[0], '85')
        self.assertEqual(set(values[1:]), {'0'})

    def test_standin_card_detail_borrows_the_same_players_biography(self):
        import dd_programs as programs

        reward = self.cover_reward(34700)
        donor = next(iter(self.dd.reward_roster[programs.normalized('Brandon Nimmo')]))
        biography = donor.biography()
        player = self.call('inventory.view_item', item_id=reward.value.standin).find('player')
        self.assertEqual(player.get('roster_player_id'), str(donor.player_id))
        self.assertEqual((player.get('name'), player.get('first_name'), player.get('last_name')),
                         ('Brandon Nimmo', 'Brandon', 'Nimmo'))
        self.assertEqual((player.get('display_position'), player.get('position'), player.get('role')),
                         ('LF', '6', '7'))
        for name in ('bat_hand', 'throw_hand', 'jersey_number'):
            self.assertEqual(player.get(name), str(biography[name]))
        self.assertEqual(player.get('player_appearances'), donor.game_fields()['player_appearances'])
        values = [int(value) for token in player.get('player_attributes').split('|')
                  for value in token.split(',')]
        self.assertEqual(values[0], 89)
        self.assertEqual(set(values[1:]), {0})
        self.assertNotEqual(player.get('player_attributes'),
                            donor.game_fields()['player_attributes'])

    def test_program_standin_card_detail_gets_a_name_and_a_position(self):
        import dd_economy as economy
        import dd_programs as programs

        spec = next(spec for spec in programs.STANDIN_CARDS.values() if spec.name == 'Tom Glavine')
        self.assertEqual(economy.REWARD_CARDS[spec.standin][0], 'Tom Glavine [local stand-in]')
        player = self.call('inventory.view_item', item_id=spec.standin).find('player')
        self.assertEqual((player.get('name'), player.get('first_name'), player.get('last_name')),
                         ('Tom Glavine', 'Tom', 'Glavine'))
        self.assertEqual((player.get('display_position'), player.get('position'), player.get('role')),
                         ('SP', '0', '0'))
        self.assertEqual(player.get('ovr'), '99')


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
            self.assertEqual(game.find('game').get('away_name'), 'Kaiju')
            self.assertEqual(game.find('home_team').get('location'), 'Arizona')
            self.assertEqual(game.find('away_team').get('location'), 'Tokyo')
            self.assertEqual(dd.state['solo_stubs'], 100)
            self.assertEqual(dd.record_cpu_report(report, 'first-game', ACCOUNT_ID, USER_NAME, 2), 'duplicate')
            self.assertEqual(path.read_bytes(), saved)
