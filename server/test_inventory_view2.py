"""Compare inventory.view2 replies using synthetic ownership."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from dd import DiamondDynasty
from olserver import EMPTY_XML, envelope, service_reply


BAT_GRIP = 541001
BAT = 541002
DD_BAT_SKIN = 541006


def empty_view2(dd):
    return service_reply('inventory.view2', dd=dd)


def minimal_view2(career_items):
    response = ET.Element('response')
    items = ET.SubElement(response, 'items')
    for item_id, (quantity, is_new) in sorted(career_items.items()):
        ET.SubElement(items, 'item', id=str(item_id), quantity=str(quantity), is_new=str(int(is_new)))
    return envelope(ET.tostring(response, encoding='unicode'))


def full_view2(dd):
    return service_reply('inventory.view', dd=dd)


class InventoryView2Comparison(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='show26-view2-')
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.profile = self.directory / 'dd-profile.json'
        self.career_save = self.directory / 'career-save.json'

    def compare(self, career_items, dd_state=None):
        if career_items:
            self.career_save.write_text(json.dumps(career_items), encoding='utf-8')
        if dd_state is not None:
            self.profile.write_text(json.dumps(dict(version=1, **dd_state)), encoding='utf-8')
        dd = DiamondDynasty(self.profile, ({}, {}, None), unlock_all_cards=False)
        self.assertFalse(dd.has_team)

        before = self.file_snapshot()
        state_before = deepcopy(dd.state)
        career_before = deepcopy(career_items)
        responses = {}
        with patch.object(dd, 'save', side_effect=AssertionError('Inventory read attempted to save')):
            for name, reply, source in (
                ('empty', empty_view2, dd),
                ('minimal', minimal_view2, career_items),
                ('full', full_view2, dd),
            ):
                xml = reply(source)
                self.assertEqual(self.file_snapshot(), before, name)
                self.assertEqual(dd.state, state_before, name)
                self.assertEqual(career_items, career_before, name)
                root = ET.fromstring(xml)
                self.assertEqual(root.tag, 'result', name)
                self.assertEqual(root.findtext('status/id'), '0', name)
                self.assertEqual(root.findtext('status/message'), 'OK', name)
                response = root.find('response')
                self.assertIsNotNone(response, name)
                if name == 'empty':
                    self.assertEqual(xml, EMPTY_XML)
                    self.assertEqual(list(response), [], name)
                else:
                    self.assertEqual([child.tag for child in response], ['items'], name)
                responses[name] = response
        return responses

    def file_snapshot(self):
        return {
            path.relative_to(self.directory): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in self.directory.rglob('*') if path.is_file()
        }

    def test_empty_inventories_without_a_profile(self):
        responses = self.compare({})
        for name in ('minimal', 'full'):
            self.assertEqual(list(responses[name].find('items')), [])
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.career_save.exists())

    def test_equipment_quantities_and_new_flags_without_a_dd_team(self):
        responses = self.compare(
            {BAT: (3, False), BAT_GRIP: (1, True)},
            dd_state={
                'owned_items': {str(BAT): 7, str(BAT_GRIP): 1, str(DD_BAT_SKIN): 2},
                'no_sell_items': {str(BAT_GRIP): 1},
            },
        )
        minimal = responses['minimal'].findall('items/item')
        self.assertEqual([row.attrib for row in minimal], [
            {'id': str(BAT_GRIP), 'quantity': '1', 'is_new': '1'},
            {'id': str(BAT), 'quantity': '3', 'is_new': '0'},
        ])
        full = {row.get('id'): row for row in responses['full'].findall('items/item')}
        self.assertEqual(set(full), {str(BAT), str(BAT_GRIP), str(DD_BAT_SKIN)})
        self.assertEqual(full[str(BAT)].get('quantity'), '7')
        self.assertEqual(full[str(BAT_GRIP)].get('no_sell'), '1')
        self.assertEqual(full[str(BAT_GRIP)].get('slot_type_id'), '11')
        self.assertIsNone(full[str(BAT_GRIP)].get('is_new'))
        self.assertEqual(full[str(DD_BAT_SKIN)].get('game_mode'), 'DD')

    def test_dd_only_ownership_leaves_the_career_list_empty(self):
        responses = self.compare({}, dd_state={'owned_items': {str(DD_BAT_SKIN): 2}})
        self.assertEqual(list(responses['minimal'].find('items')), [])
        dd_only = responses['full'].findall('items/item')
        self.assertEqual(len(dd_only), 1)
        self.assertEqual(dd_only[0].get('id'), str(DD_BAT_SKIN))
        self.assertEqual(dd_only[0].get('quantity'), '2')


if __name__ == '__main__':
    unittest.main()
