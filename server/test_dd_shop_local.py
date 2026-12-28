import tempfile
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import dd_economy as economy
from dd import DiamondDynasty, load_catalogue
from olserver import ROSTER_SOURCE, service_reply


class LocalShopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base_catalogue = load_catalogue(ROSTER_SOURCE, records=[])
        cls.catalogue = cls.catalogue_with_shop_cards(*load_catalogue(ROSTER_SOURCE))

    @staticmethod
    def catalogue_with_shop_cards(cards, squad, reward):
        """Supply test card faces when the user has only the base roster mounted."""
        cards = cards.copy()
        native = next(card for card in cards.values() if card.imported is None)
        for uuid, name, series, club, full_club, rank in (
            ('605f2fb785790ebee42abf95949dcca3', 'Trea Turner', 'Milestone', 'PHI', 'Phillies', 99),
            ('1a18ac753846ab290b1631297e2c44d7', 'Ronald Acuna Jr.', 'Milestone', 'ATL', 'Braves', 99),
            ('c7cebbe61badeb22540175ae682d8110', 'Carlos Beltran', 'All-Star', 'NYM', 'Mets', 85),
            ('6cf0039d077f7a54b124292dd4938566', 'George Lombard Jr.', 'Pipeline', 'NYY', 'Yankees', 99),
            ('d65d49940d286531a8dc19b84a93581d', 'Bobby Witt Jr.', '2026 Topps Update Series Baseball',
             'KC', 'Royals', 99),
            ('902c6d7bcbf36b07cf43562eb3d62a2b', 'Randy Johnson', 'Spooky', 'SEA', 'Mariners', 99),
        ):
            if any(card.imported and card.imported['uuid'] == uuid for card in cards.values()):
                continue
            fixture = replace(native, attributes=native.attributes[:3] + bytes([rank]) + native.attributes[4:],
                              imported=dict(uuid=uuid, name=name, display_position='SS', series=series,
                                            series_id=1, team=full_club, team_short_name=club,
                                            rarity='Diamond' if rank == 85 else 'Red Diamond'))
            cards[fixture.item] = fixture
        return cards, squad, reward

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='show26-shop-test-')
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / 'profile.json'
        self.restart()
        self.call('arena_team.create', name='Shop Club')

    def restart(self):
        self.dd = DiamondDynasty(self.profile, self.catalogue)

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def buy_pack(self, product):
        before = set(self.dd.state['packs'])
        receipt = self.call('show_shop_product.buy', product_id=product).find('purchase')
        pack_id, = set(self.dd.state['packs']) - before
        return pack_id, receipt.get('uuid')

    def pick(self, pack, index, item):
        return self.call('inventory.draft_pack_submit_picks', item_draft_pack_id=pack,
                         current_round=index, item_pick_ids=item).find('draft')

    def test_bundle_art_belongs_to_the_offer(self):
        shelf = self.call('show_shop_product.view')
        for product, count, bonus in ((520010, 10, economy.SILVER), (520020, 20, economy.GOLD),
                                      (520050, 50, economy.CHASE32)):
            with self.subTest(product=product):
                offer = shelf.find(f"products/product[@id='{product}']")
                self.assertEqual(offer.get('texture_name'), f'BOX{count}_THESHOW_SHOP')
                detail = self.call('show_shop_product.view', filter_id=product).find('products/product')
                self.assertEqual(ET.tostring(offer), ET.tostring(detail))
                self.assertEqual(economy.SHOP[product].packs, ((economy.SHOW_PACK, count), (bonus, 1)))
        single = shelf.find(f"products/product[@id='{economy.SHOW_PACK}']")
        self.assertEqual(single.get('texture_name'), 'PACK_THESHOW')
        self.assertEqual(economy.PACKS[economy.SHOW_PACK].texture, 'PACK_THESHOW')

    def test_shop_shelf_lists_the_recorded_offers_in_order(self):
        offers = self.call('show_shop_product.view').findall('products/product')
        published = [(int(row.get('id')), int(row.get('cost')), int(row.get('purchase_limit')))
                     for row in offers]
        self.assertEqual(published, [
            (510037, 0, 1), (510032, 0, 1), (510030, 0, 1), (510033, 0, 1), (520050, 75000, 0),
            (510010, 1500, 0), (520010, 15000, 0), (520020, 30000, 0), (510031, 0, 1),
            (510034, 0, 1), (510035, 0, 1), (510036, 0, 6), (510016, 5000, 0), (510017, 5000, 10),
        ])
        self.assertEqual(offers[0].find('item_exclusives/item_exclusive').get('name'), 'Ronald Acuna Jr.')
        self.assertEqual(offers[1].find('item_exclusives/item_exclusive').get('name'), 'Trea Turner')
        self.assertEqual(offers[4].find('item_exclusives/item_exclusive').get('name'), 'Randy Johnson')

    def test_no_catalogue_still_offers_local_turkey_once(self):
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        saved = self.profile.read_bytes()
        offer = self.call('show_shop_product.view', filter_id=510032).find('products/product')
        self.assertIsNotNone(offer)
        self.assertEqual((offer.get('cost'), offer.get('quantity_remaining'), offer.get('time_remaining')),
                         ('0', '1', '0'))
        self.assertIn('Local Trea Turner', offer.get('description'))
        preview = offer.find('item_exclusives/item_exclusive')
        self.assertEqual((preview.get('name'), preview.get('rank'), preview.get('roster_player_id')),
                         ('Local Trea Turner', '99', '15887'))
        self.assertNotEqual(preview.get('uuid'), '605f2fb785790ebee42abf95949dcca3')
        self.assertEqual(self.profile.read_bytes(), saved)
        self.assertNotIn(int(preview.get('id')), self.dd.cards)
        detail = self.call('inventory.view_item', item_id=preview.get('id')).find('player')
        self.assertEqual((detail.get('name'), detail.get('rank'), detail.get('quantity')),
                         ('Local Trea Turner', '99', '0'))
        self.assertNotIn(int(preview.get('id')), self.dd.cards)

        pack, receipt = self.buy_pack(510032)
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        self.call('show_shop_product.purchase_complete', purchase_uuid=receipt)
        owned_pack = self.call('inventory.view_packs').find(f"items/item[@id='{pack}']")
        self.assertIn('Local Trea Turner', owned_pack.get('description'))
        opened = self.call('inventory.open_pack', item_id=pack).findall('items/item')
        self.assertEqual([item.get('name') for item in opened],
                         ['Local Trea Turner', 'Local Autumn Bat Skin', 'Local Autumn Icon', 'Local Autumn Banner'])
        self.assertEqual(opened[0].get('uuid'), preview.get('uuid'))
        self.assertTrue(all(item.get('no_sell') == '1' for item in opened))
        playable = self.dd.cards[int(opened[0].get('id'))].game_fields()
        self.assertEqual((playable['roster_player_id'], playable['ovr'], playable['display_position']),
                         (15887, 99, 'SS'))
        self.assertEqual(economy.wallet(self.dd.state), 5000)
        state = self.profile.read_bytes()
        with self.assertRaises(economy.DDRequestError):
            self.call('show_shop_product.buy', product_id=510032)
        self.assertEqual(self.profile.read_bytes(), state)

    HOLIDAY_EXTRAS = [
        ('Happy Holidays!', '2', '4', 'BATSKIN_HAPPYHOLIDAYS'),
        ('Holiday Sweater', '2', '4', 'BATSKIN_CHRISTMASSWEATER'),
        ('Happy New Year!', '2', '4', 'BATSKIN_HAPPYNEWYEAR'),
        ('Ho-Ho-Home Plate Icon', '7', '4', 'ICON_COACH_CATCHER_LG'),
        ('Snowman Icon', '7', '4', 'ICON_SNOWMAN_LG'),
        ('Coach Caught Stealing Icon', '7', '4', 'ICON_COACH_COOKIES_LG'),
        ('Holiday Sweater Banner', '7', '3', 'PROFILEBANNER_HOLIDAYSWEATER_SM'),
        ('Winter Wonderland Banner', '7', '3', 'PROFILEBANNER_WINTER_SM'),
    ]

    @staticmethod
    def extra_row(row):
        art = row.get('texture_name_lg') or row.get('texture_name_sm') or row.get('texture_name')
        return row.get('name'), row.get('type_id'), row.get('rarity_id'), art

    def test_holiday_bundle_grants_milestone_acuna_and_eight_holiday_items_once(self):
        offer = self.call('show_shop_product.view', filter_id=510037).find('products/product')
        self.assertEqual((offer.get('name'), offer.get('cost'), offer.get('purchase_limit'),
                          offer.get('quantity_remaining')), ('Holiday Bundle', '0', '1', '1'))
        self.assertEqual(offer.get('description'),
                         'Contains Milestone Ronald Acuna Jr. plus holiday-themed bat-skin items and unlockable items.')
        preview = offer.find('item_exclusives/item_exclusive')
        self.assertEqual((preview.get('name'), preview.get('uuid'), preview.get('rank')),
                         ('Ronald Acuna Jr.', '1a18ac753846ab290b1631297e2c44d7', '99'))

        pack, receipt = self.buy_pack(510037)
        self.restart()
        self.call('show_shop_product.purchase_complete', purchase_uuid=receipt)
        saved = self.profile.read_bytes()
        with self.assertRaises(economy.DDRequestError):
            self.call('show_shop_product.buy', product_id=510037)
        self.assertEqual(self.profile.read_bytes(), saved)

        opened = self.call('inventory.open_pack', item_id=pack).findall('items/item')
        card, *extras = opened
        self.assertEqual((card.get('type_id'), card.get('name'), card.get('uuid'), card.get('rank')),
                         ('0', 'Ronald Acuna Jr.', '1a18ac753846ab290b1631297e2c44d7', '99'))
        self.assertEqual([self.extra_row(row) for row in extras], self.HOLIDAY_EXTRAS)
        self.assertTrue(all(row.get('no_sell') == '1' for row in opened))
        saved = self.profile.read_bytes()
        self.restart()
        replay = self.call('inventory.open_pack', item_id=pack).findall('items/item')
        self.assertEqual([row.attrib for row in replay], [row.attrib for row in opened])
        self.assertEqual(self.profile.read_bytes(), saved)
        self.assertEqual(economy.wallet(self.dd.state), 5000)

    def test_no_catalogue_still_offers_local_holiday_acuna_once(self):
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        saved = self.profile.read_bytes()
        offer = self.call('show_shop_product.view', filter_id=510037).find('products/product')
        self.assertIn('Local Ronald Acuna Jr.', offer.get('description'))
        preview = offer.find('item_exclusives/item_exclusive')
        self.assertEqual((preview.get('name'), preview.get('rank'), preview.get('roster_player_id')),
                         ('Local Ronald Acuna Jr.', '99', '16644'))
        self.assertNotEqual(preview.get('uuid'), '1a18ac753846ab290b1631297e2c44d7')
        self.assertEqual(self.profile.read_bytes(), saved)
        detail = self.call('inventory.view_item', item_id=preview.get('id')).find('player')
        self.assertEqual((detail.get('name'), detail.get('rank'), detail.get('quantity')),
                         ('Local Ronald Acuna Jr.', '99', '0'))
        self.assertNotIn(int(preview.get('id')), self.dd.cards)

        pack, receipt = self.buy_pack(510037)
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        self.call('show_shop_product.purchase_complete', purchase_uuid=receipt)
        owned_pack = self.call('inventory.view_packs').find(f"items/item[@id='{pack}']")
        self.assertIn('Local Ronald Acuna Jr.', owned_pack.get('description'))
        card, *extras = self.call('inventory.open_pack', item_id=pack).findall('items/item')
        self.assertEqual((card.get('name'), card.get('uuid')), ('Local Ronald Acuna Jr.', preview.get('uuid')))
        self.assertEqual([self.extra_row(row) for row in extras], self.HOLIDAY_EXTRAS)
        playable = self.dd.cards[int(card.get('id'))].game_fields()
        self.assertEqual((playable['roster_player_id'], playable['ovr'], playable['display_position']),
                         (16644, 99, 'RF'))
        self.restart()
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        self.assertIn(int(card.get('id')), self.dd.cards)
        turkey = self.call('show_shop_product.view', filter_id=510032).find('products/product')
        self.assertIn('Local Trea Turner', turkey.get('description'))

    def test_carried_profile_keeps_turkey_claim_after_catalogue_upgrade(self):
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        self.buy_pack(510017)
        carried = self.profile.parent / 'carried-profile.json'
        carried.write_bytes(self.profile.read_bytes())
        self.profile = carried
        self.dd = DiamondDynasty(carried, self.base_catalogue)

        pack, _ = self.buy_pack(510032)
        self.restart()
        spent = self.call('show_shop_product.view', filter_id=510032).find('products/product')
        self.assertEqual((spent.get('purchase_limit_used'), spent.get('quantity_remaining')), ('1', '0'))
        saved = self.profile.read_bytes()
        with self.assertRaises(economy.DDRequestError):
            self.call('show_shop_product.buy', product_id=510032)
        self.assertEqual(self.profile.read_bytes(), saved)

        card = self.call('inventory.open_pack', item_id=pack).find('items/item')
        self.assertEqual((card.get('name'), card.get('rank')), ('Local Trea Turner', '99'))
        self.assertEqual(economy.wallet(self.dd.state), 0)

    def test_missing_import_only_card_omits_its_offer_and_rejects_purchase(self):
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        self.assertEqual(self.call('show_shop_product.view', filter_id=510030).findall('products/product'), [])
        saved = self.profile.read_bytes()
        with self.assertRaises(economy.DDRequestError):
            self.call('show_shop_product.buy', product_id=510030)
        self.assertEqual(self.profile.read_bytes(), saved)

    def test_turkey_and_fixed_city_packs_grant_full_contents_once(self):
        for product_id in (510032, 510034, 510035):
            with self.subTest(product=product_id):
                pack, receipt = self.buy_pack(product_id)
                self.restart()
                saved = self.profile.read_bytes()
                self.call('show_shop_product.purchase_complete', purchase_uuid=receipt)
                with self.assertRaises(economy.DDRequestError):
                    self.call('show_shop_product.buy', product_id=product_id)
                self.assertEqual(self.profile.read_bytes(), saved)

                result = self.call('inventory.open_pack', item_id=pack).findall('items/item')
                self.assertCountEqual([row.get('type_id') for row in result],
                                      ['0', '2', '7', '7'] if product_id == 510032 else ['2', '7', '7', '7'])
                if product_id == 510032:
                    card = next(row for row in result if row.get('type_id') == '0')
                    self.assertEqual((card.get('name'), card.get('uuid'), card.get('rank')),
                                     ('Trea Turner', '605f2fb785790ebee42abf95949dcca3', '99'))
                else:
                    self.assertTrue(all(row.get('no_sell') == '1' for row in result))
                    uniform = next(row for row in result if row.get('sub_category_id') == '10007')
                    self.assertEqual(uniform.get('texture_name'),
                                     'UNI_PIT-CC2H' if product_id == 510034 else 'UNI_TEX-CC2H')
                saved = self.profile.read_bytes()
                self.restart()
                replay = self.call('inventory.open_pack', item_id=pack).findall('items/item')
                self.assertEqual([row.attrib for row in replay], [row.attrib for row in result])
                self.assertEqual(self.profile.read_bytes(), saved)
        self.assertEqual(economy.wallet(self.dd.state), 5000)

    def test_city_choice_mixes_teams_and_replays_rounds_without_granting_twice(self):
        pack, _ = self.buy_pack(510036)
        draft = self.call('inventory.draft_pack_open', item_id=pack).find('draft')
        picks = []
        for index, kind in enumerate(('7', '2', '7', '7')):
            self.assertEqual((draft.get('round_current'), draft.get('round_total'), draft.get('picks_total')),
                             (str(index + 1), '4', '1'))
            options = draft.findall('picks_current/item')
            self.assertEqual(len({item.get('id') for item in options}), 6)
            self.assertTrue(all(item.get('type_id') == kind and item.get('no_sell') == '1' for item in options))
            if index == 0:
                self.assertEqual({item.get('sub_category_id') for item in options}, {'10007'})
                self.assertEqual({item.get('texture_name') for item in options},
                                 {f'UNI_{club}-CC2H' for club in ('BAL', 'KC', 'SD', 'ATL', 'CIN', 'MIL')})
            pick = options[index].get('id')
            draft = self.pick(pack, index, pick)
            picks.append(pick)
            saved = self.profile.read_bytes()
            self.restart()
            self.assertEqual(ET.tostring(self.pick(pack, index, pick)), ET.tostring(draft))
            with self.assertRaises(economy.DDRequestError):
                self.pick(pack, index, options[(index + 1) % 6].get('id'))
            self.assertEqual(self.profile.read_bytes(), saved)
        self.assertEqual(draft.get('picks_total'), '0')
        self.assertEqual([row.get('id') for row in draft.findall('picks_previous/item')], picks)
        self.assertNotIn(pack, self.dd.state['packs'])
        for item in picks:
            self.assertEqual(self.dd.state['no_sell_items'][item], 1)
        for _ in range(5):
            self.buy_pack(510036)
        self.restart()
        with self.assertRaises(economy.DDRequestError):
            self.buy_pack(510036)

    def test_topps_and_batskin_rounds_show_three_and_six_diamond_items(self):
        for product, count, no_sell in ((510033, 3, '1'), (510016, 6, '0')):
            pack, _ = self.buy_pack(product)
            draft = self.call('inventory.draft_pack_open', item_id=pack).find('draft')
            self.assertEqual(draft.get('round_total'), '1')
            options = draft.findall('picks_current/item')
            self.assertEqual(len({row.get('id') for row in options}), count)
            self.assertEqual({row.get('quantity') for row in options}, {'0'})   # none owned: no warning of a duplicate
            self.assertTrue(all((row.get('type_id'), row.get('rarity_id'), row.get('no_sell')) ==
                                ('2', '4', no_sell) for row in options))
            complete = self.pick(pack, 0, options[-1].get('id'))
            self.assertEqual(len(complete.findall('picks_previous/item')), 1)

    def test_pack_open_hands_owned_choices_to_the_draft_screen(self):
        self.dd.save(dict(self.dd.state, starting_stubs=10000))
        self.call('show_shop_product.redeem_all')
        equipment = next(identifier for identifier, pack in self.dd.state['packs'].items()
                         if pack['product'] == economy.EQUIPMENT)
        cases = [(equipment, 3, 3)]
        for product, options, previews in ((economy.TOPPS_BATS, 3, 3), (economy.BATSKIN, 6, 6),
                                          (economy.AUDIO, 3, 5), (economy.CITY_CHOICE, 6, 24)):
            identifier, _ = self.buy_pack(product)
            cases.append((identifier, options, previews))

        for identifier, count, preview_count in cases:
            with self.subTest(pack=identifier):
                saved = self.profile.read_bytes()
                params = {'view_mode': 'RTTS'} if identifier == equipment else {}
                listing = self.call('arena_tutorial.inventory.view_packs', **params)
                row = listing.find(f"items/item[@id='{identifier}']")
                self.assertEqual(len(row.findall('item_exclusives/item_exclusive')), preview_count)
                for route in ('arena_tutorial.inventory.open_pack', 'inventory.open_pack'):
                    items = self.call(route, item_id=identifier).find('items')
                    self.assertEqual(items.get('item_draft_pack_id'), identifier)
                    self.assertEqual(list(items), [])
                self.assertEqual(self.profile.read_bytes(), saved)
                self.restart()
                with patch('dd_economy.randbelow', return_value=0):
                    draft = self.call('inventory.draft_pack_open', item_id=identifier).find('draft')
                self.assertEqual(len(draft.findall('picks_current/item')), count)

    def test_mets_uniform_art_survives_pack_receipt_and_inventory(self):
        pack = self.call('arena_tutorial.inventory.view_packs').find('items/item')
        assortment = economy.local_shop.SHOW_ASSORTMENT
        with patch('dd_economy.randbelow', return_value=99), patch(
                'dd_economy.local_shop.SHOW_ASSORTMENT', assortment[:1]):
            opened = self.call('arena_tutorial.inventory.open_pack', item_id=pack.get('id'))

        self.restart()
        replay = self.call('inventory.open_pack', item_id=pack.get('id'))
        inventory = self.call('inventory.view')
        for response in (opened, replay, inventory):
            item = response.find("items/item[@id='541072']")
            expected = {'type_id': '7', 'rarity_id': '2', 'sub_category_id': '10007',
                        'texture_name': 'UNI_NYM-ALTH', 'sub_texture_name': 'UNI_NYM-ALTH',
                        'unlock_id': '17', 'unlock_id2': '172'}
            self.assertEqual({field: item.get(field) for field in expected}, expected)
            self.assertTrue(item.get('description'))

    def test_audio_rolls_diamond_once_and_uses_a_second_sound_round(self):
        self.dd.save(dict(self.dd.state, starting_stubs=10000))
        for coin in (0, 1):
            pack, _ = self.buy_pack(510017)
            with patch('dd_economy.randbelow', return_value=coin):
                first = self.call('inventory.draft_pack_open', item_id=pack).find('draft')
            self.assertEqual(first.get('round_total'), '2')
            options = first.findall('picks_current/item')
            self.assertEqual({row.get('sub_category_id') for row in options}, {'10002', '10003'})
            self.assertEqual(sum(row.get('rarity_id') == '4' for row in options), 1 - coin)
            self.restart()
            again = self.call('inventory.draft_pack_open', item_id=pack).find('draft')
            self.assertEqual(ET.tostring(again), ET.tostring(first))
            second = self.pick(pack, 0, options[0].get('id'))
            self.assertEqual(second.get('round_current'), '2')
            sounds = second.findall('picks_current/item')
            self.assertTrue(sounds)
            self.assertEqual({row.get('sub_category_id') for row in sounds}, {'10001'})
            complete = self.pick(pack, 1, sounds[0].get('id'))
            self.assertEqual(len(complete.findall('picks_previous/item')), 2)

    def test_existing_audio_draft_keeps_its_saved_round(self):
        pack, _ = self.buy_pack(510017)
        state = self.dd.state
        state['choice_packs'] = {pack: dict(options=[541008, 541009], pick=None, no_sell=False)}
        self.dd.save(state)
        self.restart()
        draft = self.call('inventory.draft_pack_open', item_id=pack).find('draft')
        self.assertEqual(draft.get('round_total'), '1')
        self.assertEqual([row.get('id') for row in draft.findall('picks_current/item')], ['541008', '541009'])
        result = self.pick(pack, 0, '541009')
        saved = self.profile.read_bytes()
        self.restart()
        self.assertEqual(ET.tostring(self.pick(pack, 0, '541009')), ET.tostring(result))
        self.assertEqual(self.profile.read_bytes(), saved)

    def test_show_pack_returns_four_players_and_one_assorted_item(self):
        pack = next(row for row in self.call('inventory.view_packs').findall('items/item')
                    if row.get('name') == 'The Show Pack')
        with patch('dd_economy.randbelow', return_value=99):
            cards = self.call('inventory.open_pack', item_id=pack.get('id')).findall('items/item')
        self.assertEqual(len({row.get('id') for row in cards}), 5)
        self.assertEqual(sum(row.get('type_id') == '0' for row in cards), 4)
        self.assertEqual(sum(row.get('type_id') in ('2', '4', '5', '7') for row in cards), 1)
        saved = self.profile.read_bytes()
        self.restart()
        again = self.call('inventory.open_pack', item_id=pack.get('id')).findall('items/item')
        self.assertEqual([row.attrib for row in again], [row.attrib for row in cards])
        self.assertEqual(self.profile.read_bytes(), saved)

    def test_show_pack_bonus_draw_grants_chase_without_a_sixth_slot(self):
        pack = next(row for row in self.call('inventory.view_packs').findall('items/item')
                    if row.get('name') == 'The Show Pack')
        with patch('dd_economy.randbelow', side_effect=(0, 0, 0)):
            result = self.call('inventory.open_pack', item_id=pack.get('id')).findall('items/item')
        self.assertEqual(len(result), 5)
        chase, = [row for row in result if row.get('type_id') == '4']
        self.assertIn('d65d49940d286531a8dc19b84a93581d', [row.get('uuid') for row in result])
        saved = self.profile.read_bytes()
        self.restart()
        self.call('inventory.open_pack', item_id=pack.get('id'))
        self.assertEqual(self.profile.read_bytes(), saved)
        with patch('dd_economy.randbelow', side_effect=(0, 0)):
            reward = self.call('inventory.open_pack', item_id=chase.get('id')).find('items/item')
        self.assertEqual((reward.get('name'), reward.get('uuid'), reward.get('rank')),
                         ('Randy Johnson', '902c6d7bcbf36b07cf43562eb3d62a2b', '99'))

    def test_dd_home_tiles_match_the_free_shop_offers(self):
        order = ['510037', '510032', '510030', '510033', '510031']
        before = self.profile.read_bytes()
        offers = {row.get('id'): row for row in self.call('show_shop_product.view').findall('products/product')}
        response = ET.fromstring(service_reply('dynamic_tiles.view', '{}', dd=self.dd))
        tiles = response.findall('.//dd/Tiles')
        self.assertEqual([tile.get('id') for tile in tiles], order)
        for tile in tiles:
            with self.subTest(product=tile.get('id')):
                offer = offers[tile.get('id')]
                self.assertEqual(offer.get('cost'), '0')
                self.assertEqual(tile.get('sub_box_type'), '1')
                self.assertEqual(tile.get('destination_index'), '7')
                self.assertEqual(tile.get('main_title'), offer.get('name'))
                self.assertEqual(tile.find('item').get('texture_name'), offer.get('texture_name'))
                self.assertEqual(tile.find('item').get('type_id'), offer.get('item_type_id'))
        marked = self.call('dynamic_tiles.mark_viewed')
        self.assertEqual(ET.tostring(marked.find('dd')), ET.tostring(response.find('.//dd')))
        self.assertEqual(marked.find('general').get('new_tile_ids'), '')
        self.assertEqual(self.call('dynamic_tiles.view_mobile').findall('dd/Tiles'), [])
        self.assertEqual(self.profile.read_bytes(), before)

    def test_dd_home_keeps_only_offers_backed_by_the_local_catalogue(self):
        self.dd = DiamondDynasty(self.profile, self.base_catalogue)
        tiles = self.call('dynamic_tiles.view').findall('dd/Tiles')
        self.assertEqual([tile.get('id') for tile in tiles], ['510037', '510032', '510033'])

    def test_reading_home_and_shop_does_not_reset_free_pack_limits(self):
        for product in (510037, 510032, 510030, 510033, 510031):
            with self.subTest(product=product):
                _, receipt = self.buy_pack(product)
                self.restart()
                self.call('show_shop_product.purchase_complete', purchase_uuid=receipt)
                saved = self.profile.read_bytes()
                self.call('dynamic_tiles.view')
                offer = self.call('show_shop_product.view', filter_id=product).find('products/product')
                self.assertEqual((offer.get('purchase_limit_used'), offer.get('quantity_remaining')), ('1', '0'))
                with self.assertRaises(economy.DDRequestError):
                    self.call('show_shop_product.buy', product_id=product)
                self.assertEqual(self.profile.read_bytes(), saved)
