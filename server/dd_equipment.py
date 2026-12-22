"""RTTS inventory templates and Diamond Dynasty team equipment."""

from hashlib import sha256
import re
import xml.etree.ElementTree as ET

from dd_economy import DDRequestError, ITEMS, ITEM_PRESENTATION, item_fields, profile_item


# The PS5 takes a bat style below 130 as an ordinary model and 130 + n as skin n of ACCMODELS_BATSKINS.CSV.
BAT_SKIN = 130
SKIN_BRAND = 19  # "Bat Skin" in the stock brand table
# Local item ID -> (stock inventory brand ID, model style within the slot, text for the item preview).
RTTS_EQUIPMENT = {
    541002: (21, 17, 'Axe Pro-Fit maple bat.'),  # KB17, model row 244
    541006: (SKIN_BRAND, BAT_SKIN + 121, 'Pencil bat skin by Victus.'),
    541007: (SKIN_BRAND, BAT_SKIN + 48, 'Warhawk bat skin by Victus.'),
    541075: (SKIN_BRAND, BAT_SKIN + 135, 'Holiday bat skin.'),
    541076: (SKIN_BRAND, BAT_SKIN + 134, 'Holiday bat skin.'),
    541077: (SKIN_BRAND, BAT_SKIN + 136, 'Holiday bat skin.'),
}
STOCK_TABLES = ('attribute_types', 'brands', 'items', 'partnership_bonuses', 'rarities', 'slot_types')
TEAM_SLOTS = {0: 'Bat', 14: 'Socks'}
TEAM_SLOT_COUNT = 16
TEAM_EQUIPMENT_FIELD = 'team_equipment'


class EquipmentCatalogue:
    def __init__(self, directory):
        templates = ET.parse(directory / 'INVENTORYDATA.XML').getroot()
        quantities = ET.parse(directory / 'INVQUANTITYDATA.XML').getroot()
        info = templates.find('info')
        if (templates.tag != 'response' or quantities.tag != 'response'
                or info is None or not info.get('version')
                or any(not templates.findall(f'{table}/*') for table in STOCK_TABLES)):
            raise ValueError('incomplete stock RTTS inventory')

        items = templates.find('items')
        stock_ids = {int(item.attrib['id']) for item in items.findall('item')}
        self.stock_quantities = tuple(
            (int(item.attrib['id']), int(item.attrib['quantity']), int(item.get('is_new', '0')))
            for item in quantities.findall('items/item')
        )
        quantity_ids = {item for item, _, _ in self.stock_quantities}
        if (not quantity_ids or quantity_ids - stock_ids or len(quantity_ids) != len(self.stock_quantities)
                or stock_ids.intersection(RTTS_EQUIPMENT)):
            raise ValueError('inconsistent stock RTTS inventory IDs')

        self.brand_names = {brand.get('id'): brand.get('name', '') for brand in templates.findall('brands/brand')}
        self.definitions = {}
        for item, (brand, style, description) in RTTS_EQUIPMENT.items():
            name, kind, rarity, texture, _, _ = ITEMS[item]
            slot = ITEM_PRESENTATION[item]['slot_type_id']
            fields = dict(id=str(item), type_id=str(kind), rarity_id=str(rarity), name=name,
                          description=description, style_name=name, texture_name=texture, is_official='0', is_new='0',
                          brand_id=str(brand), slot_type_id=str(slot), sock_type_id='0',
                          servoy_equipment_id=str(style), total_attributes='0')
            for index in range(5):
                fields[f'attribute_{index}_id'] = '-1'
                fields[f'attribute_{index}_value'] = '0'
            self.definitions[item] = fields
            ET.SubElement(items, 'item', fields)

        self.version = sha256(ET.tostring(templates, encoding='utf-8')).hexdigest()
        info.set('version', self.version)
        self.templates = ET.tostring(templates, encoding='unicode')

    def template_reply(self, params):
        if params.get('mode') == 'templates' and params.get('version') != self.version:
            return self.templates
        return None

    def quantity_reply(self, owned):
        rows = list(self.stock_quantities)
        for item in RTTS_EQUIPMENT:
            quantity = owned.get(str(item), 0)
            if quantity > 0:
                rows.append((item, quantity, 0))
        response = ET.Element('response')
        items = ET.SubElement(response, 'items')
        for item, quantity, is_new in sorted(rows):
            ET.SubElement(items, 'item', id=str(item), quantity=str(quantity), is_new=str(is_new))
        return ET.tostring(response, encoding='unicode')


def owned_team_slots(dd):
    """Map owned, definition-backed item IDs to their supported team slots."""
    if dd.equipment is None:
        return {}
    owned = (dd.state or {}).get('owned_items', {})
    slots = {}
    for item, definition in dd.equipment.definitions.items():
        slot = int(definition['slot_type_id'])
        if definition['type_id'] == '2' and slot in TEAM_SLOTS and owned.get(str(item), 0) > 0:
            slots[item] = slot
    return slots


def equipped_team_items(state, owned_slots):
    slots = {}
    for slot in TEAM_SLOTS:
        item = state.get(TEAM_EQUIPMENT_FIELD, {}).get(str(slot))
        if type(item) is int and owned_slots.get(item) == slot:
            slots[slot] = item
    return slots


def team_item_row(dd, node, parent, item):
    key = str(item)
    definition = dd.equipment.definitions[item]
    fields = {**item_fields(dd, item), **definition, 'game_mode': 'DD',
              'brand_name': dd.equipment.brand_names.get(definition['brand_id'], '')}
    profile_item(node, parent, fields, dd.state['owned_items'][key],
                 dd.state.get('no_sell_items', {}).get(key, 0) > 0)


def view_team_collection(dd, node, response, params):
    category = params.get('filter_special')
    items = sorted(item for item, slot in owned_team_slots(dd).items()
                   if category in (None, '', 'Default', TEAM_SLOTS[slot]))
    count = len(items)
    parent = node(response, 'items', count=count, total=count, page=1, pages=1,
                  items_collected=count, items_total=count)
    if str(params.get('counts_only', '')).lower() not in ('1', 'true'):
        for item in items:
            team_item_row(dd, node, parent, item)


def request_id(value):
    # The PS5 writes numeric fields. Accept decimal strings as well as JSON integers.
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,10}', value):
        value = int(value)
    if type(value) is not int or not 0 <= value <= 0x7fffffff:
        raise DDRequestError('Invalid team equipment slot or item ID.')
    return value


def team_items_reply(dd, node, response, params, *, equip=False):
    owned_slots = owned_team_slots(dd)
    selected = equipped_team_items(dd.state, owned_slots)
    if equip:
        slot = request_id(params.get('item_slot'))
        item = request_id(params.get('item_id'))
        if slot not in TEAM_SLOTS or (item and owned_slots.get(item) != slot):
            raise DDRequestError('Choose owned equipment for this team slot.')

        saved = dd.state.get(TEAM_EQUIPMENT_FIELD, {})
        updated = dict(saved)
        if item:
            updated[str(slot)] = item
            selected[slot] = item
        else:
            updated.pop(str(slot), None)
            selected.pop(slot, None)
        if updated != saved:
            dd.save(dict(dd.state, **{TEAM_EQUIPMENT_FIELD: updated}))

    # The build panel reads the rows. The Team Equipment screen uses the same
    # slot reader for team_items and the equip acknowledgement.
    parent = node(response, 'items', **{f'item_id_{slot}': selected.get(slot, -1)
                                       for slot in range(TEAM_SLOT_COUNT)})
    if not equip:
        for item in selected.values():
            team_item_row(dd, node, parent, item)
