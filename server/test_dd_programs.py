import unittest
from copy import deepcopy
from collections import Counter
from dataclasses import replace

import dd_programs as programs


def assert_tier_pays_once(test, dd, program, stop):
    threshold, rewards = program.levels[stop - 1]
    task = programs.mission('settlement', 'Settlement', 1, threshold, 'Test', 'hits')
    test_program = replace(program, tasks=(task,))
    state = {'dd_programs': {str(program.id): {'tiers': [p for p, _ in program.levels[:stop - 1]]}}}
    test.assertTrue(programs.credit(dd, state, test_program, 'verified-1', {task.key: 1}))
    test.assertEqual(programs.saved_program(state, test_program)['tiers'][-1], threshold)
    for reward, count in Counter(rewards).items():
        if reward.kind == 'pack':
            actual = sum(pack['product'] == reward.value and pack['no_sell'] == reward.no_sell
                         for pack in state.get('packs', {}).values())
            test.assertEqual(actual, count)
        elif reward.kind in ('item', 'card'):
            item = programs.resolve(dd, reward.value) if reward.kind == 'card' else reward.value
            test.assertEqual(state['owned_items'][str(item)], count)
            test.assertEqual(state.get('no_sell_items', {}).get(str(item), 0), count if reward.no_sell else 0)
        elif reward.kind == 'xp':
            test.assertEqual(state['progression']['xp'], reward.value * count)
        elif reward.kind == 'stubs':
            test.assertEqual(state['program_stubs'], reward.value * count)
    snapshot = deepcopy(state)
    test.assertFalse(programs.credit(dd, state, test_program, 'verified-1', {task.key: 1}))
    programs.credit(dd, state, test_program, 'verified-2', {task.key: 1})
    test.assertEqual({key: value for key, value in state.items() if key != 'dd_programs'},
                     {key: value for key, value in snapshot.items() if key != 'dd_programs'})


class ProgramContentTest(unittest.TestCase):
    def test_recorded_track_sizes_and_rotations(self):
        expected = {'wbc': (20, 100), 'finest2': (12, 100), 'topps': (8, 40),
                    'retro': (5, 50), 'spooky': (20, 100), 'captains': (5, 25),
                    'moonshot': (20, 200), 'multiplayer': (71, 350000),
                    'wbc99': (10, 100), 'all-time': (16, 160), 'field-of-dreams': (11, 100),
                    'pack-palooza': (7, 70), 'all-star-game': (10, 100), 'home-run-derby': (6, 50)}
        self.assertEqual({p.key: (len(p.levels), p.levels[-1][0])
                          for p in programs.PROGRAMS.values()}, expected)
        self.assertEqual(len(programs.PACK_RULES[programs.WS_REWIND].rounds[0][1]), 18)
        self.assertEqual(len(programs.PACK_RULES[programs.DELUXE].rounds[0][1]), 12)

    def test_verified_credit_and_replay_pay_repeat_cycles_once(self):
        program = programs.PROGRAMS[programs.WBC]
        repeatable = next(task for task in program.tasks if task.repeatable)
        state = {}
        programs.credit(None, state, program, 'game-1', {repeatable.key: 4000 * 3})
        self.assertEqual(state['dd_programs'][str(program.id)]['points'], 8)
        self.assertEqual(len(state['packs']), 2)
        snapshot = deepcopy(state)
        programs.credit(None, state, program, 'game-1', {repeatable.key: 4000 * 3})
        self.assertEqual(state, snapshot)
        programs.credit(None, state, program, 'game-2', {repeatable.key: 2000 * 3})
        self.assertEqual(state['dd_programs'][str(program.id)]['points'], 12)
        self.assertEqual(len(state['packs']), 2)
        self.assertEqual(len(state['owned_items']), 1)

    def test_multiplayer_wheel_pays_each_crossed_cycle_once(self):
        program = programs.PROGRAMS[programs.FOREVER]
        state = {}
        repeatable = next(task for task in program.tasks if task.repeatable)
        credits = {repeatable.key: repeatable.target * repeatable.scale * 41}
        programs.credit(None, state, program, 'verified-forever-1', credits)
        saved = programs.saved_program(state, program)
        self.assertEqual((saved['points'], len(saved['tiers']), saved['bonus']), (410000, 71, 2))
        # Nine card tiers contribute 90,000 XP, crossing three existing XP Path Stubs rewards.
        self.assertEqual(state['progression']['xp'], 90000)
        self.assertEqual(state['program_stubs'], 2500)
        snapshot = deepcopy(state)
        programs.credit(None, state, program, 'verified-forever-1', credits)
        self.assertEqual(state, snapshot)


import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_affinity as affinity
import dd_economy as economy
import olserver as ol
from card_art_runtime import ArtBundle
from dd import TEAM_ID, DiamondDynasty, load_catalogue, load_clubs, load_players
from test_game_report import fixture


class ProgramProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ol.ROSTER_SOURCE)
        cls.catalogue = load_catalogue(ol.ROSTER_SOURCE, players=players)
        cls.clubs = load_clubs(ol.ROSTER_SOURCE, players)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'profile.json'
        self.restart()
        self.call('arena_team.create', name='Local')

    def restart(self):
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def test_forever_bat_reward_faces(self):
        view = self.call('program.view', program_id=programs.FOREVER)
        bats = {int(row.get('level')): row.find('item').get('texture_name')
                for row in view.findall("program/rewards/reward[@type_id='2']")}
        self.assertEqual(bats, {
            1: 'BATSKIN_COMICPOWERS', 10: 'BATSKIN_CRAYON', 17: 'BATSKIN_IVY',
            24: 'BATSKIN_DRAGONFIRE', 31: 'BATSKIN_KABOOM', 38: 'BATSKIN_VINTAGEWOOD',
            45: 'BATSKIN_ICECREAM', 52: 'BATSKIN_BEARATTACK', 59: 'BATSKIN_GOOSE',
            66: 'BATSKIN_VICTUSWARHAWK',
        })

    def test_a_moment_starts_in_its_own_situation(self):
        """The game asks for the situation without naming a Moment, right after it was shown. Without an answer it starts
        at 0-0 in the top of the 1st, and the runners stand there for the other club."""
        moments = {moment.id: moment for moment in (*programs.MOMENTS, *affinity.MOMENTS)}

        def opened(*ids):
            shown = self.call('singles_mission.view_missions_by_ids', moment_ids=','.join(map(str, ids)))
            starts = {int(row.get('Id')): json.loads(row.get('PerGameOptions'))['OptionsList'][0]['StartingSituationData']
                      for row in shown.iter('SinglesMission')}
            for route in ('arena_tutorial.singles_mission.view_situations', 'singles_mission.view_situations'):
                rows = self.call(route).findall('Situation')
                answered = {int(row.get('id')): json.loads(row.get('data')) for row in rows}
                self.assertEqual(len(rows), len(answered), route)
                for number in ids:
                    named = self.call('singles_mission.view_situations', situation_ids=moments[number].situation_id).find('Situation')
                    self.assertEqual(answered[moments[number].situation_id], json.loads(named.get('data')), (route, number))
            return starts, answered

        slam, scoring, lead, braves = 28032, 29092, 29093, 28230
        for page in ((slam,), (scoring, lead), (braves,), (slam,)):       # another page, then back
            starts, answered = opened(*page)
            for number in page:
                bases = [starts[number][base] for base in ('firstBase', 'secondBase', 'thirdBase')]
                # Places in the order, counted from 0: the men who bat before the first one.
                self.assertEqual(bases, [8, 7, 6] if number in (slam, scoring) else [-1, -1, 6], number)
        self.assertEqual([answered[moments[slam].situation_id][key] for key in ('inning', 'inningIsTop', 'scoreCPU')], [9, False, 3])
        pitching = next(moment for moment in programs.MOMENTS if programs.moment_requirements(moment)[0] == 'pitching')
        _, answered = opened(pitching.id)
        self.assertEqual([answered[pitching.situation_id][key] for key in ('inning', 'inningIsTop')], [9, True])

    def test_a_card_of_a_newer_version_is_left_out_of_the_inventory_and_kept(self):
        state = dict(self.dd.state, owned_items={**self.dd.state.get('owned_items', {}), '539013044': 1, '541001': 1})
        self.dd.save(state)
        self.restart()
        items = {row.get('item_id') or row.get('id') for row in self.call('inventory.view').iter() if row.get('item_id') or row.get('id')}
        self.assertIn('541001', items)
        self.assertNotIn('539013044', items)
        self.assertEqual(self.dd.state['owned_items']['539013044'], 1)

    def test_what_the_game_reads_as_json_in_a_moment_is_plain(self):
        """The game's own reader stops at an escaped letter (King Félix as \\u00e9), and the page never opens."""
        for moment in (*programs.MOMENTS, *affinity.MOMENTS):
            shown = self.dd.reply('singles_mission.view_missions_by_ids', {'moment_ids': str(moment.id)})
            answer = self.dd.reply('arena_tutorial.singles_mission.view_situations', {})
            self.assertIn(f'id="{moment.situation_id}"', answer)
            for text in (shown, answer):
                for row in ET.fromstring(text).iter():
                    for name, value in row.attrib.items():
                        if value.startswith('{'):
                            self.assertTrue(value.isascii() and '\\' not in value, (moment.task.name, name))

    def test_program_tabs_and_recorded_rewards(self):
        view = self.call('program.list', program_group_id=10002)
        names = [row.get('name') for row in view.findall('programs/program')]
        self.assertEqual(names, [
            'Forever Moonshot Event', 'Captain Blizzard', '99 OVR World Baseball Classic',
            'All-Time Teams', '2026 Finest 2', 'Spooky', 'Retro World Series',
            '2026 Topps Update Series Baseball - Black Gold', 'MLB at Field of Dreams',
            '2026 MLB All-Star Game', '2026 Home Run Derby', 'Pack Palooza',
            'World Baseball Classic Pool D', 'Starter',
        ])
        self.assertEqual(names[0], 'Forever Moonshot Event')
        self.assertEqual(names[-1], 'Starter')
        affinity_rows = self.call('program.list', program_group_id=10015, team_id=4)
        self.assertEqual([row.get('name') for row in affinity_rows.findall('programs/program')],
                         ['Toronto Blue Jays', 'Toronto Blue Jays #1 Fan'])
        for tab in (programs.PLAYER, programs.SPOTLIGHT, programs.LEGACY):
            rows = self.call('program.list_filtered', program_group_id=tab).findall('programs/program')
            self.assertFalse(rows)
        active = self.call('program.find_active', program_group_name='Multiplayer').find('program')
        self.assertEqual(active.get('id'), str(programs.FOREVER))
        view = self.call('program.view', program_id=programs.FOREVER).find('program')
        self.assertEqual(view.get('max_bonus_tickets'), '30000')
        self.assertEqual(view.find("rewards/reward[@level='67']/item").get('quantity'), '2')
        options = view.findall("rewards/reward[@level='11']/item/item_exclusives/item_exclusive")
        self.assertEqual(len(options), 18)
        self.assertEqual(sum(int(row.get('rank')) >= 95 for row in options), 12)
        self.assertEqual([row.get('name') for row in options[:2]], ['Byron Buxton', 'Bryce Harper'])
        self.assertEqual(view.find('.//goal/where_to_play/mode').get('name'), '1 vs 1 Ranked')
        retro = self.call('program.view', program_id=programs.RETRO).find('program')
        self.assertEqual(retro.find('rewards/reward/extras/extra').get('type_index'), '0')

    def test_program_progress_currency_and_bonus_preview(self):
        from dd_progression import STARTER, XP_PATH

        affinity = self.call('program.list', program_group_id=10015, team_id=4)
        team_program = int(affinity.find('programs/program').get('id'))
        field = 'progress_currency_paap5ap5_j1_'
        for program_id, currency, ui_type in ((XP_PATH, '0', '0'), (STARTER, '2', '1'),
                                              (programs.WBC, '2', '1'), (programs.FOREVER, '2', '2'),
                                              (team_program, '1', '2')):
            with self.subTest(program_id=program_id):
                row = self.call('program.view', program_id=program_id).find('program')
                self.assertEqual(row.get(field), currency)
                self.assertEqual(row.get('ui_type'), ui_type)
                if program_id == programs.FOREVER:
                    rewards = row.findall('unlimited_rewards/unlimited_reward')
                    self.assertEqual(len(rewards), 5)
                    self.assertTrue(all(reward.get('texture_name') for reward in rewards))
                elif program_id == XP_PATH:
                    rewards = row.findall('unlimited_rewards/unlimited_reward')
                    self.assertEqual([reward.get('name') for reward in rewards], ['The Show Pack'])
                else:
                    self.assertIsNone(row.find('unlimited_rewards'))

    def test_six_tracks_pay_every_stop_once(self):
        expected = {'wbc99': 10, 'all-time': 16, 'field-of-dreams': 11,
                    'pack-palooza': 7, 'all-star-game': 10, 'home-run-derby': 6}
        tracks = {entry.key: entry for entry in programs.PROGRAMS.values()}
        for key, count in expected.items():
            with self.subTest(program=key):
                program = tracks.get(key)
                self.assertIsNotNone(program)
                for stop in range(1, count + 1):
                    with self.subTest(stop=stop):
                        assert_tier_pays_once(self, self.dd, program, stop)

    def test_recorded_program_reward_labels_and_currencies(self):
        # Dec 2 recordings X, Y, Z, AA, AB, AC and V/W. The Affinity
        # templates share the recorded XP slot, and Fan has no currency.
        xp_stops = {
            programs.WBC99: {1: 1000, 2: 1000, 4: 1000, 5: 1000, 7: 1000, 8: 1000, 10: 2026},
            programs.ALL_TIME: dict.fromkeys((3, 6, 9, 12, 14), 10000),
            programs.FIELD_DREAMS: dict.fromkeys((2, 4, 6, 8, 10, 11), 1000),
            programs.PACK_PALOOZA: {7: 5000},
            programs.ALL_STAR_GAME: {**dict.fromkeys((2, 4, 6, 8, 9), 1000), 5: 5000},
            programs.HOME_RUN_DERBY: {3: 5000, 5: 5000},
        }
        tracks = [programs.PROGRAMS[identifier] for identifier in xp_stops] + list(affinity.PROGRAMS)
        for track in tracks:
            view = self.call('program.view', program_id=track.id)
            tiers = view.findall('program/rewards/reward')
            self.assertEqual(len(tiers), len(track.levels))
            expected_xp = xp_stops.get(track.id, {11: 4500} if track.key.startswith('affinity-') else {})
            for stop, (tier, (_, rewards)) in enumerate(zip(tiers, track.levels, strict=True), 1):
                with self.subTest(program=track.name, stop=stop):
                    payout = [(extra.get('label'), extra.get('type_index'), int(extra.get('amount')))
                              for extra in tier.findall('extras/extra') if int(extra.get('amount'))]
                    expected = [('XP', '0', expected_xp[stop])] if stop in expected_xp else []
                    if track.key.startswith('affinity-') and stop == 18:
                        expected = [('Stubs', '1', 500 if track.club == affinity.BLUE_JAYS else 1500)]
                    self.assertEqual(payout, expected)
                    if len(rewards) == 1 and rewards[0].kind in ('xp', 'stubs'):
                        self.assertEqual((tier.get('display_index'), tier.get('label_index')), ('2', '2'))
                        item = tier.find('item')
                        self.assertIsNotNone(item)
                        self.assertEqual(item.get('name'), expected[0][0])
                    if rewards[0].kind == 'card':
                        self.assertEqual((tier.get('label_index'), tier.get('type_id')), ('1', '0'))
                    for face in tier.iter():
                        if 'item_mlb_player_id' in face.attrib:
                            self.assertEqual(face.get('type_id'), '0')
                            self.assertIsNotNone(face.get('team_id'))
                            if face.get('team_id') == '0':
                                self.assertEqual(face.get('team_short_name'), 'BAL')

    def test_moonshot_grid_uses_a_background_separate_from_the_pack(self):
        row = self.call('program.list', program_group_id=10002).find("programs/program[@id='26101']")
        self.assertEqual(row.get('texture_name'), 'ANN_WIDEHALF_PURPLE')
        self.assertEqual(row.find('featured_items/featured_item').get('texture_name'), 'CPACK_EVENTS_REWIND')

    def test_moonshot_pack_rewards_use_named_choice_faces(self):
        reply = self.call('program.view', program_id=programs.MOONSHOT)
        for level, name, texture, quantity in (
            (2, 'Events Rewind Choice Pack', 'CPACK_EVENTS_REWIND', '1'),
            (5, '2026 Finest Pack 1 Choice', 'CPACK_DIAMOND_PLAYER', '1'),
            (10, '2026 Finest Pack 2 Choice', 'CPACK_DIAMOND_PLAYER', '1'),
            (15, '2026 Finest Pack 3 Choice', 'CPACK_DIAMOND_PLAYER', '1'),
            (17, 'Events Rewind Choice Pack', 'CPACK_EVENTS_REWIND', '2'),
            (20, 'Events Rewind Choice Pack', 'CPACK_EVENTS_REWIND', '2'),
        ):
            with self.subTest(level=level):
                tier = reply.find(f".//reward[@level='{level}']")
                item = tier.find('item')
                self.assertEqual((item.get('name'), item.get('texture_name'), item.get('quantity')),
                                 (name, texture, quantity))
                self.assertEqual(item.get('item_label_aaadeb49z9__'), name)
                self.assertEqual((tier.get('name'), tier.get('texture_name')), (name, texture))
                self.assertTrue(item.findall('item_exclusives/item_exclusive'))

    def test_wbc99_recorded_track_and_missions(self):
        program = programs.PROGRAMS[programs.WBC99]
        self.assertEqual([threshold for threshold, _ in program.levels], list(range(10, 101, 10)))
        self.assertEqual([rewards for _, rewards in program.levels if rewards[0].kind == 'pack'],
                         [(programs.SHOW,) * 5, (programs.BALLIN,) * 5, (programs.BALLIN,) * 5])
        cards = [rewards[0].value for _, rewards in program.levels if rewards[0].kind == 'card']
        self.assertEqual([card.standin for card in cards],
                         [765071097, 666573950, 770563010, 623374226, 744771806, 667898342, 558776674])
        self.assertTrue(all(card.catalogue_uuid and card.rank == 99 for card in cards))
        self.assertEqual(len(program.tasks), 21)
        self.assertTrue(all(task.modes == programs.ANY_MODE and task.points == 10 for task in program.tasks))
        for tasks, expected, prefix in (
                (program.tasks[:7], [('Ondrej Satoria', 85), ('Raidel Martínez', 86), ('Johan Camargo', 80),
                                     ('Vance Worley', 86), ('Kensuke Kondoh', 89), ('Eddie Rosario', 89),
                                     ('Teruaki Sato', 84)], 'edition-'),
                (program.tasks[14:], [('Bo-gyeong Moon', 89), ('Hyun-Jin Ryu', 86), ('Hyun-Min Ahn', 89),
                                      ('Adam Ottavino', 87), ('James Paxton', 87), ('An-Ko Lin', 87),
                                      ('Didi Gregorius', 89)], 'bonus-')):
            for task, (name, rank) in zip(tasks, expected, strict=True):
                self.assertEqual((task.key, task.stat, task.target), (prefix + programs.normalized(name), 'pxp', 500))
                editions = (84,) if name == 'Teruaki Sato' else (rank, 99)
                self.assertEqual(task.selector, ('editions', (name, programs.WBC_SERIES, editions)))
        self.assertEqual([(task.stat, task.target, task.repeatable) for task in program.tasks[7:14]],
                         [('hits', 10, False), ('strikeouts', 10, False), ('pxp', 1000, False),
                          ('pxp', 2026, True), ('hits', 26, False), ('innings', 26, False),
                          ('strikeouts', 26, False)])
        self.assertTrue(all(task.selector == ('series', programs.WBC_SERIES) for task in program.tasks[7:11]))
        self.assertTrue(all(not task.selector for task in program.tasks[11:14]))

    def test_wbc99_saved_claim_survives_backfill_and_crosses_next_tier_once(self):
        state = deepcopy(self.dd.state)
        state['dd_programs'] = {'26109': dict(points=10, tiers=[10], bonus=0, receipts=['old-game'],
                                             units={'any-hits': 26, 'any-innings': 77, 'series-pxp-2026': 6077})}
        state['progression'] = dict(xp=1000, stats=dict(hits=26, pitching_outs=90, strikeouts=40))
        economy.give_item(state, 765071097, no_sell=True)
        self.dd.save(state)
        self.restart()
        program = programs.PROGRAMS[programs.WBC99]
        view = self.call('program.view', program_id=program.id).find('program')
        self.assertEqual(view.get('tickets_earned'), '10')
        state = deepcopy(self.dd.state)
        self.assertFalse(programs.credit(self.dd, state, program, 'old-game', {'any-innings': 1}))
        increments = {'any-innings': 1, 'series-pxp-2026': 1}
        self.assertTrue(programs.credit(self.dd, state, program, 'new-game', increments))
        self.dd.save(state)
        self.restart()
        state = self.dd.state
        self.assertFalse(programs.credit(self.dd, state, program, 'new-game', increments))
        saved = programs.saved_program(state, program)
        self.assertEqual((saved['points'], saved['tiers'], saved['receipts']), (30, [10, 20, 30], ['old-game', 'new-game']))
        self.assertEqual(saved['units']['series-pxp-2026'], 6078)
        self.assertEqual(state['progression']['xp'], 2000)
        self.assertEqual([state['owned_items'][item] for item in ('765071097', '666573950')], [1, 1])

    def test_wbc99_rosario_uses_full_roster_for_local_edition(self):
        from dd_shop_local import LOCAL_EDITIONS
        players = load_players(ol.ROSTER_SOURCE, include_non_mlb=True)
        self.dd = DiamondDynasty(self.path, load_catalogue(ol.ROSTER_SOURCE, records=[]))
        self.dd.bind_reward_metadata([], players.values(), {}, {})
        reward = programs.PROGRAMS[programs.WBC99].levels[7][1][0]
        edition = LOCAL_EDITIONS[reward.value.catalogue_uuid]
        state = deepcopy(self.dd.state)
        item, _ = programs.grant(self.dd, state, reward)
        self.assertEqual(item, edition.item)
        self.dd.save(state)
        self.restart()
        card = self.dd.cards[item]
        self.assertEqual((card.player_id, card.rank, card.fields()['display_position']), (15365, 99, 'LF'))
        task = next(task for task in programs.PROGRAMS[programs.WBC99].tasks if task.key == 'edition-eddierosario')
        self.assertTrue(programs.matches(self.dd, card, task.selector))
        self.assertIn(item, self.dd.owned(self.dd.state))

    def test_wbc99_reward_faces_and_card_details(self):
        view = self.call('program.view', program_id=programs.WBC99)
        expected = (
            (1, 'Ondrej Satoria', 'SP'), (2, 'Raidel Martínez', 'CP'), (4, 'Johan Camargo', '1B'),
            (5, 'Vance Worley', 'SP'), (7, 'Kensuke Kondoh', 'RF'), (8, 'Eddie Rosario', 'LF'),
            (10, 'Teruaki Sato', '3B'),
        )
        for stop, name, position in expected:
            with self.subTest(player=name):
                face = view.find(f".//reward[@level='{stop}']/item")
                detail = self.call('inventory.view_item', item_id=face.get('id')).find('player')
                for row in (face, detail):
                    self.assertIsNotNone(row)
                    self.assertEqual((row.get('name'), row.get('rank'), row.get('display_position'),
                                      row.get('series_id')), (name, '99', position, '10028'))
                    self.assertNotEqual(row.get('team_id'), '0')

    def test_packaged_program_and_quest_rewards_use_mounted_player_art(self):
        source = ol.ROSTER_SOURCE
        empty = self.path.parent
        players = load_players(source)
        self.dd = DiamondDynasty(empty / 'packaged.json', load_catalogue(source, players=players, records=[]))
        art = ArtBundle.load(empty, app0=source.parents[1], coverage=empty / 'unused.csv',
                             active=set(), roster=self.dd.local_cards.values())
        self.dd.bind_reward_metadata([], load_players(source, include_non_mlb=True).values(),
                                     art.roster_bindings, art.display_bindings, mounted_art=art.mounted_rewards)
        self.call('arena_team.create', name='Local')

        faces = []
        for program in (programs.WBC99, programs.ALL_TIME, programs.FIELD_DREAMS, programs.ALL_STAR_GAME):
            view = self.call('program.view', program_id=program)
            faces.extend(face for face in view.findall('program/rewards/reward/item') if face.get('type_id') == '0')
        quest = self.call('coachs_run.view_challenges')
        for tags in ('base_card', 'rare_card'):
            faces.extend(row.find('item') for row in quest.findall(f'challenges/challenge/rewards/{tags}')
                         if row.get('type_id') == '0')
        self.assertEqual(len(faces), 42)
        for face in faces:
            with self.subTest(player=face.get('name')):
                self.assertNotIn(face.get('actionshot_handle'), ('ACTIONGENERIC', None, ''))
                self.assertTrue(face.get('display_position'))
                self.assertTrue(face.get('first_name') and face.get('last_name'))
                if face.get('team_id') == '0':
                    self.assertEqual(face.get('team_short_name'), 'BAL')

    def test_wbc_credits_accepted_game_before_view(self):
        state = self.dd.state
        programs.record_game(self.dd, state, {
            'uuid': 'earlier-game', 'totals': {'home': {'hits': 18, 'runs': 1}, 'away': {'runs': 0}},
            'progress_stats': {'home': {'pitching_outs': 30}, 'away': {'batter_strikeouts': 24}},
        }, 'home', 'Play vs CPU')
        program = next(p for p in programs.PROGRAMS.values() if p.key == 'wbc99')
        view = self.call('program.view', program_id=program.id)
        for name, progress in (('26 Hits w/ any players', '18'), ('26 IP w/ any players', '10'),
                               ('26 Ks w/ any players', '24')):
            self.assertEqual(view.find(f".//goal[@name='{name}']").get('progress_current'), progress)

    def test_old_save_backfills_verified_totals_once(self):
        state = deepcopy(self.dd.state)
        state['progression'] = dict(xp=500, stats=dict(hits=26, pitching_outs=30, strikeouts=24))
        self.dd.save(state)
        before = self.path.read_bytes()
        self.restart()
        self.assertEqual(self.path.read_bytes(), before)
        wbc = self.call('program.view', program_id=programs.WBC99).find('program')
        self.assertEqual(wbc.get('tickets_earned'), '10')
        self.assertEqual(wbc.find(".//goal[@name='26 IP w/ any players']").get('progress_current'), '10')
        self.assertEqual(self.dd.state['progression']['xp'], 1500)
        original = self.path.read_bytes()
        self.restart()
        self.assertEqual(self.path.read_bytes(), original)

    def test_new_pack_claims_and_replays_consume_each_instance_once(self):
        products = {
            'Premier': 13, 'Ultra or Finest': 14, 'Any Headliners': 33,
            'Weekend Classic Leaderboard Rewind': 4, 'Legend': 3, 'World Baseball Classic Players': 8,
            "St. Patrick's Day": 7, 'Chocolate Bunny': 6, 'Chocolate Eggs': 6, 'Pack Palooza Choice Pack': 33,
            'April Spotlight Pack': 18, 'All-Star Game / Home Run Derby / Draft 26': 11,
            'Home Run Derby 2026': 8, 'Deluxe All-Star Game Pack': 15,
        }
        definitions = {row.name: identifier for identifier, row in economy.PACKS.items() if row.name in products}
        self.assertEqual(set(definitions), set(products))
        for name, options in products.items():
            with self.subTest(product=name):
                product = definitions[name]
                state = deepcopy(self.dd.state)
                identifier = economy.give_packs(state, product)
                self.dd.save(state)
                rule = programs.PACK_RULES[product]
                if rule.rounds:
                    offer = self.call('inventory.draft_pack_open', item_draft_pack_id=identifier)
                    offered = offer.findall('draft/picks_current/item')
                    self.assertEqual(len(offered), options)
                    arguments = dict(item_draft_pack_id=identifier, current_round=0, item_pick_ids=offered[0].get('id'))
                    route = 'inventory.draft_pack_submit_picks'
                    result = self.call(route, **arguments)
                    self.assertEqual(len(result.findall('draft/picks_previous/item')), 1)
                else:
                    self.assertEqual(len(rule.draws), options)
                    arguments = dict(item_id=identifier)
                    route = 'inventory.open_pack'
                    result = self.call(route, **arguments)
                    self.assertEqual(len(result.findall('items/item')), 1)
                self.assertNotIn(identifier, self.dd.state['packs'])
                target = self.path.read_bytes()
                self.restart()
                self.call(route, **arguments)
                self.assertEqual(self.path.read_bytes(), target)

    def test_field_map_and_derby_are_native_selections(self):
        from dd_programs_015 import DERBY_RAID, FIELD_MAP
        field = self.call('arena_quests.view_challenges', challenge_id=FIELD_MAP)
        challenge = field.find(f".//challenge[@id='{FIELD_MAP}']")
        self.assertIsNotNone(challenge)
        self.assertEqual([int(row.get('progress_max')) for row in challenge.findall('goals/goal')],
                         [75, 70, 2, 4, 6, 8, 10, 13, 186])
        self.call('arena_quests.update_active', challenge_id=FIELD_MAP)
        board = self.call('arena_quests.view').find('quests/quest')
        self.assertEqual((board.get('cap_tally'), board.get('fan_tally')), ('1', '20'))
        words = list(map(int, board.get('bits').split(',')))
        self.assertEqual(sum(bool(word & (1 << 21)) for word in words), 186)
        self.assertEqual(sum(bool(word & (1 << 20)) for word in words), 13)
        derby = self.call('raids.enter', raid_id=DERBY_RAID).find(f".//Raid[@Id='{DERBY_RAID}']")
        self.assertIsNotNone(derby)
        self.assertEqual(derby.get('EntryPrice'), '100')
        self.assertEqual([row.get('type') for row in derby.findall('Node')], ['3', '4'])
        self.assertEqual([row.get('stubs') for row in derby.findall('Node/Rewards')], ['100', '200'])
        self.assertIn('Ramone Russell', derby.get('Description'))

    def test_all_time_moment_uses_a_three_inning_squad_game(self):
        view = self.call('program.view', program_id=programs.ALL_TIME)
        goal = view.find(".//goal[@name='All-Time Orioles']")
        self.assertEqual(goal.get('difficulty'), 'Veteran')
        self.assertEqual(goal.get('is_available'), '1')
        mission_id = goal.get('moment_id')
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=mission_id).find('.//SinglesMission')
        options = json.loads(mission.get('PerGameOptions'))['OptionsList'][0]
        self.assertEqual(options['GameplaySetupData']['NumInnings'], 3)
        user_id = options['UsersTeamData']['TeamId']
        self.assertEqual(len(self.call('singles_mission.view_teams', team_ids=user_id).findall('.//arena_player')), 26)

    def test_a_match_is_played_at_its_own_difficulty(self):
        for name, skill in (('All-Time Orioles', '5'), ('AL East All-Time Team', '6')):     # Veteran and All-Star in the game
            with self.subTest(match=name):
                moment = next(entry for entry in programs.MOMENTS if entry.task.name == name)
                mission = self.call('singles_mission.view_missions_by_ids', moment_ids=moment.id).find('.//SinglesMission')
                setup = json.loads(mission.get('PerGameOptions'))['OptionsList'][0]['GameplaySetupData']
                self.assertEqual((setup['HittingDifficulty'], setup['PitchingDifficulty']), (skill, skill))

    def test_field_native_empty_attack_and_connected_layout(self):
        from dd_conquest_field import START, TILES, adjacent
        from dd_programs_015 import FIELD_MAP
        reached, frontier = {START}, [START]
        while frontier:
            current = frontier.pop()
            for tile in set(TILES) - reached:
                if adjacent(current, tile):
                    reached.add(tile)
                    frontier.append(tile)
        self.assertEqual(reached, set(TILES))
        self.call('arena_quests.update_active', challenge_id=FIELD_MAP)
        args = dict(hex_id_from=START, hex_id_to=START + 1)
        self.call('arena_quests.attack_empty', **args)
        board = self.call('arena_quests.view').find('quests/quest')
        self.assertEqual((board.get('cap_tally'), board.get('fan_tally')), ('2', '20'))
        original = self.path.read_bytes()
        self.restart()
        self.call('arena_quests.attack_empty', **args)
        self.assertEqual(self.path.read_bytes(), original)

    def test_field_map_pays_nine_goals_and_program_once(self):
        from dd_conquest_field import CLUBS, GOALS, MINE, STRONGHOLDS, TILES, save
        self.assertEqual(len(set(CLUBS)), 12)
        self.assertEqual(set(STRONGHOLDS) - set(TILES), set())
        from dd_conquest_field import fresh
        run = fresh()
        for tile in run['cells']:
            run['cells'][tile] = [MINE, 1]
        save(self.dd, run)
        self.assertEqual(run['goals'], list(range(9)))
        self.assertEqual(sum(len(entries) for _, _, _, entries in GOALS), 18)
        self.assertEqual(programs.saved_program(self.dd.state, programs.PROGRAMS[programs.FIELD_DREAMS])['points'], 100)
        self.assertEqual(self.dd.state['progression']['xp'], 11000)
        original = self.path.read_bytes()
        self.restart()
        save(self.dd, deepcopy(self.dd.state['conquest_field']))
        self.assertEqual(self.path.read_bytes(), original)

    def test_derby_entry_and_both_bosses_settle_once(self):
        from dd import LOCAL_ACCOUNT_ID
        from dd_programs_015 import DERBY_RAID
        initial = economy.wallet(self.dd.state)
        team = self.call('raids.create_team', raid_id=DERBY_RAID).findtext('TeamId')
        self.call('raids.pay_entry_fees', team_id=team, raid_id=DERBY_RAID)
        self.call('raids.pay_entry_fees', team_id=team, raid_id=DERBY_RAID)
        self.assertEqual(economy.wallet(self.dd.state), initial - 100)
        preview = self.call('raids.get_picks', raid_team_id=team)
        pick = preview.find('arena_cards/arena_card').get('item_id')
        self.call('raids.pick_card', raid_team_id=team, item_mlb_player_id=pick)
        with self.assertRaisesRegex(ValueError, 'next drafted'):
            self.call('raids.start_node', team_id=team, node_index=1)
        for index, expected_balance in ((0, initial), (1, initial + 200)):
            self.call('raids.start_node', team_id=team, node_index=index)
            if index == 1:
                cpu = self.call('arena_team.view_by_team', team_id=2)
                self.assertEqual(cpu.find(".//arena_player[@name='Ramone Russell']").get('pitching_position'), '0')
            args = dict(raid_id=DERBY_RAID, team_id=team, player_id=LOCAL_ACCOUNT_ID, node_index=index, raid_success=True)
            self.call('raids.update_progress', **args)
            self.assertEqual(economy.wallet(self.dd.state), expected_balance)
            original = self.path.read_bytes()
            self.restart()
            self.call('raids.update_progress', **args)
            self.assertEqual(self.path.read_bytes(), original)
        program = programs.saved_program(self.dd.state, programs.PROGRAMS[programs.HOME_RUN_DERBY])
        self.assertEqual((program['points'], program['tiers']), (10, [5, 10]))

    def test_all_star_collection_binds_one_edition_and_pays_once(self):
        from dd_exchanges import COLLECTIONS, collection_members
        definition = COLLECTIONS[27456]
        identifier, = collection_members(self.dd, definition)
        state = deepcopy(self.dd.state)
        economy.give_item(state, identifier)
        self.dd.save(state)
        args = dict(collection_id=definition.id, item_ids=str(identifier))
        self.call('collection.advance', **args)
        program = programs.saved_program(self.dd.state, programs.PROGRAMS[programs.ALL_STAR_GAME])
        self.assertEqual((program['points'], program['tiers']), (10, [10]))
        original = self.path.read_bytes()
        self.restart()
        self.call('collection.advance', **args)
        self.assertEqual(self.path.read_bytes(), original)

    def test_quick_check_rewards_and_affordances(self):
        for identifier, stop, name, series, rank, club, no_sell in (
                (programs.FINEST2, 1, 'Shane Baz', '2026 Finest', 99, 'BAL', True),
                (programs.FINEST2, 2, 'Trevor Megill', '2026 Finest', 99, 'MIL', True),
                (programs.SPOOKY, 20, 'Jorge Polanco', 'Spooky', 99, 'MIN', True),
                (programs.FOREVER, 12, 'Craig Kimbrel', 'All-Star', 90, 'CHC', False),
                (programs.FOREVER, 23, 'Bryce Harper', '2nd Half Heroes', 94, 'PHI', False),
                (programs.FOREVER, 30, 'Nolan Ryan', 'Standout', 96, 'TEX', False)):
            with self.subTest(program=identifier, stop=stop):
                view = self.call('program.view', program_id=identifier)
                tier = view.find(f".//reward[@level='{stop}']")
                face = tier.find('item')
                card = self.dd.cards[int(face.get('id'))]
                self.assertEqual((card.imported['name'], card.imported['series'], card.rank,
                                  card.imported['team_short_name']), (name, series, rank, club))
                self.assertEqual((tier.get('no_sell'), face.get('no_sell')), ('1' if no_sell else '-1',) * 2)
                assert_tier_pays_once(self, self.dd, programs.PROGRAMS[identifier], stop)
        finest = self.call('program.view', program_id=programs.FINEST2)
        choice = finest.find(".//reward[@level='11']/item")
        self.assertEqual([self.dd.cards[int(face.get('id'))].imported['name']
                          for face in choice.findall('item_exclusives/item_exclusive')],
                         ['Andy Pages', 'Cristopher Sánchez', 'Mason Miller', 'Cade Smith',
                          'Michael Wacha', 'Max Fried', 'Jacob Latz', 'Dillon Dingler'])
        assert_tier_pays_once(self, self.dd, programs.PROGRAMS[programs.FINEST2], 11)
        wbc = self.call('program.view', program_id=programs.WBC)
        for stop in (17, 19):
            self.assertEqual(wbc.find(f".//reward[@level='{stop}']/item").get('quantity'), '2')
            assert_tier_pays_once(self, self.dd, programs.PROGRAMS[programs.WBC], stop)
        forever = self.call('program.view', program_id=programs.FOREVER)
        for stop in programs.FOREVER_CARDS:
            self.assertEqual(forever.find(f".//reward[@level='{stop}']/item").get('no_sell'), '-1')
            assert_tier_pays_once(self, self.dd, programs.PROGRAMS[programs.FOREVER], stop)
        for stop in (24, 31):
            self.assertEqual(forever.find(f".//reward[@level='{stop}']/item").get('no_sell'), '1')
            assert_tier_pays_once(self, self.dd, programs.PROGRAMS[programs.FOREVER], stop)

    def test_december_cards_keep_their_clubs_as_standins(self):
        finest = programs.PACK_RULES[programs.FINEST_PACKS[1]].rounds[0][1]
        forever = tuple(programs.FOREVER_TRACK[stop - 1][1][0] for stop in (12, 23, 30))
        spooky = programs.SPOOKY_TRACK[19][1][0]
        for reward, club in zip((*programs.FINEST_CARDS[:2], *finest, *forever, spooky),
                                ('BAL', 'MIL', 'LAD', 'PHI', 'SD', 'CLE', 'KC', 'NYY', 'TEX', 'DET',
                                 'CHC', 'PHI', 'TEX', 'MIN'), strict=True):
            with self.subTest(card=reward.value.name):
                self.assertEqual(economy.item_fields(self.dd, reward.value.standin)['team_short_name'], club)

    def test_nested_deluxe_and_multiround_choice_replay(self):
        state = deepcopy(self.dd.state)
        deluxe_id = economy.give_packs(state, programs.DELUXE, no_sell=True)
        uniform_id = economy.give_packs(state, programs.WBC_UNIFORMS, no_sell=True)
        self.dd.save(state)
        for identifier in (deluxe_id, uniform_id):
            handoff = self.call('arena_tutorial.inventory.open_pack', item_id=identifier).find('items')
            self.assertEqual(handoff.get('item_draft_pack_id'), identifier)
        card_id = self.call('inventory.draft_pack_open', item_id=deluxe_id).find('draft/picks_current/item').get('id')
        args = dict(item_draft_pack_id=deluxe_id, current_round=0, item_pick_ids=card_id)
        result = self.call('inventory.draft_pack_submit_picks', **args)
        claimed_pack = result.find('draft/picks_previous/item').get('granted_pack_id')
        self.assertEqual(self.dd.state['packs'][claimed_pack]['product'], int(card_id))
        saved = self.path.read_bytes()
        self.restart()
        self.call('inventory.draft_pack_submit_picks', **args)
        self.assertEqual(self.path.read_bytes(), saved)
        reveal = self.call('inventory.open_pack', item_id=claimed_pack).findall('items/item')
        self.assertEqual(len(reveal), 1)
        self.assertEqual(reveal[0].get('no_sell'), '1')
        saved = self.path.read_bytes()
        self.restart()
        self.call('inventory.open_pack', item_id=claimed_pack)
        self.assertEqual(self.path.read_bytes(), saved)
        next_round = self.call('inventory.draft_pack_open', item_id=uniform_id).find('draft')
        for index in range(2):
            options = next_round.findall('picks_current/item')
            self.assertEqual((len(options), next_round.get('picks_total')), (20, '2'))
            self.assertTrue(all(item.get('type_id') == '7' and item.get('sub_category_id') == '10007'
                                for item in options))
            self.assertEqual(options[0].get('texture_name'), ('UNI_WBC_AUS_HOME', 'UNI_WBC_AUS_AWAY')[index])
            args = dict(item_draft_pack_id=uniform_id, current_round=index,
                        item_pick_ids=','.join(option.get('id') for option in options[:2]))
            next_round = self.call('inventory.draft_pack_submit_picks', **args).find('draft')
            saved = self.path.read_bytes()
            self.restart()
            self.call('inventory.draft_pack_submit_picks', **args)
            self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(len(next_round.findall('picks_previous/item')), 4)
        self.assertNotIn(uniform_id, self.dd.state['packs'])

    def test_toronto_moment_launch_and_tier_replay(self):
        moment = next(m for m in affinity.MOMENTS if m.task.name == 'Flip the Script')
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=moment.id).find(
            'SinglesMissionSet/SinglesMission')
        conditions = json.loads(mission.get('WinningCriteriaDetail'))['stat_conditions']
        self.assertEqual([(row['field'], row['value']) for row in conditions], [('H', 1)])
        actor = conditions[0]['id']
        self.assertIn(actor, self.dd.cards)
        upload = dict(mission_id=moment.id, game_uuid='dd202612-0030-4000-9000-000000000001',
                      game_id=-1, game_state='FINISHED',
                      data=dict(winning_totals=[dict(id=actor, value=1, success=True)], losing_totals=[]))
        with self.assertRaises(economy.DDRequestError):
            self.call('singles_mission.score_post', **upload)
        roster = self.call('singles_mission.view_teams', team_ids=moment.team_id)
        self.assertEqual(roster.find('arena_team').get('id'), str(moment.team_id))
        self.assertEqual(len(roster.findall('arena_players/arena_player')), 26)
        self.call('singles_mission.score_post', **upload)
        saved = programs.saved_program(self.dd.state, moment.program)
        self.assertEqual(saved['points'], 10000)
        self.assertEqual(saved['tiers'], [2500, 5000, 10000])
        contents = self.path.read_bytes()
        self.restart()
        self.call('singles_mission.score_post', **upload)
        self.assertEqual(self.path.read_bytes(), contents)

    def report(self, side, sub_mode, game_uuid, *, cpu_owner=0):
        other = 'away' if side == 'home' else 'home'
        item = self.dd.state['squad']['lineup'][0][0]
        card = self.dd.cards[item]
        program = affinity.TRACKS[card.team]
        record = dict(game_uuid=game_uuid, game_type='ARENA', outcome='FINISHED', scheduled=1,
                      sub_mode=sub_mode, teams={side: TEAM_ID, other: 0},
                      players={side: ol.ACCOUNT_ID, other: cpu_owner},
                      line_score={side: {'1': 1}, other: {'1': 0}},
                      totals={side: dict(hits=15, runs=1, errors=0), other: dict(hits=0, runs=0, errors=0)},
                      card_stats={side: {item: {'hits': 15}, 99999999: {'hits': 500}}})
        return record, program

    def check_replay(self, record, program):
        self.assertEqual(programs.saved_program(self.dd.state, program)['points'], 5000)
        saved = self.path.read_bytes()
        self.restart()
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_cpu_settlement_pays_affinity_once(self):
        record, program = self.report('home', 3, 'dd202612-0031-4000-9000-000000000001')
        self.call('arena_squad.get_loading_screen', home_team_id=TEAM_ID, away_team_id=0)
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
        self.check_replay(record, program)

    def test_conquest_staged_result_pays_affinity_once_after_restart(self):
        record, program = self.report('away', 9, 'dd202612-0031-4000-9000-000000000002')
        challenge = self.call('arena_quests.view_challenges').find('challenges/challenge')
        self.call('arena_quests.update_active', challenge_id=challenge.get('id'))
        self.call('arena_quests.challenge_team_view', terr_id_from=107, terr_id_to=108)
        self.call('game_option.view', game_type='ARENACONQ')
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'awaiting fight')
        self.restart()
        self.call('arena_quests.fight', terr_from=107, terr_id=108, action=1, skill_level=4, uuid=record['game_uuid'])
        self.check_replay(record, program)

    def test_mini_seasons_settlement_pays_affinity_once(self):
        record, program = self.report('home', 6, 'dd202612-0031-4000-9000-000000000003', cpu_owner=21007)
        challenge = self.call('arena_mini_season.view_challenges').find('challenge')
        self.call('arena_mini_season.enter', start_new=1, goal_id=challenge.get('mission_id'))
        self.call('arena_mini_season.start_game', run_id=1)
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
        self.check_replay(record, program)

    def test_multiplayer_tasks_do_not_progress_in_solo(self):
        record, _ = self.report('home', 3, 'dd202612-0031-4000-9000-000000000004')
        record['totals']['home']['hits'] = 50
        self.call('arena_squad.get_loading_screen', home_team_id=TEAM_ID, away_team_id=0)
        self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1)
        self.assertEqual(programs.saved_program(self.dd.state, programs.PROGRAMS[programs.FINEST2])['points'], 10)
        for identifier in (programs.MOONSHOT, programs.FOREVER):
            self.assertEqual(programs.saved_program(self.dd.state, programs.PROGRAMS[identifier]), {})

    def test_v12_card_stats_reconcile_and_drop_malformed_extension(self):
        import struct

        tail = ol.Writer()
        for _ in (0, 1):
            tail.raw(bytes(8)).u8(5).raw(bytes(20)).u8(7).raw(bytes(28)).raw(bytes(4))
        for _ in range(3):
            tail.string('').raw(bytes(12))
        for _ in (0, 1):
            tail.string('').raw(bytes(12))
            for _ in range(3):
                tail.u8(9).raw(bytes(36))
            tail.u32(0).raw(bytes(24)).u32(0).u32(0).u32(0).string('').raw(bytes(20)).u32(0)
        tail.raw(bytes(49)).string('').string('')
        for team, item, count, runs in ((TEAM_ID, 123, 2, 1), (0, 456, 0, 0)):
            tail.u32(1).raw(struct.pack('<iiQi', item, -1, team, item)).raw(bytes(36)).string('')
            batting = [0] * 46
            batting[5], batting[8], batting[13] = count, runs, count
            tail.raw(struct.pack('<17h29B', *batting)).raw(bytes(66)).string('')
        data = fixture() + bytes(tail.b)
        report = ol.decode_cpu_report(data)
        self.assertEqual(report['card_stats']['home'][123]['hits'], 2)
        self.assertNotIn('wins', report['card_stats']['home'][123])
        self.assertEqual(report['trailing_bytes'], len(tail.b))
        self.assertEqual(ol.decode_cpu_report(data[:-1])['card_stats'], {})


class ProgramLoopbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_exchange_and_starter_tier_share_a_replayable_tls_receipt(self):
        import asyncio
        import ssl

        from dd_exchanges import STARTER_EXCHANGE
        from dd_progression import STARTER

        catalogue = load_catalogue(ol.ROSTER_SOURCE)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile.json'
            dd = DiamondDynasty(path, catalogue)
            dd.reply('arena_team.create', {'name': 'Step 9'})
            base = dd.base_owned(dd.state)
            cards = [card.item for card in dd.cards.values()
                     if card.item not in base and card.rank <= 60 and not card.imported][:3]
            state = deepcopy(dd.state)
            for card in cards:
                economy.give_item(state, card)
            dd.save(state)
            arguments = dict(mission_id=STARTER_EXCHANGE, item_ids=','.join(map(str, cards)), item_qtys='1,1,1')
            logs = []
            trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
            saved = None
            for _ in range(2):
                profile = DiamondDynasty(path, catalogue)
                server = await ol.start_binary(logs.append, port=0, dd=profile)
                async with server:
                    port = server.sockets[0].getsockname()[1]
                    reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=trust)
                    buffer = bytearray()
                    requests = (
                        ('program.list_filtered', {'program_group_id': programs.THEMED}),
                        ('mission.view_exchange', {'mission_id': STARTER_EXCHANGE}),
                        ('mission.advance', arguments),
                        ('program.view', {'program_id': STARTER}),
                    )
                    try:
                        for seq, (name, params) in enumerate(requests, 1):
                            body = ol.Writer().u32(seq).string(name).string(json.dumps(params))
                            writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                            await writer.drain()
                            message, answer = await asyncio.wait_for(ol.read_frame(reader, buffer), 2)
                            self.assertEqual(message, ol.IDS['olServiceResponse'])
                            reply = ol.Reader(answer)
                            self.assertEqual((reply.u32(), reply.string()), (seq, name))
                            document = ET.fromstring(reply.string())
                            self.assertEqual(document.findtext('status/id'), '0')
                            result = document.find('response')
                            if name == 'mission.advance':
                                self.assertEqual(result.find('advancement_results').get('exchange_points'), '300')
                            elif name == 'program.view':
                                track = result.find('program')
                                self.assertEqual(track.get('tickets_earned'), '5')
                                self.assertEqual(track.get('xp_earned_apao34n_'), '5')
                                self.assertEqual(track.get('reward_unlocks_aaaa0aaa_yvx'), '3')
                                self.assertEqual(track.find('rewards/reward/item').get('id'), '542001')
                                self.assertEqual(track.find('rewards/reward/extras/extra').get('type_index'), '1')
                                self.assertEqual(len(track.findall("rewards/reward[@is_claimed='1']")), 3)
                    finally:
                        writer.close()
                        await writer.wait_closed()
                current = path.read_bytes()
                if saved is not None:
                    self.assertEqual(current, saved)
                saved = current
            self.assertEqual(economy.wallet(profile.state), 5200)
            self.assertEqual(sum('olServiceRequest mission.advance' in line for line in logs), 2)
