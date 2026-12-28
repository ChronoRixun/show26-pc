import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_economy as economy
import dd_exchanges as exchange
from dd import DiamondDynasty, load_catalogue
from olserver import ROSTER_SOURCE


class CollectionAndExchangeTest(unittest.TestCase):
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

    def restart(self):
        self.dd = DiamondDynasty(self.path, self.catalogue)

    def test_inventory_pack_faces(self):
        for product in (economy.SILVER, economy.GOLD, exchange.BRONZE, exchange.SILVER, exchange.GOLD,
                        exchange.LIVE91):
            economy.give_packs(self.dd.state, product)
        packs = self.call('inventory.view_packs').findall('items/item')
        self.assertEqual({row.get('name'): row.get('texture_name') for row in packs}, {
            'The Show Pack': 'PACK_THESHOW',
            'DD Starter Pack': 'PACK_DD_INTROGOLDPITCHER',
            'Silver Topper': 'PACK_TOPPERS_SILVER',
            'Gold Topper': 'PACK_TOPPERS_GOLD',
            'Bronze Exchange Pack': 'PACK_EXCHANGE_BRONZE',
            'Silver Exchange Pack': 'PACK_EXCHANGE_SILVER',
            'Gold Exchange Pack': 'PACK_EXCHANGE_GOLD',
            '91+ Live Series Pack': 'PACK_LIVE_DIAMOND_91',
        })

    def test_exchange_reward_faces(self):
        group = self.call('mission.view_group', mission_group_id=exchange.PLAYERS)
        for mission, tier in ((721010, 'GOLD'), (721011, 'SILVER'), (721012, 'BRONZE')):
            face = group.find(f"missions/mission[@id='{mission}']/reward/item")
            self.assertEqual(face.get('texture_name'), 'PACK_EXCHANGE_' + tier)

    def test_winning_vouchers_pack_face(self):
        view = self.call('collection.view', collection_id=27402)
        face = view.find("collection/rewards/reward[@qty_required='2']/item")
        self.assertEqual(face.get('texture_name'), 'PACK_LIVE_DIAMOND_91')

    def test_all_saved_collection_and_subcollection_ids_are_unique(self):
        from dd import STARTER_COLLECTION_ID, STARTER_GROUP_ID
        from dd_exchanges import BASE_COLLECTIONS, COLLECTION_GROUPS, COLLECTIONS, PROGRAM_COLLECTIONS

        ids = [STARTER_COLLECTION_ID, STARTER_GROUP_ID, *(row[0] for row in COLLECTION_GROUPS),
               *(entry.id for entry in (*BASE_COLLECTIONS, *PROGRAM_COLLECTIONS))]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([COLLECTIONS[i].name for i in range(27320, 27323)],
                         ['Spooky J.R. Richard Variant', 'Spooky Andrew Miller Variant', 'Spooky Brian Roberts Variant'])

    def test_group_list_live_series_tree_and_recorded_braves_thresholds(self):
        groups = self.call('collection.view_groups').findall('collection_groups/collection_group')
        self.assertEqual(len(groups), 19)  # Includes the existing local Starter Infield group.
        by_id = {group.get('id'): group for group in groups}
        self.assertEqual(by_id['27011'].get('texture_name'), 'COLLECT_SERIES_CABRERA_BKG')
        self.assertEqual(by_id['27003'].find('featured_items/featured_item').get('texture_name_lg'),
                         'ICON_GOAT_DIAMOND_LG')
        live = self.call('collection.view_live_series')
        self.assertEqual(len(live.findall('live_series/league/division/team')), 30)
        tiles = self.call('collection.view_collections', collection_group_id=exchange.LIVE_GROUP)
        self.assertEqual(len(tiles.findall('collections/collection')), 39)
        braves = self.call('collection.view', collection_id=27215).find('collection')
        self.assertEqual(len(braves.findall('items/item')), 40)
        self.assertEqual([int(row.get('qty_required')) for row in braves.findall('rewards/reward')],
                         [40, 30, 20, 10])

    def test_arena_enter_primes_collection_groups_and_their_native_counts(self):
        before = self.path.read_bytes()
        enter = self.call('arena.enter')
        groups = enter.find('collection_groups')
        self.assertIsNotNone(groups)
        refresh = self.call('collection.view_groups').find('collection_groups')
        self.assertEqual(ET.tostring(groups), ET.tostring(refresh))
        starter = groups.find('collection_group')
        self.assertEqual((starter.get('num_complete_collections'), starter.get('total_collections')),
                         ('0', '1'))
        self.assertEqual((starter.get('progress_current'), starter.get('progress_max')), ('0', '3'))
        live = groups.find(f'collection_group[@id="{exchange.LIVE_GROUP}"]')
        self.assertEqual((live.get('num_complete_collections'), live.get('total_collections')),
                         ('0', '39'))
        self.assertEqual((live.get('texture_name'), live.get('progress_max')), ('COLLECT_LIVESERIES', '1200'))
        self.assertEqual(self.path.read_bytes(), before)

    def test_bulk_collection_pays_every_crossed_tier_once(self):
        definition = exchange.COLLECTIONS[27215]
        members = exchange.collection_members(self.dd, definition)
        state = dict(self.dd.state)
        for item in members[:20]:
            economy.give_item(state, item)
        self.dd.save(state)
        values = ','.join(map(str, members[:20]))
        result = self.call('collection.advance', collection_id=definition.id, item_ids=values).find('collection')
        self.assertEqual(result.find('rewards').get('progress_current'), '20')
        self.assertEqual(len(result.findall("rewards/reward[@has_collected='true']")), 2)
        self.assertEqual(economy.wallet(self.dd.state), 5300)
        self.assertEqual(len(exchange.locked_ids(self.dd, self.dd.state)), 20)
        self.assertTrue(set(members[:20]) <= self.dd.owned(self.dd.state))
        saved = self.path.read_bytes()
        self.restart()
        self.call('collection.advance', collection_id=definition.id, item_ids=values)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_exchange_removes_cards_and_credits_points_once_after_restart(self):
        self.assertEqual([exchange.value(ovr) for ovr in range(51, 65)], [100]*10+[106, 128, 156, 191])
        options = self.call('mission.view_groups', mission_group_category='exchange')
        self.assertEqual(len(options.findall('mission_groups/mission_group')), 3)
        rule = exchange.EXCHANGES[exchange.COMMON]
        base = self.dd.base_owned(self.dd.state)
        inventory = [card.item for card in self.dd.cards.values()
                     if card.rank <= 60 and not card.imported and card.item not in base][:23]
        self.assertEqual(len(inventory), 23)
        state = dict(self.dd.state)
        for item in inventory:
            economy.give_item(state, item)
        self.dd.save(state)
        feed = self.call('mission.view_exchange', mission_id=rule.id).find('feed')
        self.assertEqual((feed.get('page'), feed.get('total_pages')), ('1', '3'))
        self.assertEqual(feed.find('mission').get('max_progress'), '2250')
        self.assertEqual(len(feed.findall('items/item[@feed_value="100"]')), 8)
        ids = ','.join(map(str, inventory))
        args = dict(mission_id=rule.id, item_ids=ids, item_qtys=','.join('1' for _ in inventory))
        before = self.path.read_bytes()
        with self.assertRaises(economy.DDRequestError):
            self.call('mission.advance', mission_id=rule.id, item_ids=inventory[0], item_qtys='1')
        self.assertEqual(self.path.read_bytes(), before)
        receipt = self.call('mission.advance', **args).find('advancement_results')
        self.assertEqual(receipt.get('exchange_points'), '2300')
        self.assertFalse(set(inventory) & self.dd.owned(self.dd.state))
        self.assertEqual(self.dd.state['dd_exchanges']['points'][str(rule.id)], 2300)
        self.assertEqual(sum(p['product'] == exchange.BRONZE for p in self.dd.state['packs'].values()), 1)
        self.assertEqual(self.dd.state['progression']['stars'], 5)
        saved = self.path.read_bytes()
        self.restart()
        self.call('mission.view_exchange', mission_id=rule.id)
        reverse = dict(args, item_ids=','.join(map(str, reversed(inventory))))
        replay = self.call('mission.advance', **reverse).find('advancement_results')
        self.assertEqual(replay.attrib, receipt.attrib)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_a_card_of_a_newer_version_is_left_out_told_once_and_never_lost(self):
        """Nothing this version does with the progress may sell, spend, double or drop a card it does not know."""
        import contextlib
        import io
        import json

        unknown = 539099999
        state = dict(self.dd.state)
        for no_sell in (False, True):
            economy.give_item(state, unknown, no_sell=no_sell)
        base = self.dd.base_owned(state)
        spare = [card.item for card in self.dd.cards.values() if card.rank <= 60 and not card.imported and card.item not in base][:23]
        for item in spare:
            economy.give_item(state, item)
        self.dd.save(state)
        self.restart()

        def kept():
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            self.assertEqual((saved['owned_items'].get(str(unknown)), saved['no_sell_items'].get(str(unknown))), (2, 1))

        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            for _ in range(2):
                shown = {row.get('id') for row in self.call('inventory.view').iter('item')}
        self.assertIn(str(spare[0]), shown)
        self.assertNotIn(str(unknown), shown)
        self.assertEqual(log.getvalue().count(f'item {unknown} is not known here'), 1)
        for rule in exchange.EXCHANGES.values():
            self.assertNotIn(unknown, exchange.eligible(self.dd, self.dd.state, rule))
            with self.assertRaises(economy.DDRequestError):
                self.call('mission.advance', mission_id=rule.id, item_ids=unknown, item_qtys='1')
        with self.assertRaises((economy.DDRequestError, ValueError, KeyError)):
            self.call('arena_squad.assign_player', type='lineup', slot=0, item_mlb_player_id=unknown)
        kept()
        self.call('mission.view_exchange', mission_id=exchange.COMMON)
        self.call('mission.advance', mission_id=exchange.COMMON, item_ids=','.join(map(str, spare)), item_qtys=','.join('1' for _ in spare))
        kept()
        self.call('inventory.open_pack', item_id=next(iter(self.dd.state['packs'])))
        kept()
        self.restart()
        for route in ('inventory.view_packs', 'arena_squad.view_lineup', 'arena_squad.view_inventory', 'collection.view_groups'):
            self.call(route)
        kept()

    def test_last_collected_copy_is_protected_but_spare_remains_available(self):
        rule = exchange.EXCHANGES[exchange.STARTER_EXCHANGE]
        definition = exchange.COLLECTIONS[27251]
        base = self.dd.base_owned(self.dd.state)
        item = next(item for item in exchange.collection_members(self.dd, definition) if item not in base)
        state = dict(self.dd.state)
        economy.give_item(state, item)
        self.dd.save(state)
        self.call('collection.advance', collection_id=definition.id, item_ids=item)
        self.assertNotIn(item, exchange.eligible(self.dd, self.dd.state, rule))
        state = dict(self.dd.state)
        economy.give_item(state, item)
        self.dd.save(state)
        self.assertEqual(exchange.eligible(self.dd, self.dd.state, rule)[item][0], 1)
