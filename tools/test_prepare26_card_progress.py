from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import prepare26


class CardProgressTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.object(sys, 'path', [str(prepare26.SERVER), *sys.path]))
        import card_art26
        import card_import26

        self.art = self.root / 'art'
        self.art.mkdir()
        self.ids = [letter * 32 for letter in 'abcd']
        urls = {uuid: f'{card_art26.IMAGE_ROOT}{uuid}-baked-lg.webp' for uuid in self.ids}
        cards = [
            dict(uuid=uuid, type='mlb_card', name=f'Player {i}', team='Mets',
                 team_short_name='NYM', display_position='CF', rarity='Diamond',
                 ovr=90, series='Live', set_name='CORE', baked_img_lg=urls[uuid])
            for i, uuid in enumerate(self.ids)
        ]
        responses = {
            card_import26.META_URL: dict(series=[dict(name='Live', series_id=1)], sets=['CORE']),
            **{card_import26.ITEMS_URL.format(page=page): dict(
                page=page, per_page=2, total_pages=2, items=cards[start:start + 2])
               for page, start in [(1, 0), (2, 2)]},
        }
        self.pictures = {urls[self.ids[1]]: self.webp(20), urls[self.ids[2]]: self.webp(24)}
        self.enterContext(patch.object(
            card_import26, 'Fetch', return_value=lambda url: json.dumps(responses[url]).encode(),
        ))
        self.enterContext(patch.object(card_art26, 'FetchImage', return_value=self.fetch_picture))
        self.enterContext(patch.object(card_import26, 'CARD_ROOT', self.root / 'cards'))
        self.enterContext(patch.object(card_art26, 'ART_ROOT', self.art))
        self.enterContext(patch.object(card_art26, 'MIN_FREE', 0))
        self.enterContext(patch.object(prepare26, 'ROOT', self.root))
        self.enterContext(patch.object(card_import26, 'write_mapping_report', return_value=dict(
            mapped=3, rows=[dict(uuid=uuid, roster_player_id=i) for i, uuid in enumerate(self.ids[:3], 1)]
            + [dict(uuid=self.ids[3], reason='unmapped')],
        )))
        self.enterContext(patch('carry_cards26.validate_webp'))
        self.package = self.enterContext(patch('carry_cards26.refresh_textures'))
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(redirect_stderr(io.StringIO()))
        (self.art / f'{self.ids[0]}.webp').write_bytes(self.webp(20))
        (self.art / f'{self.ids[1]}.webp').write_bytes(b'invalid cache entry')

    @staticmethod
    def webp(size):
        return b'RIFF' + (size - 8).to_bytes(4, 'little') + b'WEBPVP8 ' + bytes(size - 16)

    def fetch_picture(self, url):
        response = self.pictures[url]
        if isinstance(response, Exception):
            raise response
        return response

    def test_reports_exact_download_count_after_checking_cache(self):
        with patch.object(self.stdout, 'flush', wraps=self.stdout.flush) as flush:
            prepare26.fetch_cards(self.root / 'app0', self.root / 'run', art=True)

        self.assertEqual(self.stdout.getvalue(), '\n'.join([
            'import: page 1/2',
            'import: page 2/2',
            'import: reused 1 pictures',
            'import: pictures 0/2 0 bytes',
            'import: pictures 1/2 20 bytes',
            'import: pictures 2/2 44 bytes',
            'import: done 4 cards',
            '',
        ]))
        self.assertEqual(flush.call_count, 7)
        self.assertEqual(self.stderr.getvalue(), '')

    def test_all_cached_pictures_reports_zero_downloads(self):
        for uuid in self.ids[:3]:
            (self.art / f'{uuid}.webp').write_bytes(self.webp(20))
        self.pictures.clear()
        prepare26.fetch_cards(self.root / 'app0', self.root / 'run', art=True)

        self.assertEqual(self.stdout.getvalue(), '\n'.join([
            'import: page 1/2',
            'import: page 2/2',
            'import: reused 3 pictures',
            'import: pictures 0/0 0 bytes',
            'import: done 4 cards',
            '',
        ]))
        self.assertEqual(self.stderr.getvalue(), '')

    def test_picture_errors_go_to_stderr_and_do_not_report_done(self):
        url = next(iter(self.pictures))
        self.pictures[url] = ValueError('fake image fetch error')
        with self.assertRaisesRegex(ValueError, '1 failed and 0 pending'):
            prepare26.fetch_cards(self.root / 'app0', self.root / 'run', art=True)

        self.assertEqual(self.stdout.getvalue(), '\n'.join([
            'import: page 1/2',
            'import: page 2/2',
            'import: reused 1 pictures',
            'import: pictures 0/2 0 bytes',
            'import: pictures 1/2 24 bytes',
            '',
        ]))
        self.assertIn('fake image fetch error', self.stderr.getvalue())
        self.package.assert_not_called()

    def test_cards_only_finishes_after_catalogue(self):
        prepare26.fetch_cards(self.root / 'app0', self.root / 'run', art=False)

        self.assertEqual(self.stdout.getvalue(), 'import: page 1/2\nimport: page 2/2\nimport: done 4 cards\n')
        self.assertEqual(self.stderr.getvalue(), '')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows card import cache')
    def test_cards_target_shared_import_cache(self):
        from card_art26 import IMAGE_ROOT

        cache = self.root / 'import-cache'
        cache.mkdir()
        self.pictures[f'{IMAGE_ROOT}{self.ids[0]}-baked-lg.webp'] = self.webp(20)
        prepare26.fetch_cards(self.root / 'app0', self.root / 'run', art=True, import_cache=cache)
        self.assertTrue((cache / 'cards' / 'items-mlb_card.json').is_file())
        self.assertTrue((cache / 'card-art' / f'{self.ids[1]}.webp').is_file())
        self.assertFalse((self.root / 'cards').exists())
        self.package.assert_not_called()


if __name__ == '__main__':
    unittest.main()
