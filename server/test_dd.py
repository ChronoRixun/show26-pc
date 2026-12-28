import tempfile
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

from dd import DDRequestError, DiamondDynasty, ids, load_catalogue, load_clubs, load_players, read_unlock_setting
from dd_economy import GOLD_STARTER, STARTING_STUBS, give_item
from olserver import ROSTER_SOURCE


class DiamondDynastyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'state.json'
        self.dd = DiamondDynasty(self.path, self.catalogue)

    def request(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def create(self):
        return self.request('arena_team.create', name='Loopback', location='Local', abbreviation='LOC')

    def test_the_tutorial_stays_finished_after_every_team_answer(self):
        self.create()
        tasks = self.request('arena_tutorial.get_user_progress').find('dd_tutorial_tasks')
        # The game compares the step with the number of tasks. If they differ, Open Packs works the way of the
        # tutorial, and there a choice pack freezes the game. Every team answer sets the step again.
        self.assertEqual(int(tasks.get('current_step')), len(tasks))
        self.assertEqual(self.request('arena_team.view').find('arena_team').get('onramp_step'), tasks.get('current_step'))

    def test_read_only_dd_keeps_state_writes_in_memory(self):
        self.create()
        before = self.path.read_bytes()
        loaded = DiamondDynasty(self.path, self.catalogue, read_only=True)
        loaded.save(dict(loaded.state, solo_stubs=123))
        self.assertEqual(loaded.state['solo_stubs'], 123)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def lineup(self):
        return self.request('arena_squad.view_lineup').find('arena_lineups')

    def test_team_and_legal_squad_persist(self):
        self.assertEqual(self.request('arena_team.check_arena_state').get('has_team'), '0')
        self.assertEqual(self.create().find('arena_team').get('id'), '10001')
        uniform = self.request('arena_team.update_uniform', home_uniform_id=10001,
                               away_uniform_id=-1, uniform_cap_home=[1, 2, 3]).find('uniforms')
        self.assertEqual(uniform.get('home_uniform_id'), '10001')
        lineup = self.lineup()
        self.assertEqual([len(lineup.findall(f'{group}/position')) for group in
                          ('lineup', 'bench', 'starters', 'relief')], [9, 4, 5, 8])
        before = [row.get('id') for row in lineup.findall('lineup/position')]
        self.assertEqual(len({row.get('roster_player_id') for row in lineup.findall('*/position')}), 26)
        self.request('arena_squad.swap_player', type1='lineup', type2='lineup', slot_from='0', slot_to='1')
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.create()
        after = [row.get('id') for row in self.lineup().findall('lineup/position')]
        self.assertEqual(after, before[1::-1] + before[2:])

    def test_active_roster_includes_position_players(self):
        self.create()
        players = self.request('arena_team.view').find('arena_players')
        roster = players.findall('arena_player')
        self.assertEqual(len(roster), 26)
        # The explicit profile reader returns before assigning the primary position
        # if any of its mandatory biographical fields are missing.
        required = {
            'first_name_id', 'last_name_id', 'age', 'throw_hand', 'bat_hand', 'weight',
            'height', 'jersey_number', 'original_jersey_number', 'ethnicity', 'position',
            'role', 'player_icon', 'has_actionshot', 'birthplace', 'anim_walkup',
            'anim_take_pitch_strike', 'anim_practice_swing', 'anim_stride', 'anim_take_pitch',
            'anim_miss', 'anim_follow_through', 'anim_batting_style', 'anim_home_run_celeb',
            'anim_pitching_style', 'anim_homerun_left', 'anim_homerun_right', 'years_pro',
            'mlb_service_years', 'mlb_service_days', 'i_am_legend',
            *(f'secondary_pos_{pos}' for pos in 'sp rp cp c 1b 2b 3b ss lf cf rf'.split()),
        }
        self.assertTrue(all(required <= row.attrib.keys() for row in roster))
        raleigh = self.dd.cards[self.dd.reward].game_fields()
        self.assertEqual((raleigh['weight'], raleigh['jersey_number'], raleigh['position']), (235, 29, 1))
        attrs = dict(zip(players.get('attribute_names').split('|'),
                         raleigh['player_attributes'].split('|'), strict=True))
        self.assertEqual((attrs['ovr'], attrs['CONTACT_LEFT'], attrs['PITCH_TYPE_0']), ('98', '82', '0'))
        self.assertEqual(len(attrs['hit_zones'].split(',')), 3)
        hitters = [row for row in roster if row.get('position') != '0']
        self.assertEqual(len(hitters), 13)
        self.assertTrue(all(row.get('pitching_role') == '0' and row.get('pitching_position') == '0'
                            and row.get('is_active') == 'true' for row in hitters))
        designated = next(row for row in hitters if row.get('rwdh_pos') == '9')
        self.assertGreaterEqual(int(designated.get('position')), 1)
        self.assertLess(int(designated.get('position')), 9)

    def test_unlock_all_cards_is_a_reversible_play_overlay(self):
        self.create()
        before = self.path.read_bytes()
        team = self.dd.state['squad']['lineup']
        slot = team[0][1]
        self.assertLess(slot, 9)
        active_squad_ids = set(ids(self.dd.state['squad']))
        earned = self.dd.owned(self.dd.state)
        active_players = {self.dd.cards[item].player_id for item in earned}
        loan = next(c for c in self.dd.cards.values()
                    if c.position == slot and c.player_id not in active_players)
        setting = self.path.with_name('unlock-all-cards.json')
        for enabled in (True, False, True):
            setting.write_text('{"unlock_all_cards":' + str(enabled).lower() + '}', encoding='utf-8')
            self.dd = DiamondDynasty(self.path, self.catalogue, unlock_setting=setting)
            self.assertEqual(self.dd.owned(self.dd.state), earned)
            options = self.request('arena_squad.filter_inventory', filt_pos=slot)
            pages = int(options.find('page_stats').get('max_page'))
            picker_ids = {int(row.get('id')) for row in options.findall('arena_cards/arena_card')}
            if enabled:
                self.assertGreater(pages, 1)
                self.assertEqual(len(picker_ids), 7)
                for page in range(1, pages):
                    more = self.request('arena_squad.filter_inventory', filt_pos=slot, page=page)
                    rows = {int(row.get('id')) for row in more.findall('arena_cards/arena_card')}
                    self.assertTrue(picker_ids.isdisjoint(rows))
                    picker_ids.update(rows)
                self.assertEqual(picker_ids, {c.item for c in self.dd.cards.values()
                                            if c.position == slot and c.item not in active_squad_ids})
            self.assertEqual(loan.item in picker_ids, enabled)
            view = self.request('inventory.search_collection', filter_series='All Series')
            self.assertEqual(int(view.find('items').get('total')),
                             len(self.dd.cards) if enabled else len(earned))
            detail = self.request('inventory.view_item', item_id=loan.item).find('player')
            self.assertEqual(detail.get('quantity'), '1' if enabled else '0')
            self.assertEqual(detail.get('no_sell'), '1' if enabled else '0')
            self.assertEqual(self.path.read_bytes(), before)
        self.request('arena_squad.assign_player', type='lineup', slot=0, item_mlb_player_id=loan.item)
        self.assertEqual(int(self.lineup().find('lineup/position').get('id')), loan.item)
        self.assertEqual(self.dd.state['squad']['lineup'], team)
        self.assertEqual(self.path.read_bytes(), before)
        setting.write_text('{"unlock_all_cards":false}', encoding='utf-8')
        self.dd = DiamondDynasty(self.path, self.catalogue, unlock_setting=setting)
        self.assertEqual(int(self.lineup().find('lineup/position').get('id')), team[0][0])

    def test_unlock_setting_requires_one_boolean_and_is_read_once(self):
        setting = self.path.with_name('unlock-all-cards.json')
        self.assertFalse(read_unlock_setting(setting))
        for value in ('{"unlock_all_cards":"true"}', '{"unlock_all_cards":1}',
                      '{"unlock_all_cards":false,"unlock_all_cards":true}', 'null', '{'):
            setting.write_text(value, encoding='utf-8')
            self.assertFalse(read_unlock_setting(setting), value)
        setting.write_text('{"unlock_all_cards":true}', encoding='utf-8')
        self.dd = DiamondDynasty(self.path, self.catalogue, unlock_setting=setting)
        setting.write_text('{"unlock_all_cards":false}', encoding='utf-8')
        self.assertTrue(self.dd.unlock_all_cards)
        self.assertFalse(DiamondDynasty(self.path, self.catalogue, unlock_setting=setting).unlock_all_cards)

    def picker(self, pos):
        """All pages of the lineup picker, as the game asks for them."""
        pages, page, last = [], 0, 1
        while page < last:
            response = self.request('arena_squad.filter_inventory', filt_pos=pos, page=page)
            stats, cards = response.find('page_stats'), response.find('arena_cards')
            rows = [int(row.get('id')) for row in cards.findall('arena_card')]
            last = int(stats.get('max_page'))
            self.assertEqual((stats.get('cur_page'), stats.get('per_page'), cards.get('count')), (str(page + 1), '7', str(len(rows))))
            self.assertEqual(cards.get('total'), stats.get('total'))
            pages.append(rows)
            page += 1
        self.assertEqual(int(stats.get('total')), sum(map(len, pages)))
        return pages

    def test_picker_reaches_every_owned_card(self):
        self.create()
        for owned in (0, 40, 600):
            state = deepcopy(self.dd.state)
            for item in sorted(self.dd.cards)[:owned]:
                give_item(state, item)
            self.dd.save(state)
            before = self.path.read_bytes()
            free = self.dd.owned(self.dd.state) - set(ids(self.dd.state['squad']))
            for pos in range(10):
                with self.subTest(owned=owned, pos=pos):
                    fits = {item for item in free if self.dd.cards[item].position == pos
                            or pos == 9 and self.dd.cards[item].position > 0}
                    pages = self.picker(pos)
                    self.assertTrue(all(len(rows) == 7 for rows in pages[:-1]))
                    self.assertTrue(len(pages[-1]) <= 7 and (pages[-1] or len(pages) == 1))
                    shown = [item for rows in pages for item in rows]
                    self.assertEqual((len(shown), set(shown)), (len(fits), fits))
                    ranks = [self.dd.cards[item].rank for item in shown]
                    self.assertEqual(ranks, sorted(ranks, reverse=True))
            self.assertEqual(self.path.read_bytes(), before)

    def test_picker_page_edges(self):
        self.create()
        free = [item for item in sorted(self.dd.cards) if self.dd.cards[item].position == 6
                and item not in self.dd.owned(self.dd.state)]
        have = sum(map(len, self.picker(6)))
        for total in (7, 8, 14, 15):
            state = deepcopy(self.dd.state)
            while have < total:
                give_item(state, free.pop())
                have += 1
            self.dd.save(state)
            self.assertEqual([len(rows) for rows in self.picker(6)], [7] * (total // 7) + [total % 7] * (total % 7 > 0))
        # A page that no longer exists, for example after a swap, shows the last one.
        for page in (99, -1):
            view = self.request('arena_squad.filter_inventory', filt_pos=6, page=page)
            self.assertEqual(view.find('page_stats').get('cur_page'), '3' if page == 99 else '1')

    def test_a_card_from_the_second_page_goes_into_the_lineup(self):
        self.create()
        state = deepcopy(self.dd.state)
        taken = {self.dd.cards[item].player_id for item in ids(state['squad'])}
        for card in [card for card in self.dd.cards.values() if card.position == 6 and card.player_id not in taken][:20]:
            give_item(state, card.item)
        self.dd.save(state)
        slot = next(index for index, (_, pos) in enumerate(self.dd.state['squad']['lineup']) if pos == 6)
        chosen = self.picker(6)[1][3]
        self.request('arena_squad.assign_player', type='lineup', slot=slot, item_mlb_player_id=chosen)
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.assertEqual(self.dd.state['squad']['lineup'][slot], [chosen, 6])

    def test_picker_offers_starters_and_relievers_where_they_may_go(self):
        self.create()
        state = deepcopy(self.dd.state)
        for item in sorted(item for item, card in self.dd.cards.items() if card.position == 0)[:60]:
            give_item(state, item)
        self.dd.save(state)
        squad = self.dd.state['squad']
        taken = {self.dd.cards[item].player_id for item in ids(squad)}
        free = {item for item in self.dd.owned(self.dd.state) - set(ids(squad)) if self.dd.cards[item].position == 0}
        for role, group in ((0, 'starters'), (1, 'relief')):
            shown, page, pages = [], 0, 1
            while page < pages:
                view = self.request('arena_squad.filter_inventory', filt_pos=0, filt_role=role, filt_type=0, page=page)
                shown += [int(row.get('id')) for row in view.findall('arena_cards/arena_card')]
                page, pages = page + 1, int(view.find('page_stats').get('max_page'))
            self.assertEqual(set(shown), {item for item in free if self.dd.cards[item].starter == (role == 0)})
            self.assertGreater(len(shown), 7)
            chosen = next(item for item in shown if self.dd.cards[item].player_id not in taken)
            self.request('arena_squad.assign_player', type=group, slot=0, item_mlb_player_id=chosen)
            self.assertEqual(self.dd.state['squad'][group][0], chosen)
        both = self.request('arena_squad.filter_inventory', filt_pos=0, filt_role=-1)
        self.assertEqual(int(both.find('page_stats').get('total')), len(free))

    def test_season_squad_edits_and_picker_exclude_ephemeral_loans(self):
        self.dd = DiamondDynasty(self.path, self.catalogue, unlock_all_cards=True)
        self.create()
        before = self.path.read_bytes()
        squad = self.dd.state['squad']
        positions = squad['lineup']
        position = positions[0][1]
        owned = self.dd.owned(self.dd.state)
        loan = next(card.item for card in self.dd.cards.values()
                    if card.position == position and card.item not in owned)
        response = ET.Element('response')
        self.dd.inventory(response, {'filt_pos': position}, squad_override=squad)
        self.assertNotIn(str(loan), [row.get('id') for row in response.findall('arena_cards/arena_card')])
        with self.assertRaises(DDRequestError):
            self.dd.edit('arena_squad.assign_player',
                         {'type': 'lineup', 'slot': 0, 'item_mlb_player_id': loan}, squad_override=squad)
        edited = self.dd.edit('arena_squad.swap_position', {'slot_from': 0, 'slot_to': 1}, squad_override=squad)
        self.assertEqual(edited['lineup'], positions[1::-1] + positions[2:])
        self.assertIsNone(self.dd.unlocked_squad)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cpu_setup_uses_local_club_roster(self):
        players = load_players(ROSTER_SOURCE)
        self.dd.clubs = load_clubs(ROSTER_SOURCE, players)
        self.create()
        levels = self.request('arena_team.view_cpu_teams').findall('vscpu_value/skill_level')
        self.assertEqual([level.get('name') for level in levels],
                         ['Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend', 'G.O.A.T.'])
        keys = ('common', 'bronze', 'silver', 'gold', 'diamond')
        self.assertEqual([tuple(level.find('team').get(key) for key in keys) for level in levels], [
            ('40.00', '37.99', '20.32', '1.48', '0.21'),
            ('20.00', '57.99', '20.32', '1.48', '0.21'),
            ('10.00', '55.75', '31.97', '1.96', '0.32'),
            ('0.00', '52.85', '35.79', '11.02', '0.34'),
            ('0.00', '42.85', '45.61', '11.18', '0.36'),
            ('0.00', '0.00', '88.90', '9.10', '2.00'),
        ])
        self.assertEqual([int(row.get('team_id')) for row in levels[0].findall('team')], list(range(30)))
        reply = self.request('arena_team.view_by_team', team_id=0)
        self.assertEqual(reply.find('arena_team').get('name'), 'Orioles')
        roster = reply.findall('arena_players/arena_player')
        self.assertEqual(len({row.get('roster_player_id') for row in roster}), 26)
        self.assertEqual(sum(row.get('position') != '0' for row in roster), 13)
        options = self.request('game_option.view', game_type='ARENA').find('game_options')
        self.assertEqual(options.get('innings'), '1')
        game = self.request('game_player.create_game_and_join_server_cpu', team_id_away=0,
                            team_id_home=10001).find('game')
        self.assertEqual(game.get('id'), '1')

    def test_cpu_loading_screen_projects_both_matchup_rosters(self):
        self.dd.clubs = load_clubs(ROSTER_SOURCE, load_players(ROSTER_SOURCE))
        self.request('arena_team.create', name='Loopback', location='Local', abbreviation='LOC',
                     primary_hue=42, audio_comm_name=17)
        self.request('arena_squad.swap_position', slot_from=0, slot_to=1)
        team_id, club = 10001, 1
        player_view = self.request('arena_team.view')
        cpu_view = self.request('arena_team.view_by_team', team_id=club)
        for view in (player_view, cpu_view):
            team = view.find('arena_team')
            for key in ('wins', 'losses', 'rating', 'rating_coop', 'draft_state', 'logo_version',
                        'is_logo_approved', 'audio_comm_location', 'audio_comm_name',
                        'primary_hue', 'primary_saturation', 'primary_brightness',
                        'secondary_hue', 'secondary_saturation', 'secondary_brightness',
                        'tertiary_hue', 'tertiary_saturation', 'tertiary_brightness'):
                self.assertIn(key, team.attrib)
        self.assertEqual(player_view.find('arena_team').get('primary_hue'), '42')
        self.assertEqual(player_view.find('arena_team').get('audio_comm_name'), '17')
        rows = {
            side: [(row.get('roster_player_id'), row.get('rank'), row.get('last_name'))
                   for row in view.findall('arena_players/arena_player')]
            for side, view in ((team_id, player_view), (club, cpu_view))
        }
        for home, away in ((team_id, club), (club, team_id)):
            with self.subTest(home=home):
                reply = self.request('arena_squad.get_loading_screen', home_team_id=home, away_team_id=away)
                players = reply.findall('cards/player')
                self.assertEqual(len(players), 52)
                self.assertEqual([(p.get('roster_player_id'), p.get('rank'), p.get('last_name'))
                                  for p in players], rows[home] + rows[away])
                self.assertEqual(self.dd.state['cpu_setup'], {'home': home, 'away': away})
                self.assertEqual(self.dd.state['cpu_setup_cards'], ids(self.dd.active_squad()))

    def test_starter_pack_receipt_and_assignment(self):
        self.create()
        pack = next(row for row in self.request('inventory.view_packs').findall('items/item')
                    if row.get('name') == 'DD Starter Pack')
        item = int(pack.get('item_id'))
        before = self.path.read_bytes()
        with self.assertRaises(DDRequestError):
            self.request('arena_squad.assign_player', type='starters', slot=0, item_mlb_player_id=GOLD_STARTER)
        self.assertEqual(self.path.read_bytes(), before)
        first = self.request('inventory.open_pack', item_id=item).find('items/item')
        opened = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        repeat = self.request('inventory.open_pack', item_id=item).find('items/item')
        self.assertEqual(self.path.read_bytes(), opened)
        self.assertEqual(first.attrib, repeat.attrib)
        self.assertEqual(first.get('quantity'), '1')
        remaining = self.request('inventory.view_packs').findall('items/item')
        self.assertEqual([row.get('name') for row in remaining], ['The Show Pack'])
        self.request('arena_squad.assign_player', type='starters', slot=0, item_mlb_player_id=first.get('id'))
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.assertEqual(self.lineup().find('starters/position').get('id'), first.get('id'))

    def test_starter_collection_survives_reconnect_and_pays_once(self):
        self.create()
        group = self.request('collection.view_groups').find('collection_groups/collection_group')
        tile = self.request('collection.view_collections', collection_group_id=group.get('id')).find(
            'collections/collection')
        collection_id = tile.get('id')
        detail = self.request('collection.view', collection_id=collection_id).find('collection')
        ids = [row.get('id') for row in detail.findall('items/item')]
        self.assertEqual(len(ids), 3)
        self.assertEqual(detail.get('complete'), '0')
        self.assertEqual([row.get('is_collectable') for row in detail.findall('items/item')], ['1'] * 3)
        self.assertEqual(len(self.request('collection.view_collect_all', collection_id=collection_id)
                             .findall('items/available/item')), 3)
        before = self.path.read_bytes()
        with self.assertRaises(DDRequestError):
            self.request('collection.advance', collection_id=collection_id, item_ids=f'{ids[0]},999')
        self.assertEqual(self.path.read_bytes(), before)
        self.request('collection.advance', collection_id=collection_id, item_ids=ids[0])
        self.assertEqual(int(self.request('universal_profile.view_currency').find('wallet').get('currency')),
                         STARTING_STUBS)
        self.dd = DiamondDynasty(self.path, self.catalogue)
        claimed = self.request('collection.advance', collection_id=collection_id, item_ids=','.join(ids))
        self.assertEqual(claimed.find('collection').get('complete'), '1')
        self.assertEqual(claimed.find('collection/rewards/reward').get('has_collected'), 'true')
        self.assertEqual(int(self.request('universal_profile.view_currency').find('wallet').get('currency')),
                         STARTING_STUBS + 100)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        retry = self.request('collection.advance', collection_id=collection_id, item_ids=','.join(ids))
        self.assertEqual(retry.find('collection').get('is_complete'), 'true')
        self.assertEqual(self.path.read_bytes(), saved)


if __name__ == '__main__':
    unittest.main()
