import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


def sample_card(**overrides):
    return dict({
        'uuid': 'a' * 32, 'type': 'mlb_card', 'name': 'Sample Player',
        'rarity': 'Red Diamond', 'team': 'Mets', 'team_short_name': 'NYM',
        'ovr': 99, 'series': '2026 Postseason ', 'series_texture_name': 'SERIES_POST',
        'series_year': 2026, 'set_name': 'CORE', 'display_position': 'CF',
        'display_secondary_positions': 'LF, RF', 'speed': 122, 'current_attributes': {},
        'img': 'https://example.invalid/no-fetch.webp', 'pitches': [], 'quirks': [],
    }, **overrides)


class CardImportTest(unittest.TestCase):
    def setUp(self):
        from card_import26 import ITEMS_URL, META_URL

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.page_url = ITEMS_URL.format(page=1)
        self.meta = json.dumps({
            'series': [{'series_id': -1, 'name': 'All'},
                       {'series_id': 10072, 'name': '2026 Postseason '}],
            'sets': ['All', '', 'CORE'],
        }).encode()
        self.raw = self.make_page(sample_card())
        self.responses = {self.page_url: self.raw, META_URL: self.meta}

    @staticmethod
    def make_page(*items):
        return json.dumps(dict(page=1, per_page=25, total_pages=1, items=items)).encode()

    def import_with_series(self, card_series, listed):
        from card_import26 import META_URL, import_catalogue

        rows = [{'series_id': -1, 'name': 'All'}, *({'series_id': number, 'name': name} for name, number in listed)]
        self.responses[META_URL] = json.dumps({'series': rows, 'sets': ['All', '', 'CORE']}).encode()
        self.responses[self.page_url] = self.make_page(
            sample_card(series=card_series), sample_card(uuid='b' * 32, name='Listed Player', series=listed[0][0]))
        lines = []
        manifest = import_catalogue(self.root, fetch=self.responses.__getitem__, report=lines.append)
        return manifest, {card['uuid'][0]: card for card in json.loads((self.root / 'items-mlb_card.json').read_text())}, lines

    def test_a_series_the_site_does_not_list_keeps_its_cards(self):
        from card_import26 import import_catalogue

        chrome = '2026 Topps Chrome Update Series Baseball'
        manifest, cards, lines = self.import_with_series(
            chrome, (('2026 Topps Update Series Baseball', 10073), ('Milestone', 10022)))
        self.assertEqual(manifest['item_count'], 2)
        self.assertEqual((cards['a']['series'], cards['a']['series_id']), (chrome, 10073))
        self.assertEqual(manifest['series_counts'][chrome], 1)
        self.assertIn(f"import: series not in the site's list: {chrome} (1 card), "
                      'shown as 2026 Topps Update Series Baseball', lines)
        before = (self.root / 'items-mlb_card.json').read_bytes()
        self.assertEqual(import_catalogue(self.root, offline=True, fetch={}.__getitem__), manifest)
        self.assertEqual((self.root / 'items-mlb_card.json').read_bytes(), before)

    def test_any_other_unlisted_series_borrows_milestone_and_never_live(self):
        manifest, cards, lines = self.import_with_series('Brand New Series', (('Live', 1337), ('Milestone', 10022)))
        self.assertEqual((cards['a']['series'], cards['a']['series_id']), ('Brand New Series', 10022))
        self.assertTrue(any('Brand New Series (1 card), shown as Milestone' in line for line in lines))

    def test_unusable_series_metadata_still_stops_the_import(self):
        for series, listed in (('Brand New Series', (('Live', 1337),)), ('Live', (('Milestone', 10022),)),
                               ('All', (('Milestone', 10022),))):
            with self.subTest(series=series), self.assertRaises(ValueError):
                self.import_with_series(series, listed)

    def test_offline_rebuild_preserves_card_fields_and_raw_hashes(self):
        from card_import26 import import_catalogue

        manifest = import_catalogue(self.root, fetch=self.responses.__getitem__)
        output = self.root / 'items-mlb_card.json'
        before = output.read_bytes()
        archive = self.root / manifest['raw_archive']
        with ZipFile(archive) as raw:
            self.assertEqual(raw.read('items-mlb_card-p001.json'), self.raw)
        output.unlink()
        self.assertEqual(import_catalogue(self.root, offline=True, fetch={}.__getitem__), manifest)
        self.assertEqual(output.read_bytes(), before)
        [card] = json.loads(before)
        self.assertEqual((card['series'], card['series_id'], card['set_name'], card['speed']),
                         ('2026 Postseason', 10072, 'CORE', 122))
        self.assertEqual(card['secondary_positions'], ['LF', 'RF'])
        self.assertNotIn('img', card)
        self.assertEqual(manifest['rarity_counts'], {'Red Diamond': 1})
        self.assertEqual(manifest['series_counts'], {'2026 Postseason': 1})
        self.assertEqual(manifest['sha256']['items-mlb_card.json'], hashlib.sha256(before).hexdigest())
        self.assertEqual(manifest['sha256']['items-mlb_card-p001.json'], hashlib.sha256(self.raw).hexdigest())

    def test_duplicate_cards_cannot_replace_completed_catalogue(self):
        from card_import26 import import_catalogue

        import_catalogue(self.root, fetch=self.responses.__getitem__)
        output = self.root / 'manifest.json'
        before = output.read_bytes()
        self.responses[self.page_url] = self.make_page(sample_card(), sample_card())
        with self.assertRaisesRegex(ValueError, 'duplicate card'):
            import_catalogue(self.root, fetch=self.responses.__getitem__)
        self.assertEqual(output.read_bytes(), before)

    def test_invalid_rating_is_rejected(self):
        from card_import26 import import_catalogue

        self.responses[self.page_url] = self.make_page(sample_card(speed=256))
        with self.assertRaisesRegex(ValueError, 'speed'):
            import_catalogue(self.root, fetch=self.responses.__getitem__)


class ImportedCatalogueTest(unittest.TestCase):
    def setUp(self):
        from olserver import ROSTER_SOURCE

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roster = ROSTER_SOURCE
        self.path = self.root / 'items-mlb_card.json'
        self.judge = sample_card(
            name='Aaron Judge', series='Spotlight', series_id=10047, team='Yankees',
            team_short_name='NYY', display_position='RF', speed=87,
            locations=['THE SHOW PACK'], secondary_positions=['CF'], height='6\'7"',
            bat_hand='R', throw_hand='R', img=None,
        )

    def test_absent_import_returns_the_current_starter_catalogue(self):
        from dd import load_catalogue, load_players, starter_catalogue

        self.assertEqual(load_catalogue(self.roster, imported_path=self.path),
                         starter_catalogue(load_players(self.roster).values()))

    def test_roster_mapping_uses_true_player_and_omits_missing_identity(self):
        from dd import map_imported_cards

        unknown = dict(self.judge, uuid='b' * 32, name='Imaginary Unmatched Player')
        cards, missed = map_imported_cards(self.roster, [self.judge, unknown])
        self.assertEqual(set(missed), {unknown['uuid']})
        [actual] = cards.values()
        row = actual.game_fields()
        self.assertEqual((row['roster_player_id'], row['ovr'], row['speed'], row['series_id'],
                          row['team_id'], row['display_position'], row['secondary_pos_cf']),
                         (15987, 99, 87, 10047, 2, 'RF', 'true'))
        self.assertEqual(row['player_attributes'].split('|')[16], '87')

    def test_historical_age_breaks_tie_between_roster_versions(self):
        from dd import map_imported_cards

        pujols = dict(self.judge, name='Albert Pujols', display_position='1B', height='6\'3"',
                      weight='230 lbs', age=35, jersey_number='5', team_short_name='LAA')
        cards, missed = map_imported_cards(self.roster, [pujols])
        self.assertEqual(missed, {})
        self.assertEqual(next(iter(cards.values())).player_id, 24755)

    def test_single_name_match_can_still_be_a_different_player(self):
        from dd import map_imported_cards

        logan_allen = dict(self.judge, name='Logan Allen', display_position='SP',
                           height='6\'4"', team_short_name='FA', bat_hand='R', throw_hand='L')
        cards, missed = map_imported_cards(self.roster, [logan_allen])
        self.assertEqual(cards, {})
        self.assertEqual(missed, {'a' * 32: 'conflicting LE90 height'})

    def test_import_preserves_starter_and_survives_missing_file_for_owned_card(self):
        from dd import DiamondDynasty, load_catalogue
        from dd_economy import eligible_player, give_item

        self.path.write_text(json.dumps([self.judge]), encoding='utf-8')
        save = self.root / 'profile.json'
        dd = DiamondDynasty(save, load_catalogue(self.roster, imported_path=self.path))
        dd.reply('arena_team.create', {'name': 'Local'})
        lineup = ET.fromstring(dd.reply('arena_squad.view_lineup', {}))
        self.assertEqual(lineup.find('arena_lineups/stats').get('ovr'), '67')
        lf = next(row for row in lineup.findall('.//lineup/position') if row.get('new_position') == '6')
        self.assertEqual((lf.get('name'), lf.get('rank')), ('Lourdes Gurriel Jr.', '75'))
        wallet = ET.fromstring(dd.reply('universal_profile.view_currency', {}))
        self.assertEqual(wallet.find('wallet').get('currency'), '5000')
        item = eligible_player(dd, 95, 100)
        self.assertEqual(dd.cards[item].fields()['uuid'], 'a' * 32)
        give_item(dd.state, item)
        dd.save(dd.state)
        self.path.unlink()
        dd = DiamondDynasty(save, load_catalogue(self.roster, imported_path=self.path))
        inventory = ET.fromstring(dd.reply('inventory.view', {}))
        card = next(row for row in inventory.findall('.//item') if row.get('item_id') == str(item))
        self.assertEqual((card.get('name'), card.get('series'), card.get('rank')),
                         ('Aaron Judge', 'Spotlight', '99'))

    def test_item_variants_cannot_duplicate_a_native_player_in_one_squad(self):
        from copy import deepcopy

        from dd import DiamondDynasty, load_catalogue, starter_catalogue, load_players
        from dd_economy import give_item

        native, initial, _ = starter_catalogue(load_players(self.roster).values())
        existing = native[initial['lineup'][0][0]]
        record = dict(self.judge, name=f'{existing.first} {existing.last}',
                      display_position='C', height=None, bat_hand=None, throw_hand=None)
        self.path.write_text(json.dumps([record]), encoding='utf-8')
        dd = DiamondDynasty(self.root / 'profile.json', load_catalogue(self.roster, imported_path=self.path))
        dd.reply('arena_team.create', {'name': 'Local'})
        item = next(item for item, card in dd.cards.items() if card.imported is not None)
        give_item(dd.state, item)
        squad = deepcopy(dd.initial)
        squad['bench'][0] = item
        self.assertFalse(dd.legal(squad, dd.state))


if __name__ == '__main__':
    unittest.main()
