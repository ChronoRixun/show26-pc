"""Exercise the PS5 team equipment service and regular squad projection."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from dd import DiamondDynasty, LOCAL_ACCOUNT_ID, TEAM_ID, load_catalogue
from dd_equipment import EquipmentCatalogue
from olserver import ROSTER_SOURCE, service_reply
from test_dd_equipment import STOCK_QUANTITIES, STOCK_TEMPLATE


BAT = 541002
HOLIDAY_BATS = (541075, 541076, 541077)
NO_MODEL = 541001  # the bat grip


class TeamEquipmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue(ROSTER_SOURCE, records=[])
        cards, squad, _ = cls.catalogue
        cls.clubs = {0: (dict(id=0, name='CPU'), cards, squad)}

    def setUp(self):
        scratch = TemporaryDirectory(prefix='show26-team-equipment-')
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.path = self.directory / 'dd-state.json'
        (self.directory / 'INVENTORYDATA.XML').write_text(STOCK_TEMPLATE, encoding='utf-8')
        (self.directory / 'INVQUANTITYDATA.XML').write_text(STOCK_QUANTITIES, encoding='utf-8')
        self.dd = self.open_profile()
        self.request('arena_team.create')

    def open_profile(self):
        return DiamondDynasty(self.path, self.catalogue, self.clubs, equipment=EquipmentCatalogue(self.directory))

    def raw(self, route, **params):
        return service_reply(route, json.dumps(params), dd=self.dd)

    def request(self, route, **params):
        reply = ET.fromstring(self.raw(route, **params)).find('response')
        self.assertIsNotNone(reply, route)
        return reply

    def equip(self, item=BAT, slot=0):
        return self.request('arena_team.equip', item_slot=slot, item_id=item).find('items')

    def picker(self, **params):
        return self.request('inventory.view_collection', filter_type='Equipment', **params).find('items')

    def assert_slots(self, items, selected):
        self.assertEqual(items.attrib, {f'item_id_{slot}': str(selected.get(slot, -1)) for slot in range(16)})

    def assert_unequipped_roster(self, response):
        self.assertNotIn('item_slot_0', response.find('arena_team').attrib)
        self.assertNotIn('item_slot_14', response.find('arena_team').attrib)
        rows = response.findall('arena_players/arena_player')
        self.assertEqual(len(rows), 26)
        self.assertTrue(all('item_equips' not in row.attrib for row in rows))

    def test_old_profile_loads_and_reads_never_save(self):
        before = self.path.read_bytes()
        self.assertNotIn('team_equipment', json.loads(before))
        self.dd = self.open_profile()
        with patch.object(self.dd, 'save', side_effect=AssertionError('read wrote profile')):
            self.assertEqual(self.picker().findall('item'), [])
            self.assert_slots(self.request('arena_team.team_items').find('items'), {})
            self.assert_unequipped_roster(self.request('arena_team.view'))
            self.request('inventory.view_collection', filter_type='Mlb Player')
            self.request('inventory.view2')
            self.request('inventory.client', mode='templates')
            self.assert_slots(self.equip(0), {})
        self.assertEqual(self.path.read_bytes(), before)

    def test_picker_uses_shared_ownership_and_requires_definition(self):
        self.dd.save(dict(self.dd.state, owned_items={str(NO_MODEL): 1}))  # owned, but no definition
        self.assertEqual(self.picker(filter_special='Bat').findall('item'), [])
        self.request('show_shop_product.redeem_all')
        cards_before = self.raw('inventory.view_collection', filter_type='Mlb Player')

        with patch.object(self.dd, 'save', side_effect=AssertionError('read wrote profile')):
            row, = self.picker(filter_special='Bat', filter_series='Default').findall('item')
            self.assertEqual([row.get(field) for field in (
                'id', 'item_id', 'type_id', 'quantity', 'slot_type_id', 'servoy_equipment_id')],
                [str(BAT), str(BAT), '2', '1', '0', '17'])
            # The preview shows "0" for a missing brand name or description.
            self.assertTrue(row.get('brand_name').startswith('Axe Bat'))
            self.assertEqual(row.get('description'), 'Axe Pro-Fit maple bat.')
            self.assertEqual(self.picker(filter_special='Socks').findall('item'), [])
            counts = self.picker(filter_special='Bat', counts_only=1)
            self.assertEqual((counts.get('items_collected'), counts.get('items_total')), ('1', '1'))
            self.assertEqual(counts.findall('item'), [])
            self.assertEqual(self.raw('inventory.view_collection', filter_type='Mlb Player'), cards_before)

    def test_equip_replay_reload_and_native_zero_clear(self):
        self.request('show_shop_product.redeem_all')
        rtts = {route: self.raw(route, mode='templates') for route in ('inventory.client', 'inventory.view2')}
        owned = dict(self.dd.state['owned_items'])
        self.assert_slots(self.equip(str(BAT), '0'), {0: BAT})
        first = self.path.read_bytes()
        self.assertEqual(json.loads(first)['team_equipment'], {'0': BAT})
        with patch.object(self.dd, 'save', side_effect=AssertionError('replay wrote profile')):
            self.assert_slots(self.equip(), {0: BAT})
        self.assertEqual(self.path.read_bytes(), first)
        self.dd = self.open_profile()
        with patch.object(self.dd, 'save', side_effect=AssertionError('read wrote profile')):
            team = self.request('arena_team.team_items').find('items')
            self.assert_slots(team, {0: BAT})
            self.assertEqual([row.get('id') for row in team.findall('item')], [str(BAT)])
            self.assertEqual([row.get('id') for row in self.picker().findall('item')], [str(BAT)])
            self.request('arena_team.view', player_id=LOCAL_ACCOUNT_ID, squad_type=0)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual({route: self.raw(route, mode='templates') for route in rtts}, rtts)
        self.assert_slots(self.equip('0'), {})
        self.dd = self.open_profile()
        self.assertEqual(self.dd.state['owned_items'], owned)
        self.assert_slots(self.request('arena_team.team_items').find('items'), {})
        self.assert_unequipped_roster(self.request('arena_team.view'))

    def test_replace_one_slot_and_preserve_another(self):
        # Synthetic bindings exercise replacement and the socks slot without shipping either.
        replacement, socks = 541006, 541003
        bat_definition = self.dd.equipment.definitions[BAT]
        self.dd.equipment.definitions.update({
            replacement: dict(bat_definition, id=str(replacement)),
            socks: dict(bat_definition, id=str(socks), slot_type_id='14', sock_type_id='1'),
        })
        self.dd.save(dict(self.dd.state, owned_items={str(item): 1 for item in (BAT, replacement, socks)}))
        self.assert_slots(self.equip(), {0: BAT})
        self.assert_slots(self.equip(socks, 14), {0: BAT, 14: socks})
        self.assert_slots(self.equip(replacement), {0: replacement, 14: socks})
        self.assertEqual(json.loads(self.path.read_bytes())['team_equipment'], {'0': replacement, '14': socks})
        reply = self.request('arena_team.view')
        self.assertEqual(reply.find('arena_team').get('item_slot_14'), str(socks))
        self.assertEqual(reply.find('arena_players/arena_player').get('item_equips').split(','),
                         [str(replacement), *(['0'] * 13), str(socks), '0'])
        self.assert_slots(self.equip(0), {14: socks})

    def test_holiday_bats_can_be_picked_equipped_and_replaced(self):
        self.dd.save(dict(self.dd.state, owned_items={str(item): 1 for item in HOLIDAY_BATS}))
        rows = self.picker(filter_special='Bat').findall('item')
        self.assertEqual([(row.get('id'), row.get('servoy_equipment_id'), row.get('brand_name')) for row in rows],
                         [('541075', '265', 'Bat Skin'), ('541076', '264', 'Bat Skin'), ('541077', '266', 'Bat Skin')])
        for item in HOLIDAY_BATS:
            self.request('arena_team.equip', item_slot=0, item_id=item)
            self.assert_slots(self.request('arena_team.team_items').find('items'), {0: item})

    def test_invalid_requests_never_save(self):
        not_owned = ET.fromstring(self.raw('arena_team.equip', item_slot=0, item_id=BAT))
        self.assertEqual(not_owned.findtext('status/id'), '1')
        self.request('show_shop_product.redeem_all')
        self.dd.save(dict(self.dd.state, owned_items={**self.dd.state['owned_items'], str(NO_MODEL): 1}))
        self.equip()
        before = self.path.read_bytes()
        attempts = [
            {'item_slot': 14, 'item_id': BAT}, {'item_slot': 1, 'item_id': 0},
            {'item_slot': 0, 'item_id': NO_MODEL}, {'item_slot': 11, 'item_id': NO_MODEL},
            {'item_slot': 0, 'item_id': 541075}, {'item_slot': 0, 'item_id': 123456},  # not owned, unknown
            {'item_slot': 0}, {'item_id': BAT},
        ]
        for bad in (None, True, 0.0, -1, '-1', '', ' 0', '0e0', [], {}, 2**31, '0' * 100):
            attempts += [dict(item_slot=bad, item_id=0), dict(item_slot=0, item_id=bad)]
        with patch.object(self.dd, 'save', side_effect=AssertionError('invalid request wrote profile')):
            for params in attempts:
                with self.subTest(params=params):
                    reply = ET.fromstring(self.raw('arena_team.equip', **params))
                    self.assertEqual(reply.findtext('status/id'), '1')
            self.assert_slots(self.request('arena_team.team_items').find('items'), {0: BAT})
        self.assertEqual(self.path.read_bytes(), before)

    def test_matchup_projects_only_the_players_own_team(self):
        self.request('show_shop_product.redeem_all')
        cpu_before = self.raw('arena_team.view_by_team', team_id=0)
        self.equip()
        reply = self.request('arena_team.view', player_id=str(LOCAL_ACCOUNT_ID), squad_type=0, team_id=TEAM_ID)
        self.assertEqual(reply.find('arena_team').get('item_slot_0'), str(BAT))
        players = reply.findall('arena_players/arena_player')
        self.assertEqual(len(players), 26)
        for row in players:
            self.assertEqual(row.get('item_equips').split(','), [str(BAT), *(['0'] * 15)])
        self.assertEqual(self.raw('arena_team.view_by_team', team_id=0), cpu_before)
        # The fields of a real Play vs CPU request (2026-12-21).
        for none in (0, -1, '', '0', False, None):
            with self.subTest(tournament_team=none):
                reply = self.request('arena_team.view', is_cpu_game=1, matchmaking=0, player_id=str(LOCAL_ACCOUNT_ID),
                                     squad_type=0, tournament_team=none, vs_type=0)
                self.assertEqual(reply.find('arena_team').get('item_slot_0'), str(BAT))
        for scope in (dict(squad_type=2), dict(event_id=4), dict(custom_team_id=7),
                      dict(tournament_team=3), dict(team_id=0), dict(player_id=LOCAL_ACCOUNT_ID + 1)):
            with self.subTest(scope=scope):
                self.assert_unequipped_roster(self.request('arena_team.view', **scope))

        self.dd.unlock_all_cards = True
        self.dd.unlocked_squad = json.loads(json.dumps(self.dd.state['squad']))
        loan = next(item for item in self.dd.cards if item not in self.dd.owned(self.dd.state))
        self.dd.unlocked_squad['lineup'][0][0] = loan
        # Unlock all cards only lends player cards. It is still the player's own team, so the bat stays.
        reply = self.request('arena_team.view', squad_type=0)
        self.assertEqual(reply.find('arena_team').get('item_slot_0'), str(BAT))
        self.assertTrue(all(row.get('item_equips', '').startswith(f'{BAT},')
                            for row in reply.findall('arena_players/arena_player')))
