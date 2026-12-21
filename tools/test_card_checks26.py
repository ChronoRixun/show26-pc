"""Exercise the launcher contract with a tiny public site and local caches."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import prepare26 as prep


@unittest.skipUnless(sys.platform == 'win32', 'Windows card cache handles')
class CardChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sys, 'path', [str(prep.SERVER), *sys.path]))
        import card_art26
        import card_import26
        import carry_cards26
        from install26 import Install

        self.site = card_import26
        self.art = card_art26
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        self.run = self.root / 'run'
        self.install = Install(self.run, self.cache)
        self.dump = self.root / 'app0'
        self.enterContext(patch.object(prep, 'ROOT', self.root))
        self.enterContext(patch.object(prep, 'DEFAULT_RUN', self.run))
        self.enterContext(patch.object(card_import26, 'CARD_ROOT', self.cache / 'cards'))
        self.enterContext(patch.object(card_art26, 'ART_ROOT', self.cache / 'card-art'))
        self.enterContext(patch.object(card_art26, 'MIN_FREE', 0))
        self.enterContext(patch('dd.map_imported_cards', side_effect=self.map_cards))
        self.fetch = self.enterContext(patch.object(card_import26, 'Fetch', return_value=self.get))
        self.enterContext(patch.object(card_art26, 'FetchImage', return_value=self.picture))
        self.render = self.enterContext(patch.object(
            carry_cards26, 'publisher_texture', wraps=carry_cards26.publisher_texture))
        self.requests = []
        self.downloads = []
        self.cards = [self.card(i) for i in range(3)]
        self.series = [dict(name='Live', series_id=1)]
        self.managed = False
        self.enterContext(redirect_stdout(io.StringIO()))

    def card(self, number):
        uuid = f'{number:032x}'
        return dict(uuid=uuid, name=f'Player {number}', type='mlb_card', team='Mets',
                    team_short_name='NYM', display_position='CF', rarity='Diamond',
                    series='Live', ovr=90, baked_img_lg=f'{self.art.IMAGE_ROOT}{uuid}-baked-lg.webp')

    @staticmethod
    def map_cards(source, records):
        # Leave one card unmapped, just as a real roster does.
        return ({i: SimpleNamespace(imported=card, player_id=i)
                 for i, card in enumerate(records) if card['name'] != 'Player 0'},
                {'0' * 32: 'no match'})

    def get(self, url):
        self.requests.append(url)
        if url == self.site.META_URL:
            return self.site.encode(dict(series=self.series, sets=['']))
        page = int(url.split('=')[-1])
        self.assertEqual(url, self.site.ITEMS_URL.format(page=page))
        return self.site.encode(dict(page=page, per_page=2, total_pages=(len(self.cards) + 1) // 2,
                                     items=self.cards[page * 2 - 2:page * 2]))

    @staticmethod
    def webp(color):
        from PIL import Image
        buf = io.BytesIO()
        Image.new('RGB', (32, 32), color).save(buf, 'WEBP')
        return buf.getvalue()

    def picture(self, url):
        self.downloads.append(url)
        return self.webp('red')

    def refresh(self, *, downloads, renders):
        self.downloads.clear()
        self.render.reset_mock()
        prep.fetch_cards(self.dump, self.run, True, import_cache=self.cache if self.managed else None)
        if self.managed:
            active = self.install.selection(optional=True)
            key = self.install.prepare_art(active, None, False)
            self.install.selection_path.write_bytes(self.site.encode(dict(
                schema=1, transaction='a' * 32, input_key='b' * 64, inventory_sha256='c' * 64,
                package={}, import_cache=str(self.cache), art_key=key)))
            self.folder = self.cache / 'textures' / key
        else:
            self.folder = self.run / 'card-art'
        self.assertEqual(self.downloads, [self.card(i)['baked_img_lg'] for i in downloads])
        self.assertCountEqual([c.args[0] for c in self.render.call_args_list],
                              [self.card(i)['uuid'] for i in renders])

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob('*')}

    def check(self, status, flag='--verify-cards'):
        argv = ['prepare26.py', str(self.dump), str(self.run), flag]
        if self.managed:
            argv += ['--import-cache', str(self.cache)]
        self.requests.clear()
        self.downloads.clear()
        before = self.snapshot()
        with patch.object(sys, 'argv', argv), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(prep.main(), status, err.getvalue() + out.getvalue())
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.downloads)
        if flag == '--verify-cards':
            self.assertFalse(self.requests)
        if status == 1:
            self.assertTrue(err.getvalue())
            return
        lines = out.getvalue().splitlines()
        self.assertEqual(sum(line.startswith('{') for line in lines), 1)
        result = json.loads(lines[-1])
        self.assertEqual(result['schema'], 1)
        return result

    def exercise_verify(self):
        self.assertEqual(self.check(3)['list'], 'missing')
        self.refresh(downloads=[1, 2], renders=[1, 2])
        date = json.loads((self.cache / 'cards/manifest.json').read_bytes())['fetched_utc']
        (self.cache / 'cards/roster-mapping.json').unlink()
        self.assertEqual(self.check(0), dict(
            schema=1, list='ok', list_date=date, cards=3, prepared='ok', items=[],
            pictures=dict(needed=2, present=2, missing=0, damaged=0)))
        first = self.cache / 'card-art' / (self.cards[1]['uuid'] + '.webp')
        second = self.cache / 'card-art' / (self.cards[2]['uuid'] + '.webp')
        first.unlink()
        self.assertEqual(self.check(3)['pictures']['missing'], 1)
        second.write_bytes(self.webp('blue'))
        result = self.check(3)
        self.assertEqual(result['pictures'], dict(needed=2, present=0, missing=1, damaged=1))
        self.assertEqual(result['items'], [dict(card='Player 1 (Live 90)', state='missing'),
                                           dict(card='Player 2 (Live 90)', state='damaged')])
        self.refresh(downloads=[1, 2], renders=[])
        texture = self.folder / (self.cards[1]['uuid'] + '.zip')
        texture.unlink()
        self.assertEqual(self.check(3)['prepared'], 'missing')
        self.refresh(downloads=[], renders=[1])
        texture.write_bytes(b'broken')
        self.assertEqual(self.check(3)['prepared'], 'damaged')
        self.refresh(downloads=[], renders=[1])
        self.check(0)
        (self.cache / 'cards' / self.site.ITEMS_FILE).write_bytes(b'[]')
        self.assertEqual(self.check(3)['list'], 'damaged')

    def test_package_verify(self):
        self.exercise_verify()

    def test_managed_verify(self):
        self.managed = True
        self.exercise_verify()

    def test_old_package_without_index_compares_texture_to_picture(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        (self.folder / 'inventory.json').unlink()
        self.check(0)
        from card_art_runtime import publisher_texture
        uuid = self.cards[1]['uuid']
        (self.folder / f'{uuid}.zip').write_bytes(publisher_texture(uuid, self.webp('green')))
        self.assertEqual(self.check(3)['prepared'], 'damaged')

    def exercise_refresh(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        self.cards.append(self.card(3))
        self.refresh(downloads=[3], renders=[3])
        self.assertEqual(self.check(0)['pictures']['present'], 3)
        self.refresh(downloads=[], renders=[])
        removed = self.cards.pop(1)
        (self.cache / 'card-art' / (removed['uuid'] + '.webp')).write_bytes(b'obsolete')
        self.refresh(downloads=[], renders=[])
        self.assertEqual(self.check(0)['pictures']['needed'], 2)
        # A stale address must not bless the old bytes under a new URL.
        manifest = self.cache / 'card-art/manifest.json'
        saved = json.loads(manifest.read_bytes())
        saved['files'][self.card(2)['uuid'] + '.webp']['url'] = 'https://example.invalid/old'
        manifest.write_bytes(self.site.encode(saved))
        with patch.object(self, 'webp', return_value=self.webp('green')):
            self.refresh(downloads=[2], renders=[2])
        self.check(0)

    def test_incremental_package(self):
        self.exercise_refresh()

    def test_incremental_managed(self):
        self.managed = True
        self.exercise_refresh()

    def test_resume_keeps_rejected_picture_rejected(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        (self.cache / 'card-art' / (self.cards[2]['uuid'] + '.webp')).write_bytes(self.webp('blue'))
        with patch.object(self.art, 'FetchImage', return_value=Mock(requests=1, side_effect=KeyboardInterrupt)):
            with self.assertRaises(KeyboardInterrupt):
                prep.fetch_cards(self.dump, self.run, True)
        self.refresh(downloads=[2], renders=[])
        self.check(0)

    def test_archive_page_checksum_and_missing_archive(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        path = self.cache / 'cards/manifest.json'
        manifest = json.loads(path.read_bytes())
        manifest['sha256'][self.site.page_name(1)] = 'a' * 64
        path.write_bytes(self.site.encode(manifest))
        self.assertEqual(self.check(3)['list'], 'damaged')
        (path.parent / manifest['raw_archive']).unlink()
        self.assertEqual(self.check(3)['list'], 'missing')

    def test_no_selected_pictures_and_no_prepared_textures(self):
        self.cards = self.cards[:1]
        self.refresh(downloads=[], renders=[])
        self.assertIsNone(self.check(0)['prepared'])

    def test_refresh_verify_and_check_new_with_series_gap_and_skipped_uuid(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        path = self.cache / 'cards/manifest.json'
        manifest = json.loads(path.read_bytes())
        for field in ('unknown_series', 'skipped_cards'):
            manifest.pop(field)
        path.write_bytes(self.site.encode(manifest))
        self.check(0)

        self.series.extend([dict(name='2026 Topps Update Series Baseball', series_id=10073),
                            dict(name='Milestone', series_id=10022)])
        self.cards.extend(self.card(i) for i in range(3, 100))
        self.cards[3]['series'] = '2026 Topps Chrome Update Series Baseball'
        self.cards[4]['series'] = 'Future Series'
        self.cards[5].pop('uuid')
        self.cards[5].pop('baked_img_lg')
        added = [i for i in range(3, 100) if i != 5]
        self.refresh(downloads=added, renders=added)
        result = self.check(0)
        self.assertEqual((result['cards'], result['pictures']['present'], result['prepared']), (99, 98, 'ok'))
        probe = self.check(0, '--check-new-cards')
        self.assertEqual((probe['new_cards'], probe['series_changed']), (0, False))
        self.refresh(downloads=[], renders=[])
        self.cards.append(self.card(100))
        self.assertEqual(self.check(3, '--check-new-cards')['new_cards'], 1)

        manifest = json.loads(path.read_bytes())
        manifest['skipped_cards'][0]['row'] = 1
        path.write_bytes(self.site.encode(manifest))
        self.assertEqual(self.check(3)['list'], 'damaged')

    def test_managed_cache_skips_invalid_rating_before_picture_lookup(self):
        self.managed = True
        self.cards = [self.card(i) for i in range(100)]
        self.cards[-1].update(speed=256, baked_img_lg='invalid')
        self.refresh(downloads=range(1, 99), renders=range(1, 99))
        self.assertEqual(self.check(0)['cards'], 99)
        self.assertEqual(self.check(0, '--check-new-cards')['new_cards'], 0)

    def test_check_new_count_series_and_request_limit(self):
        self.refresh(downloads=[1, 2], renders=[1, 2])
        date = self.check(0)['list_date']
        for total in (3, 7, 2):
            self.cards = [self.card(i) for i in range(total)]
            result = self.check(3 if total > 3 else 0, '--check-new-cards')
            self.assertEqual(result, dict(schema=1, local_cards=3, remote_cards=total,
                                          new_cards=max(0, total - 3), local_list_date=date, series_changed=False))
            self.assertEqual(len(self.requests), 3 if total > 2 else 2)
            self.fetch.assert_called_with(attempts=1)
        self.managed = True
        self.cards.append(self.card(2))
        self.series.append(dict(name='New', series_id=2))
        self.assertTrue(self.check(3, '--check-new-cards')['series_changed'])
        self.fetch.return_value = Mock(side_effect=OSError('offline'))
        self.check(1, '--check-new-cards')

    def test_details_cap_and_cancellation(self):
        self.cards = [self.card(i) for i in range(202)]
        prep.fetch_cards(self.dump, self.run, False)
        result = self.check(3)
        self.assertTrue(result['items_truncated'])
        self.assertEqual(len(result['items']), 200)
        self.assertEqual(result['pictures']['missing'], 201)
        with patch.object(self.site, 'mapping_report', side_effect=KeyboardInterrupt):
            self.check(1)


if __name__ == '__main__':
    unittest.main()
