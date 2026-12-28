"""Exercise both RTTS inventory reads through the local service."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from dd import DiamondDynasty
from dd_economy import EQUIPMENT, give_packs
from dd_equipment import EquipmentCatalogue
from olserver import EMPTY_XML, build_service_response, service_reply


STOCK_TEMPLATE = """<response>
    <attribute_types><attribute_type id="1" name="Contact"/></attribute_types>
    <brands><brand id="19" name="Bat Skin"/><brand id="21" name="Axe Bat"/></brands>
    <info version="stock"/>
    <items>
        <item id="100" type_id="8" name="Stock Perk"/>
        <item id="101" type_id="11" name="Stock Pitch"/>
    </items>
    <partnership_bonuses><partnership_bonus id="1"/></partnership_bonuses>
    <rarities><rarity id="2" name="Silver"/></rarities>
    <slot_types><slot_type id="0" name="Bat"/></slot_types>
</response>"""
STOCK_QUANTITIES = """<response><items>
    <item id="101" quantity="1"/>
    <item id="100" quantity="1"/>
</items></response>"""
BAT = '541002'
GRIP = '541001'
DD_BAT_SKIN = '541006'


class EquipmentTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='show26-equipment-')
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.profile = self.directory / 'profile.json'
        (self.directory / 'INVENTORYDATA.XML').write_text(STOCK_TEMPLATE, encoding='utf-8')
        (self.directory / 'INVQUANTITYDATA.XML').write_text(STOCK_QUANTITIES, encoding='utf-8')
        self.dd = self.open_profile()

    def open_profile(self, owned=None):
        if owned is not None:
            self.profile.write_text(json.dumps(dict(version=1, owned_items=owned)), encoding='utf-8')
        return DiamondDynasty(self.profile, ({}, {}, None), equipment=EquipmentCatalogue(self.directory))

    def reply(self, route, **params):
        return service_reply(route, json.dumps(params), dd=self.dd)

    def quantity_rows(self):
        return [row.attrib for row in ET.fromstring(self.reply('inventory.view2')).findall('response/items/item')]

    def test_view2_without_a_profile_has_stock_quantities(self):
        self.assertEqual(self.quantity_rows(), [
            {'id': '100', 'quantity': '1', 'is_new': '0'},
            {'id': '101', 'quantity': '1', 'is_new': '0'},
        ])
        self.assertFalse(self.profile.exists())

    def test_view2_only_adds_owned_equipment_with_a_definition(self):
        for copies in (0, 2):
            with self.subTest(copies=copies):
                self.dd = self.open_profile({BAT: copies, GRIP: 1, DD_BAT_SKIN: 3})
                self.assertFalse(self.dd.has_team)
                expected = [
                    {'id': '100', 'quantity': '1', 'is_new': '0'},
                    {'id': '101', 'quantity': '1', 'is_new': '0'},
                ]
                if copies:
                    expected.append({'id': BAT, 'quantity': str(copies), 'is_new': '0'})
                expected.append({'id': DD_BAT_SKIN, 'quantity': '3', 'is_new': '0'})  # the grip has no definition
                self.assertEqual(self.quantity_rows(), expected)
                dd_rows = ET.fromstring(self.reply('inventory.view')).findall('response/items/item')
                self.assertEqual({row.get('id') for row in dd_rows}, {BAT, GRIP, DD_BAT_SKIN})

    def test_templates_preserve_stock_and_add_the_native_bat_definitions(self):
        response = ET.fromstring(self.reply('inventory.client', mode='templates', version='stock')).find('response')
        stock = ET.fromstring(STOCK_TEMPLATE)
        self.assertEqual([tag.tag for tag in response], [tag.tag for tag in stock])
        for section in ('attribute_types', 'brands', 'partnership_bonuses', 'rarities', 'slot_types'):
            self.assertEqual(ET.tostring(response.find(section)), ET.tostring(stock.find(section)))
        rows = response.findall('items/item')
        self.assertEqual([row.attrib for row in rows[:2]], [row.attrib for row in stock.findall('items/item')])
        # Ordinary bats keep their model style; skin n of ACCMODELS_BATSKINS.CSV is style 130 + n.
        self.assertEqual({row.get('id'): (row.get('brand_id'), row.get('servoy_equipment_id')) for row in rows[2:]}, {
            BAT: ('21', '17'), DD_BAT_SKIN: ('19', '251'), '541007': ('19', '178'),
            '541075': ('19', '265'), '541076': ('19', '264'), '541077': ('19', '266')})
        self.assertTrue(all(row.get('type_id') == '2' and row.get('slot_type_id') == '0' and row.get('description')
                            for row in rows[2:]))
        expected = {
            'id': BAT, 'name': 'KB17 Pro-Fit Maple Bat', 'type_id': '2', 'rarity_id': '2',
            'description': 'Axe Pro-Fit maple bat.',
            'style_name': 'KB17 Pro-Fit Maple Bat', 'texture_name': 'BAT3_LS_PATRIOT', 'is_official': '0',
            'is_new': '0', 'brand_id': '21', 'slot_type_id': '0', 'sock_type_id': '0',
            'servoy_equipment_id': '17', 'total_attributes': '0',
        }
        for index in range(5):
            expected[f'attribute_{index}_id'] = '-1'
            expected[f'attribute_{index}_value'] = '0'
        self.assertEqual(rows[2].attrib, expected)
        self.assertFalse(self.profile.exists())

    def test_templates_keep_empty_reply_for_other_modes_and_current_cache(self):
        stale = self.reply('inventory.client', mode='templates', version='stock')
        version = ET.fromstring(stale).find('response/info').get('version')
        self.assertRegex(version, r'^[0-9a-f]{64}$')
        self.assertEqual(self.reply('inventory.client', mode='templates', version=''), stale)
        self.assertEqual(self.reply('inventory.client', mode='templates', version=version), EMPTY_XML)
        self.assertEqual(self.reply('inventory.client', mode='inventory', version='stock'), EMPTY_XML)
        self.assertEqual(self.reply('inventory.client'), EMPTY_XML)
        self.assertEqual(service_reply('inventory.client', '{"mode":"templates"}'), EMPTY_XML)

    def test_equipment_choice_pick_becomes_owned_in_view2(self):
        state = {'version': 1}
        pack_id = give_packs(state, EQUIPMENT, no_sell=True)
        self.dd.save(state)
        pack = ET.fromstring(self.reply('inventory.view_packs', view_mode='RTTS')).find('response/items/item')
        self.assertEqual(pack.get('id'), pack_id)
        draft = ET.fromstring(self.reply('inventory.draft_pack_open', item_id=pack_id))
        self.assertIsNotNone(draft.find(f"response/draft/picks_current/item[@id='{BAT}']"))
        self.reply('inventory.draft_pack_submit_picks', item_draft_pack_id=pack_id, item_pick_ids=BAT, current_round=0)
        self.dd = self.open_profile()
        self.assertEqual(self.quantity_rows()[-1], {'id': BAT, 'quantity': '1', 'is_new': '0'})

    def test_replays_return_identical_bytes_without_writing_profile(self):
        self.dd = self.open_profile({BAT: 1, DD_BAT_SKIN: 2})
        before = self.profile.read_bytes(), self.profile.stat().st_mtime_ns
        state_before = deepcopy(self.dd.state)
        routes = [('inventory.client', {'mode': 'templates', 'version': 'stock'}), ('inventory.view2', {})]
        with patch.object(self.dd, 'save', side_effect=AssertionError('Equipment read attempted to save')):
            replies = [build_service_response(7, route, self.reply(route, **params)) for route, params in routes]
            for (route, params), reply in zip(routes, replies):
                self.assertEqual(build_service_response(7, route, self.reply(route, **params)), reply)
        self.assertEqual(self.dd.state, state_before)
        self.assertEqual((self.profile.read_bytes(), self.profile.stat().st_mtime_ns), before)
        self.dd = self.open_profile()
        for (route, params), reply in zip(routes, replies):
            self.assertEqual(build_service_response(7, route, self.reply(route, **params)), reply)


if __name__ == '__main__':
    unittest.main()
