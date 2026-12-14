"""Exercise BBMODS1 with synthetic Show 26 roster tables only."""

import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
import zipfile

import olserver as ol
from dd_economy import GURRIEL


LIVE = 'LIVE_ROSTERS'
DEFAULT = 'DEFAULT_ROSTERS'
STATS = 'FRONTEND/STATS/'
HEADER = b'LE90' + struct.pack('<I', 6) + b'[DESC][DATA]'


def players(first):
    # A full starter squad lets the real DD catalogue builder run without disc assets.
    profiles = bytearray()
    attributes = bytearray()
    positions = [6, *range(1, 9), *range(1, 6), *([0] * 13)]
    for index, position in enumerate(positions):
        profile = bytearray(261)
        struct.pack_into('<H', profile, 32, index or GURRIEL - 100000)
        struct.pack_into('<16s16s', profile, 38, first, b'Example')
        profile[88] = position
        profiles.extend(profile)
        ratings = bytearray(78)
        ratings[3] = 68
        ratings[40] = 80 if index < len(positions) - 8 else 10
        attributes.extend(ratings)
    count = len(positions)
    return HEADER + b''.join(struct.pack('<16sI', name, count) + data for name, data in (
        (b'PLR_PROFS', profiles), (b'D_PLAYER_ACC', bytes(86 * count)),
        (b'D_PLAYER_APP', bytes(241 * count)), (b'PLR_ATT', attributes),
    )) + struct.pack('<16sI', b'D_COACH_PROF', 0)


class RosterOverlayTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = self.root / 'app0'
        self.stats = self.app / STATS
        self.stats.mkdir(parents=True)
        self.manifest = self.root / 'mods' / '.session'
        self.pack = self.manifest.parent / 'Pack'
        self.pack.mkdir(parents=True)
        self.replacement = self.pack / 'new'
        self.replacement.write_bytes(HEADER + b'custom')
        (self.pack / 'dir').mkdir()
        for _, names in ol.ROSTERS.values():
            for name in names:
                (self.stats / name).write_bytes(HEADER + name.encode())
        self.logs = []
        self.enterContext(patch.dict(os.environ, {'BB_MODS_MANIFEST': str(self.manifest)}))

    def write(self, records):
        self.manifest.write_bytes(b'BBMODS1\r\n' + records.encode())

    def prepare(self):
        self.logs.clear()
        return ol.prepare_rosters(self.stats, self.logs.append)

    def served(self, kind):
        metadata, downloads = self.prepare()
        data = downloads[ol.roster_route(kind)]
        reply = ol.service_reply('content_update.latest', json.dumps({'content_update_type': kind}), metadata)
        attrs = ET.fromstring(reply).find('response/content_update').attrib
        self.assertEqual(attrs['md5'], hashlib.md5(data, usedforsecurity=False).hexdigest())
        self.assertEqual(int(attrs['size']), len(data))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            bundle = archive.read(ol.ROSTERS[kind][0])
        sizes = struct.unpack_from('<III', bundle)
        tables = []
        offset = 12
        for size in sizes:
            tables.append(bundle[offset:offset + size])
            offset += size
        self.assertEqual(offset, len(bundle))
        return attrs, tables

    def test_unset_empty_and_header_only_keep_exact_stock_responses(self):
        self.write('')
        for value in (None, '', str(self.manifest)):
            with self.subTest(value=value):
                if value is None:
                    os.environ.pop('BB_MODS_MANIFEST')
                else:
                    os.environ['BB_MODS_MANIFEST'] = value
                metadata, downloads = self.prepare()
                for slot, kind in enumerate(ol.ROSTERS, 1):
                    stock = ol.build_roster(kind, self.stats)
                    self.assertEqual(downloads[ol.roster_route(kind)], stock)
                    self.assertEqual(metadata[kind], ol.roster_reply(kind, stock))
                    self.assertEqual(ET.fromstring(metadata[kind]).find('response/content_update').get('id'), str(slot))
                self.assertFalse(any('[mods]' in line for line in self.logs))

    def test_file_replace_and_content_change_then_removal(self):
        self.write('')
        stock, _ = self.served(DEFAULT)
        self.write('F\tfrontend/stats/players.bin\tpack/NEW')
        first, tables = self.served(DEFAULT)
        self.assertEqual(tables[0], self.replacement.read_bytes())
        self.assertEqual(first, self.served(DEFAULT)[0])
        self.assertEqual(self.served(LIVE)[0]['id'], '1')
        self.replacement.write_bytes(HEADER + b'edited')
        second, _ = self.served(DEFAULT)
        for key in ('id', 'md5', 'uuid'):
            self.assertEqual(len({stock[key], first[key], second[key]}), 3)
        os.environ.pop('BB_MODS_MANIFEST')
        self.assertEqual(self.served(DEFAULT)[0], stock)

    def test_redirect_reads_original_and_later_record_wins(self):
        self.write(f'F\t{STATS}PLAYERS.BIN\tPack/new\n'
                   f'F\t{STATS}STATS_LIVE.BIN\tPack/new\n'
                   f'R\t{STATS}STATS_LIVE.BIN\t{STATS}players.bin\n')
        self.assertEqual(self.served(LIVE)[1][2], (self.stats / 'PLAYERS.BIN').read_bytes())

    def test_directory_priority_merge_and_child_override(self):
        (self.app / 'Other').mkdir()
        (self.app / 'Other/players.bin').write_bytes(HEADER + b'folder')
        self.write(f'F\t{STATS}players.bin\tPack/new\nR\tfrontend/stats\tOther\n'
                   f'F\t{STATS}rosters.bin\tPack/new\n')
        self.assertEqual(self.served(DEFAULT)[1], [
            HEADER + b'folder', HEADER + b'custom', HEADER + b'STATS.BIN'])

    @unittest.skipUnless(os.name == 'nt', 'Windows prepared run')
    def test_prepared_stats_junction_uses_original_app0(self):
        from _winapi import CreateJunction

        run = self.root / 'run'
        prepared = run / 'app0' / STATS
        prepared.parent.mkdir(parents=True)
        CreateJunction(str(self.stats), str(prepared))
        (run / 'preview26.json').write_text(json.dumps({'inputs': {'dump': str(self.app)}}))
        self.stats = prepared
        self.write(f'R\t{STATS}PLAYERS.BIN\t{STATS}players_live.bin')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS_LIVE.BIN')
        CreateJunction(str(self.pack), str(self.app / 'Other'))
        self.write(f'F\t{STATS}PLAYERS.BIN\tPack/new\nR\tunrelated\tOther/new')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')
        self.assertTrue(any(line.startswith('[mods] rejected:') for line in self.logs))

    def test_malformed_even_unrelated_record_rejects_everything_once(self):
        good = f'BBMODS1\nF\t{STATS}PLAYERS.BIN\tPack/new\n'.encode()
        for data in (b'', b'BBMODS2\n', good + b'\n', good + b'F\tbad\tPack/new\textra',
                     good + b'F\tbad\tPack', good + b'F\tbad\tPack/new\x00',
                     good + b'R\tbad\t../outside', good + b'F\tbad\tPack/absent',
                     good + b'R\t\xff\tFRONTEND', good + b'F\tbad\t.hidden/new',
                     good + b'F\tbad\tPack/dir', good + b'R\tCON.txt\tFRONTEND',
                     good + b'R\tX\\file\tFRONTEND', good + b'R\t/a\tFRONTEND',
                     good + b'R\t' + ('é' * 120 + '/' + 'é' * 120).encode() + b'\tFRONTEND'):
            with self.subTest(data=data[:80]):
                self.manifest.write_bytes(data)
                self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')
                self.assertEqual(sum(line.startswith('[mods] rejected:') for line in self.logs), 1)

    def test_manifest_limits(self):
        dest = 'a' * 239 + '/' + 'b' * 240
        self.write(f'R\t{dest}\tFRONTEND\n' * 4095 + f'F\t{STATS}players.bin\tPack/new\n')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'custom')
        with self.manifest.open('ab') as out:
            out.write(b'R\textra\tFRONTEND\n')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')
        self.assertEqual(sum(line.startswith('[mods] rejected:') for line in self.logs), 1)

    def test_effective_hash_for_any_path_and_missing_source_fallback(self):
        (self.app / 'FLUX').mkdir()
        (self.app / 'FLUX/data').write_bytes(b'base')
        self.write('F\tFLUX/data\tPack/new\n')
        rules = ol.load_roster_overlay(self.manifest, self.app, self.logs.append)
        for expected in (self.replacement.read_bytes(), b'base'):
            self.assertEqual(ol.read_effective_file(self.app, 'FLUX/data', rules, self.logs.append),
                             (expected, hashlib.sha256(expected).hexdigest()))
            self.replacement.unlink(missing_ok=True)
        with self.assertRaises(ValueError):
            ol.read_effective_file(self.app, '../other', rules, self.logs.append)

    def test_invalid_table_or_oversize_uses_stock(self):
        self.write(f'F\t{STATS}PLAYERS.BIN\tPack/new')
        for data in (b'invalid', HEADER + bytes(100)):
            self.replacement.write_bytes(data)
            with patch.object(ol, 'ROSTER_MAX_BYTES', 64):
                self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')

    def test_link_refused_at_startup_and_on_redirect_read(self):
        other = self.app / 'Other'
        other.mkdir()
        link = other / 'PLAYERS.BIN'
        try:
            link.symlink_to(self.replacement)
        except OSError as error:
            self.skipTest(str(error))
        self.write(f'F\t{STATS}PLAYERS.BIN\tPack/new\nR\tunrelated\tOther/PLAYERS.BIN')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')
        self.assertTrue(any(line.startswith('[mods] rejected:') for line in self.logs))
        self.write('R\tFRONTEND/STATS\tOther')
        self.assertEqual(self.served(DEFAULT)[1][0], HEADER + b'PLAYERS.BIN')

    def test_dd_uses_stock_catalogue_while_live_zip_changes(self):
        (self.stats / 'PLAYERS_LIVE.BIN').write_bytes(players(b'Stock'))
        self.replacement.write_bytes(players(b'Edited'))
        self.write(f'F\t{STATS}PLAYERS_LIVE.BIN\tPack/new')
        self.assertEqual(self.served(LIVE)[1][0], players(b'Edited'))
        # Stop at art preparation, before any network or save activity.
        with (
            patch.object(ol, 'load_card_records', return_value=[]),
            patch.object(ol, 'load_clubs') as clubs,
            patch.object(ol, 'DiamondDynasty', return_value=Mock(cards={}, local_cards={})) as dd,
            patch.object(ol.ArtBundle, 'load', side_effect=RuntimeError('stop before binding')) as art,
            patch('builtins.print'),
            self.assertRaisesRegex(RuntimeError, 'stop before binding'),
        ):
            asyncio.run(ol.run(roster_source=self.stats))
        self.assertEqual(dd.call_args.args[1][0][GURRIEL].first, 'Stock')
        self.assertEqual(clubs.call_args.args[0], self.stats)
        self.assertEqual(art.call_args.kwargs['app0'], self.app)
        self.assertEqual({card.first for card in art.call_args.kwargs['identities']}, {'Stock'})


if __name__ == '__main__':
    unittest.main()
