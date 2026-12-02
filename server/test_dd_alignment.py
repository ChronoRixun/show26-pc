import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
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
        offers = self.call('show_shop_product.view').findall('products/product')
        self.assertEqual([int(row.get('cost')) for row in offers], [1500, 15000, 30000, 75000, 5000, 5000])
        self.assertEqual([[(int(odds.get('min_ovr')), int(odds.get('denominator')))
                           for odds in row.findall('odds/rate')] for row in offers],
                         [[(85, 40), (80, 10), (75, 3)], [(85, 50), (80, 10), (75, 1)],
                          [(85, 25), (80, 1)], [(90, 9), (85, 1)], [(85, 1)], [(85, 2), (80, 1)]])
        before = self.path.read_bytes()
        with self.assertRaises(DDRequestError):
            self.call('show_shop_product.buy', product_id=offers[1].get('id'), quantity=1)
        self.assertEqual(self.path.read_bytes(), before)
        receipt = self.call('show_shop_product.buy', product_id=offers[0].get('id'), quantity=1).find('purchase')
        self.assertEqual(self.call('universal_profile.view_currency').find('wallet').get('currency'), '3500')
        self.assertIn('11', [item.get('quantity') for item in self.call('inventory.view_packs').findall('items/item')])
        saved = self.path.read_bytes()
        self.dd = DiamondDynasty(self.path, self.catalogue)
        self.call('show_shop_product.purchase_complete', purchase_uuid=receipt.get('uuid'))
        self.assertEqual(self.path.read_bytes(), saved)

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
