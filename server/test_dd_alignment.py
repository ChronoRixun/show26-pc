import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
from dataclasses import replace
from unittest.mock import patch

from dd import DDRequestError, DiamondDynasty, load_catalogue
from dd_economy import DD_STARTER, NOW_LATER, PACKS, SHOW_ODDS, draw_range, rarity
from dd_progression import advance
from olserver import ROSTER_SOURCE


class StarterContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'profile.json'
        self.dd = DiamondDynasty(self.path, self.catalogue)

    def call(self, route, **params):
        payload = self.dd.reply(route, params)
        self.assertIsNotNone(payload, route)
        return ET.fromstring(payload)

    def create(self):
        self.call('arena_team.create', name='Rookies')

    def test_starting_wallet_and_lineup(self):
        self.create()
        wallet = self.call('universal_profile.view_currency').find('wallet')
        self.assertEqual(wallet.get('currency'), '5000')
        squad = self.call('arena_squad.view_lineup').find('arena_lineups')
        self.assertEqual(squad.find('stats').get('ovr'), '67')
        hitters = squad.findall('lineup/position')
        self.assertAlmostEqual(sum(int(card.get('rank')) for card in hitters) / 9, 68.7, delta=0.2)
        best = max(hitters, key=lambda card: int(card.get('rank')))
        self.assertEqual((best.get('name'), best.get('display_new_position'), best.get('rank')),
                         ('Lourdes Gurriel Jr.', 'LF', '75'))
        ranks = [int(card.get('rank')) for card in squad.findall('*/position')]
        self.assertEqual(len(ranks), 26)
        self.assertTrue(all(59 <= rank <= 75 for rank in ranks))
        before = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.create()
        self.assertEqual(self.path.read_bytes(), before)

    def test_new_pack_rows_and_gold_starter_receipt(self):
        self.create()
        packs = self.call('inventory.view_packs').findall('items/item')
        self.assertEqual({pack.get('name'): pack.get('quantity') for pack in packs},
                         {'The Show Pack': '10', 'DD Starter Pack': '1'})
        self.assertEqual(self.call('arena_inventory.pack_count').find('packs').get('num_packs'), '2')
        self.assertEqual(self.call('arena.enter').find('inventory').get('num_packs'), '2')
        pack = next(row for row in packs if row.get('name') == 'DD Starter Pack')
        reward = self.call('inventory.open_pack', item_id=pack.get('id')).find('items/item')
        self.assertEqual((reward.get('display_position'), reward.get('rarity_id'), reward.get('no_sell')),
                         ('SP', '3', '1'))
        before = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        repeat = self.call('inventory.open_pack', item_id=pack.get('id')).find('items/item')
        self.assertEqual(reward.attrib, repeat.attrib)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(self.call('inventory.view_packs').findall('items/item')), 1)
        self.assertEqual(self.call('arena_inventory.pack_count').find('packs').get('num_packs'), '1')

    def test_welcome_grant_pays_once_before_team_creation(self):
        purchase = self.call('show_shop_product.redeem_all').find('purchases/purchase')
        self.assertEqual(purchase.get('name'), 'Launch Bundle - PlayStation')
        self.assertEqual({row.get('name') for row in purchase.findall('items/item')},
                         {'Lourdes Gurriel Jr.', 'DSP Bat Grip', 'KB17 Pro-Fit Maple Bat', 'Varo Arc Weight',
                          'Victus Sponsorship', 'Equipment Choice Pack'})
        before = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.assertEqual(self.call('arena_team.check_arena_state').get('has_team'), '0')
        self.assertEqual(self.call('show_shop_product.redeem_all').findall('purchases/purchase'), [])
        self.assertEqual(self.path.read_bytes(), before)
        self.create()
        self.assertEqual(len(self.call('inventory.view_packs').findall('items/item')), 2)
        equipment = self.call('inventory.view_packs', view_mode='RTTS').find('items/item')
        self.assertEqual(equipment.get('name'), 'Equipment Choice Pack')
        draft = self.call('inventory.draft_pack_open', item_id=equipment.get('id')).find('draft')
        offered = draft.findall('picks_current/item')
        self.assertEqual({row.get('name'): row.get('quick_sell_value') for row in offered},
                         {'DSP Bat Grip': '25', 'KB17 Pro-Fit Maple Bat': '25', 'Varo Arc Weight': '100'})
        pick = offered[0].get('id')
        params = dict(item_draft_pack_id=equipment.get('id'), item_pick_ids=pick, current_round=0)
        selected = self.call('inventory.draft_pack_submit_picks', **params).find('draft/picks_previous/item')
        self.assertEqual(selected.get('id'), pick)
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('inventory.draft_pack_submit_picks', **params)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_shop_prices_odds_and_atomic_purchase(self):
        self.create()
        offers = [row for row in self.call('show_shop_product.view').findall('products/product')
                  if int(row.get('cost'))]
        self.assertEqual([int(row.get('cost')) for row in offers], [75000, 1500, 15000, 30000, 5000, 5000])
        self.assertEqual([[(int(odds.get('min_ovr')), int(odds.get('denominator')))
                           for odds in row.findall('odds/rate')] for row in offers],
                         [[(90, 9), (85, 1)], [(85, 40), (80, 10), (75, 3)],
                          [(85, 50), (80, 10), (75, 1)], [(85, 25), (80, 1)], [(85, 1)], [(85, 2), (80, 1)]])
        before = self.path.read_bytes()
        with self.assertRaises(DDRequestError):
            self.call('show_shop_product.buy', product_id=offers[0].get('id'), quantity=1)
        self.assertEqual(self.path.read_bytes(), before)
        receipt = self.call('show_shop_product.buy', product_id=offers[1].get('id'), quantity=1).find('purchase')
        self.assertEqual(self.call('universal_profile.view_currency').find('wallet').get('currency'), '3500')
        self.assertIn('11', [item.get('quantity') for item in self.call('inventory.view_packs').findall('items/item')])
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('show_shop_product.purchase_complete', purchase_uuid=receipt.get('uuid'))
        self.assertEqual(self.path.read_bytes(), saved)

    def test_free_player_offers_claim_and_open_once_across_restart(self):
        native = next(iter(self.dd.local_cards.values()))
        specs = (
            ('Free Carlos Beltran Pack', 'c7cebbe61badeb22540175ae682d8110',
             'Carlos Beltran', 'All-Star', 'Mets', 'NYM', 85),
            ('Free Pipeline George Lombard Jr.', '6cf0039d077f7a54b124292dd4938566',
             'George Lombard Jr.', 'Pipeline', 'Yankees', 'NYY', 99),
        )
        uuids = {row[1] for row in specs}
        local_cards = {item: card for item, card in self.dd.cards.items()
                       if card.imported is None or card.imported['uuid'] not in uuids}
        _, squad, reward = self.catalogue
        expected_ids = {'Free Carlos Beltran Pack': '510030', 'Free Pipeline George Lombard Jr.': '510031'}
        for offer_name, uuid, name, series, team, abbreviation, rank in specs:
            with self.subTest(offer=offer_name):
                card = replace(native, attributes=native.attributes[:3] + bytes([rank]) + native.attributes[4:],
                               imported=dict(uuid=uuid, name=name, display_position='CF', series=series,
                                             series_id=1, team=team, team_short_name=abbreviation,
                                             rarity='Diamond' if rank == 85 else 'Red Diamond'))
                self.dd = DiamondDynasty(self.path, ({**local_cards, card.item: card}, squad, reward))
                self.create()
                offers = self.call('show_shop_product.view').findall('products/product')
                offer = next(row for row in offers if row.get('name') == offer_name)
                self.assertEqual(offer.get('id'), expected_ids[offer_name])
                self.assertEqual(len({row.get('id') for row in offers}), len(offers))
                self.assertEqual((offer.get('cost'), offer.get('purchase_limit'), offer.get('purchase_limit_used')),
                                 ('0', '1', '0'))
                before = set(self.dd.state['packs'])
                receipt = self.call('show_shop_product.buy', product_id=offer.get('id')).find('purchase')
                pack_id, = set(self.dd.state['packs']) - before
                saved = self.path.read_bytes()
                self.dd = DiamondDynasty(self.path, (local_cards, squad, reward))
                self.call('show_shop_product.purchase_complete', purchase_uuid=receipt.get('uuid'))
                used = self.call('show_shop_product.view', filter_id=offer.get('id')).find('products/product')
                self.assertEqual((used.get('purchase_limit_used'), used.get('quantity_remaining')), ('1', '0'))
                with self.assertRaises(DDRequestError):
                    self.call('show_shop_product.buy', product_id=offer.get('id'))
                self.assertEqual(self.path.read_bytes(), saved)
                result = self.call('inventory.open_pack', item_id=pack_id).findall('items/item')
                self.assertEqual([(row.get('uuid'), row.get('rank'), row.get('quantity')) for row in result],
                                 [(uuid, str(rank), '1')])
                saved = self.path.read_bytes()
                self.dd = DiamondDynasty(self.path, (local_cards, squad, reward))
                repeat = self.call('inventory.open_pack', item_id=pack_id).findall('items/item')
                self.assertEqual([row.attrib for row in repeat], [row.attrib for row in result])
                self.assertEqual(self.path.read_bytes(), saved)
                self.assertEqual(self.call('universal_profile.view_currency').find('wallet').get('currency'), '5000')

    def test_free_offer_ids_stay_in_the_reserved_shop_range(self):
        import dd_affinity
        import dd_conquest
        import dd_economy
        import dd_exchanges
        import dd_mini_catalog
        import dd_programs
        import dd_quest
        import dd_showdown

        free_ids = {key for key, offer in dd_economy.SHOP.items() if offer.cost == 0}
        self.assertEqual(free_ids, set(range(510030, 510037)))
        occupied = {
            *dd_economy.ITEMS, *dd_economy.REWARD_CARDS, *dd_exchanges.COLLECTIONS, *dd_programs.PROGRAMS,
            *(program.id for program in dd_affinity.PROGRAMS), *dd_quest.QUESTS,
            *dd_mini_catalog.SEASONS, *dd_mini_catalog.CHALLENGES,
            dd_conquest.MAP_ID, dd_showdown.RAID_ID,
        }
        self.assertTrue(free_ids.isdisjoint(occupied))
        self.assertTrue(free_ids.isdisjoint(self.dd.cards))
        for identifier in free_ids:
            self.assertEqual(dd_economy.SHOP[identifier].packs, ((identifier, 1),))
            pack = PACKS[identifier]
            self.assertTrue(pack.reward_uuid or pack.is_choice or pack.contents)

    def test_audio_shop_limit_persists_after_purchase_completion_and_restart(self):
        self.create()
        self.dd.save(dict(self.dd.state, starting_stubs=55000))
        offer = next(row for row in self.call('show_shop_product.view').findall('products/product')
                     if row.get('name').startswith('Audio Unlockables'))
        product = offer.get('id')
        self.assertEqual((offer.get('purchase_limit'), offer.get('quantity_remaining')), ('10', '10'))
        for _ in range(10):
            receipt = self.call('show_shop_product.buy', product_id=product).find('purchase')
            self.call('show_shop_product.purchase_complete', purchase_uuid=receipt.get('uuid'))
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        offer = self.call('show_shop_product.view', filter_id=product).find('products/product')
        self.assertEqual((offer.get('purchase_limit_used'), offer.get('quantity_remaining')), ('10', '0'))
        with self.assertRaises(DDRequestError):
            self.call('show_shop_product.buy', product_id=product)
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(self.call('universal_profile.view_currency').find('wallet').get('currency'), '5000')

    def test_progression_card_and_task_catalogues(self):
        self.create()
        overview = self.call('program.list_filtered')
        programs = {row.get('name'): row.get('id') for row in overview.findall('programs/program')}
        self.assertIn('10th Inning XP Path', programs)
        self.assertIn('Starter', programs)
        path = self.call('program.view', program_id=programs['10th Inning XP Path']).find('program')
        levels = path.findall('rewards/reward')
        self.assertEqual(len(levels), 45)
        self.assertEqual([levels[i].get('tickets_required') for i in (0, 9, 20, 31, 44)],
                         ['3000', '50000', '132500', '240000', '400000'])
        self.assertEqual(path.find('bonus_loop').get('interval'), '30000')
        starter = self.call('program.view', program_id=programs['Starter']).find('program')
        tiers = starter.findall('rewards/reward')
        self.assertEqual([int(row.get('tickets_required')) for row in tiers],
                         [1, 3, 5, 10, 15, 20, 25, 30, 35, 40, 45, 60])
        self.assertTrue(all(row.get('no_sell') == '1' for row in tiers))
        goals = starter.findall('stages/stage/goals/goal')
        self.assertEqual(len(goals), 15)
        self.assertEqual(sum(int(goal.get('tickets')) for goal in goals), 60)

    def test_rarity_cutoffs_and_real_pack_probability(self):
        self.assertEqual([rarity(rank) for rank in (59, 64, 65, 74, 75, 79, 80, 84, 85, 94, 95, 99)],
                         [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5])
        self.create()
        common = next(row for row in self.call('inventory.view').findall('items/item')
                      if row.get('rarity_id') == '0')
        self.assertEqual(common.get('quick_sell_value'), '5')
        counts = Counter()
        for value in range(120):
            with patch('dd_economy.randbelow', return_value=value):
                lower, _ = draw_range(SHOW_ODDS)
                counts[lower] += 1
        self.assertEqual(counts, {85: 3, 80: 9, 75: 28, 0: 80})
        self.assertEqual(PACKS[DD_STARTER].odds, ((80, 1),))

    def test_reward_tiers_and_bonus_loop_cross_once(self):
        self.create()
        state = dict(self.dd.state)
        self.assertEqual(advance(state, 50, {'wins': 1}), 3550)
        self.assertEqual(state['progression']['stars'], 3)
        self.assertEqual(state['program_stubs'], 200)
        self.assertEqual(state['owned_items']['542001'], 1)
        self.assertEqual(state['no_sell_items']['542001'], 1)
        self.assertEqual(sum(pack['product'] == NOW_LATER for pack in state['packs'].values()), 1)
        advance(state, 430000 - 3550)
        self.assertEqual(state['progression']['bonus_claims'], 1)
        self.assertEqual(state['owned_items']['68896'], 1)
        packs = len(state['packs'])
        advance(state, 0, {'wins': 1})
        self.assertEqual(state['owned_items']['542001'], 1)
        self.assertEqual(len(state['packs']), packs)
