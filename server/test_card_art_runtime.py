import asyncio
import io
import itertools
import json
import ssl
import struct
import unittest
from unittest.mock import patch
from hashlib import md5
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from card_art_runtime import ArtBundle, Binding, fallback_uuids, package_card, publisher_texture, web_binding
from dd import DiamondDynasty, load_catalogue, load_players
from dd_economy import give_item
from olserver import CERTS, ROSTER_SOURCE, handle_https, server_context, service_reply
from test_card_import26 import sample_card


UUID = 'd65d49940d286531a8dc19b84a93581d'
WEBP = bytes.fromhex('5249464612000000574542505650384c050000002f0000000000')


def write_portrait(root, stem, pixel_byte):
    folder = root / 'PS5/UI/ART/ACTIONSHOTS'
    folder.mkdir(parents=True, exist_ok=True)
    header = bytearray(448)
    header[:8] = b'TX12PS5\0'
    header[0x30:0x30+len(stem)] = stem.encode('ascii')
    struct.pack_into('<IHH', header, 0x80, 98304, 372, 512)
    struct.pack_into('<III', header, 0x154, 448, 256, 5)
    (folder / (stem + '.TEX')).write_bytes(header + bytes([pixel_byte]) * 98304)


class CardArtRuntimeTest(unittest.TestCase):
    def test_wbc_local_editions_use_mounted_series_art_before_and_after_grant(self):
        import dd_programs as programs
        from dd_shop_local import LOCAL_EDITIONS

        expected = {
            'Cal Raleigh': ('WBC_SEA_RALEIGH_CAL', 66789, 4),
            'Bobby Witt Jr.': ('WBC_KC_WITTJR_BOBBY', 66788, 4),
            'Alex Bregman': ('WBC_CHC_BREGMAN_ALEX', 66800, 4),
            'Eddie Rosario': ('WBC_FA_ROSARIO_EDDIE', 68843, 4),
            'Hyun-Jin Ryu': ('WBC_FA_RYU_HYUNJIN', 68869, 4),
        }
        root = Path(self.enterContext(TemporaryDirectory()))
        live = root / 'CROSS/LIVE'
        live.mkdir(parents=True)
        for handle, identifier, _ in expected.values():
            (live / f'AS_{handle}_{identifier}.WEBP').write_bytes(WEBP)
        art = ArtBundle.load(root, app0=root, coverage=root / 'missing.csv')
        players = load_players(ROSTER_SOURCE, include_non_mlb=True)
        roster = {edition.roster_item - 100000: Binding('ROSTER', None, 0)
                  for edition in LOCAL_EDITIONS.values()}
        ryu = programs.wbc_card('Hyun-Jin Ryu', 86)

        def open_profile():
            dd = DiamondDynasty(root / 'profile.json', load_catalogue(ROSTER_SOURCE, records=[]))
            dd.bind_card_art({}, roster)
            dd.bind_reward_metadata([], players.values(), roster,
                                    {ryu.value.catalogue_uuid: Binding('OTHER', 12, 4)},
                                    mounted_art=art.mounted_rewards)
            return dd

        def face(row):
            return row.get('actionshot_handle'), int(row.get('actionshot_id')), int(row.get('border_style'))

        dd = open_profile()
        dd.reply('arena_team.create', dict(name='Local'))
        challenges = ET.fromstring(dd.reply('arena_mini_season.view_challenges', {}))
        mini = challenges.find("challenge[@name='World Baseball Classic']")
        self.assertEqual(mini.get('texture'), 'ICON_WBC26_LG')
        previews = {row.get('name'): row for row in mini.findall('missions/mission/item')}
        program = ET.fromstring(dd.reply('program.view', dict(program_id=programs.WBC99)))
        previews['Eddie Rosario'] = program.find(".//reward[@level='8']/item")
        state = dd.state.copy()
        for name, binding in expected.items():
            with self.subTest(preview=name):
                self.assertEqual(face(previews[name]), binding)
            reward = programs.wbc_card(name, int(previews[name].get('rank')))
            item, _ = programs.grant(dd, state, reward)
            self.assertEqual(item, int(previews[name].get('id')))
            if name != 'Hyun-Jin Ryu':
                with self.subTest(grant=name):
                    self.assertEqual(dd.cards[item].art, binding)
        dd.save(state)
        dd = open_profile()
        for name, binding in expected.items():
            with self.subTest(restored=name):
                item = int(previews[name].get('id'))
                detail = ET.fromstring(dd.reply('inventory.view_item', dict(item_id=item))).find('player')
                self.assertEqual(face(detail), binding)
                if name != 'Hyun-Jin Ryu':
                    self.assertEqual(dd.cards[item].art, binding)

    def test_local_milestones_keep_roster_art_when_only_other_series_or_clubs_match(self):
        from dd_shop_local import ACUNA_UUID, LOCAL_EDITIONS, TURNER_UUID

        root = Path(self.enterContext(TemporaryDirectory()))
        live = root / 'CROSS/LIVE'
        live.mkdir(parents=True)
        for stem in ('AW_ATL_ACUNAJR_RONALD', 'AS_PHI_TURNER_TREA', 'MS_LAD_TURNER_TREA'):
            (live / f'AS_{stem}_42.WEBP').write_bytes(WEBP)
        art = ArtBundle.load(root, app0=root, coverage=root / 'missing.csv')
        dd = DiamondDynasty(root / 'profile.json', load_catalogue(ROSTER_SOURCE, records=[]))
        roster = {16644: Binding('ACUNAJR_RONALD', None, 0), 15887: Binding('TURNER_TREA', None, 0)}
        dd.bind_card_art({}, roster)
        dd.bind_reward_metadata([], (), roster, {}, mounted_art=art.mounted_rewards)
        for uuid in (ACUNA_UUID, TURNER_UUID):
            edition = LOCAL_EDITIONS[uuid]
            card = dd.make_local_edition(edition)
            self.assertEqual(card.art, dd.cards[edition.roster_item].art)
            self.assertEqual(card.art[0], roster[card.player_id].handle)

    def test_publisher_picture_rebuild_keeps_the_game_texture_name_and_dimensions(self):
        from PIL import Image

        original = io.BytesIO()
        Image.new('RGB', (30, 40), 'red').save(original, 'WEBP')
        with ZipFile(io.BytesIO(publisher_texture(UUID, original.getvalue()))) as archive:
            self.assertEqual(archive.namelist(), [web_binding(UUID).name + '.webp'])
            with Image.open(io.BytesIO(archive.read(archive.namelist()[0]))) as image:
                self.assertEqual(image.size, (256, 256))

    def test_seed_cache_matches_native_filename_and_keeps_other_index_entries(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            art = root / 'card-art'
            download = root / 'download0'
            download.mkdir()
            index = download / 'TEXTURE_CACHE.XML'
            index.write_text('<files><file name="icon_cotw" id="0" md5=""/></files>', encoding='ascii')
            uuid = 'ecfb6c71023b8dce7c8a12901f4f7524'
            package_card(art, uuid, WEBP)
            bundle = ArtBundle.load(art, coverage=root / 'missing.csv')
            cached = download / 'UI_DOWNLOAD' / 'CACHE_0009DFF2'
            self.assertEqual(bundle.seed_cache(download), 1)
            self.assertEqual(cached.read_bytes(), (art / f'{uuid}.zip').read_bytes())
            rows = {row.get('name'): row.attrib for row in ET.parse(index).getroot()}
            self.assertEqual(rows['icon_cotw'], dict(name='icon_cotw', id='0', md5=''))
            texture = ET.fromstring(bundle.textures).find('texture')
            self.assertEqual(rows[texture.get('name')],
                             {key: texture.get(key) for key in ('name', 'id', 'md5')})
            before = (cached.stat().st_mtime_ns, index.stat().st_mtime_ns)
            self.assertEqual(bundle.seed_cache(download), 0)
            self.assertEqual((cached.stat().st_mtime_ns, index.stat().st_mtime_ns), before)
            original = cached.read_bytes()
            cached.write_bytes(bytes([original[0] ^ 1]) + original[1:])
            self.assertEqual(bundle.seed_cache(download), 1)
            self.assertEqual(cached.read_bytes(), original)
            cached.unlink()
            self.assertEqual(bundle.seed_cache(download), 1)
            self.assertEqual(cached.read_bytes(), (art / f'{uuid}.zip').read_bytes())

    def test_seed_cache_keeps_unreadable_index_for_native_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            package_card(root, UUID, WEBP)
            bundle = ArtBundle.load(root)
            index = root / 'TEXTURE_CACHE.XML'
            index.write_bytes(b'<files>')
            with self.assertRaises(ET.ParseError):
                bundle.seed_cache(root)
            self.assertEqual(index.read_bytes(), b'<files>')
            self.assertFalse((root / 'UI_DOWNLOAD').exists())

    def test_reviewed_portrait_zip_keeps_native_live_border_and_separate_texture(self):
        live = 'deab5caf2dc94776c992f7fec5e2fe62'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            package_card(root, live, WEBP)
            package_card(root, live, WEBP, live_portrait=True)
            with self.assertRaisesRegex(ValueError, 'unreviewed Live portrait'):
                package_card(root, UUID, WEBP, live_portrait=True)
            bundle = ArtBundle.load(root, active={live})
            self.assertEqual(len(bundle.downloads), 1)
            self.assertEqual(bundle.bindings[live].border_style, 0)
            texture = ET.fromstring(bundle.textures).find('texture')
            self.assertEqual(texture.get('name'), bundle.bindings[live].name)
            self.assertIn('-live-', texture.get('content_url'))
            (root / f'{live}-live.zip').write_bytes(b'invalid')
            bundle = ArtBundle.load(root, active={live}, log=lambda message: None)
            self.assertEqual(bundle.bindings[live].border_style, 4)
            self.assertNotEqual(bundle.bindings[live].name, texture.get('name'))

    def test_reviewed_tex_alias_requires_the_expected_roster_id_and_payload(self):
        heyward = '38287f1a7cc04a5bcdb0b3293bdb221c'
        hamel = 'c00ee324eb592491104add2a49780ca1'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / 'coverage.csv'
            index.write_text(
                'uuid,roster_player_id,series,art_source,disc_path,shared_publisher_base\n'
                f'{heyward},14154,Live,publisher_placeholder,,1\n'
                f'{hamel},12345,Live,publisher_placeholder,,1\n', encoding='utf-8')
            write_portrait(root, 'ACTIONGENERIC', 1)
            write_portrait(root, 'HEYWARD_JASON', 2)
            write_portrait(root, 'HAMEL_DOMINIC', 2)
            identities = [SimpleNamespace(player_id=player, first='Jason', last='Heyward')
                          for player in (14154, 16832)]
            bundle = ArtBundle.load(root, app0=root, coverage=index, identities=identities)
            self.assertEqual(set(bundle.bindings), {heyward})
            self.assertEqual(bundle.bindings[heyward].handle, 'HEYWARD_JASON')
            write_portrait(root, 'HEYWARD_JASON', 1)
            bundle = ArtBundle.load(root, app0=root, coverage=index, identities=identities)
            self.assertFalse(bundle.bindings)

    def test_shared_website_silhouette_can_use_unique_mounted_webp(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / 'coverage.csv'
            index.write_text(
                'uuid,roster_player_id,series,art_source,disc_path,shared_publisher_base\n'
                f'{UUID},1,Live,publisher_placeholder,,1\n'
                f'{"a"*32},2,Live,publisher_placeholder,,1\n', encoding='utf-8')
            live = root / 'CROSS/LIVE'
            live.mkdir(parents=True)
            (live / 'AS_PLAYER_SAMPLE_42.WEBP').write_bytes(WEBP)
            (live / 'AS_NAME_COMMON_43.WEBP').write_bytes(WEBP)
            identities = [SimpleNamespace(player_id=1, first='Sample', last='Player'),
                          SimpleNamespace(player_id=2, first='Common', last='Name'),
                          SimpleNamespace(player_id=3, first='Common', last='Name')]
            bundle = ArtBundle.load(root / 'packages', app0=root, coverage=index, identities=identities)
            self.assertEqual(set(bundle.bindings), {UUID})
            self.assertEqual(bundle.bindings[UUID].name, 'as_PLAYER_SAMPLE_42')
            self.assertEqual(bundle.bindings[UUID].border_style, 0)
            self.assertFalse(bundle.downloads)

    def test_stock_live_cards_use_real_tex_or_the_matching_website_zip(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / 'coverage.csv'
            index.write_text(
                'uuid,roster_player_id,series,art_source,disc_path,shared_publisher_base\n'
                f'{UUID},1,Live,disc_portrait_candidate,PS5/UI/ART/ACTIONSHOTS/NEWCOMB_SEAN.TEX,0\n'
                f'{"a"*32},2,Live,disc_portrait_candidate,PS5/UI/ART/ACTIONSHOTS/GURRIELJR_LOURDES.TEX,0\n'
                f'{"b"*32},3,Live,disc_portrait_candidate,PS5/UI/ART/ACTIONSHOTS/MISSING_TEX.TEX,0\n',
                encoding='utf-8')
            write_portrait(root, 'ACTIONGENERIC', 1)
            write_portrait(root, 'NEWCOMB_SEAN', 1)
            write_portrait(root, 'GURRIELJR_LOURDES', 2)
            package_card(root, UUID, WEBP)
            package_card(root, 'a' * 32, WEBP)
            self.assertEqual(fallback_uuids(index, app0=root), [UUID, 'b' * 32])
            roster = [SimpleNamespace(player_id=1, first='Sean', last='Newcomb'),
                      SimpleNamespace(player_id=2, first='Lourdes', last='Gurriel Jr.')]
            bundle = ArtBundle.load(root, app0=root, coverage=index, roster=roster)
            self.assertEqual(len(bundle.downloads), 1)
            self.assertEqual(bundle.roster_bindings[1], bundle.bindings[UUID])
            self.assertEqual(bundle.roster_bindings[2].handle, 'GURRIELJR_LOURDES')
            self.assertIsNone(bundle.roster_bindings[2].id)

    def test_coverage_selects_only_playable_distinct_fallbacks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / 'disc-coverage.csv'
            index.write_text(
                'uuid,roster_player_id,series,art_source,disc_path,shared_publisher_base\n'
                f'{UUID},1,Live,website_face,,0\n'
                f'{"a"*32},2,Topps Now,disc_face,CROSS/LIVE/AS_TN_SAMPLE_PLAYER_42.WEBP,0\n'
                f'{"b"*32},3,Live,disc_portrait_candidate,PS5/UI/ART/ACTIONSHOTS/SAMPLE_PLAYER.TEX,0\n'
                f'{"c"*32},4,Live,publisher_placeholder,,1\n'
                f'{"e"*32},,Live,website_face,,0\n'
                f'{"f"*32},5,Live,disc_face,../../AS_ESCAPE_4.WEBP,0\n', encoding='utf-8')
            for asset in ('CROSS/LIVE/AS_TN_SAMPLE_PLAYER_42.WEBP', 'PS5/UI/ART/ACTIONSHOTS/SAMPLE_PLAYER.TEX'):
                target = root / asset
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            write_portrait(root, 'SAMPLE_PLAYER', 2)
            self.assertEqual(fallback_uuids(index), [UUID])
            bundle = ArtBundle.load(root / 'packages', app0=root, coverage=index)
            self.assertEqual(set(bundle.bindings), {'a'*32, 'b'*32})
            special = bundle.bindings['a'*32]
            portrait = bundle.bindings['b'*32]
            self.assertEqual((special.name, special.border_style), ('as_TN_SAMPLE_PLAYER_42', 4))
            self.assertEqual((portrait.handle, portrait.id, portrait.border_style), ('SAMPLE_PLAYER', None, 0))
            self.assertFalse(bundle.downloads)
            self.assertEqual(bundle.textures, '')

    def test_corrupt_or_unmapped_zip_is_omitted(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / f'{UUID}.zip').write_bytes(b'invalid')
            package_card(root, 'a' * 32, WEBP)
            messages = []
            bundle = ArtBundle.load(root, active={UUID}, log=messages.append)
            self.assertFalse(bundle.bindings)
            self.assertFalse(bundle.downloads)
            self.assertEqual(len(messages), 1)

    def test_a_slow_drive_is_told_apart_from_a_server_that_hangs(self):
        with TemporaryDirectory() as directory:
            root, messages = Path(directory), []
            for letter in 'abcd':
                package_card(root, letter * 32, WEBP)
            clock = itertools.count(0, 15)      # every look at the clock is 15 seconds later
            with patch('card_art_runtime.time.monotonic', lambda: next(clock)):
                bundle = ArtBundle.load(root, log=messages.append)
                bundle.seed_cache(root / 'download', messages.append)
            self.assertEqual(len(bundle.downloads), 4)
            self.assertEqual(messages, ['card art: 1 of 4 pictures read', 'card art: 3 of 4 pictures read',
                                        'card art: 1 of 4 pictures in the cache', 'card art: 3 of 4 pictures in the cache'])
            self.assertEqual(len(list((root / 'download' / 'UI_DOWNLOAD').iterdir())), 4)

    def test_inventory_and_detail_keep_the_same_card_texture(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalogue = root / 'items.json'
            catalogue.write_text(json.dumps([sample_card(uuid=UUID, name='Aaron Judge', series='Spotlight',
                series_id=10047, team='Yankees', team_short_name='NYY', display_position='RF',
                height='6\'7"', locations=['THE SHOW PACK'])]), encoding='utf-8')
            dd = DiamondDynasty(root / 'state.json', load_catalogue(ROSTER_SOURCE, imported_path=catalogue))
            dd.reply('arena_team.create', {})
            card = next(card for card in dd.cards.values() if card.imported is not None)
            give_item(dd.state, card.item)
            package_card(root, UUID, WEBP)
            dd.bind_card_art(ArtBundle.load(root).bindings)
            dd.save(dd.state)
            self.assertNotIn('art', dd.state['imported_cards'][str(card.item)])
            rows = ET.fromstring(dd.reply('inventory.view_collection',
                                         {'filter_series': 'Spotlight', 'filter_type': 'Mlb Player'}))
            inventory = rows.find('items/item')
            detail = ET.fromstring(dd.reply('inventory.view_item', {'item_id': card.item})).find('player')
            self.assertEqual(inventory.get('uuid'), UUID)
            for field in ('id', 'rank', 'actionshot_handle', 'actionshot_id', 'border_style', 'quantity', 'no_sell'):
                self.assertEqual(inventory.get(field), detail.get(field))
            self.assertNotEqual(detail.get('actionshot_handle'), 'ACTIONGENERIC')
            self.assertIn('ovr|', detail.get('attribute_names'))

    def test_login_texture_and_download_agree(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            package_card(root, UUID, WEBP)
            bundle = ArtBundle.load(root)
            art = bundle.bindings[UUID]
            response = service_reply('mlb_login.post_update', art=bundle)
            texture = ET.fromstring(response).find('.//textures/texture')
            self.assertEqual(texture.get('name'), f'as_{art.handle}_{art.id}')
            url = texture.get('content_url')
            self.assertTrue(url.startswith('https://localhost:10443/'))
            body = bundle.downloads[url.removeprefix('https://localhost:10443')]
            self.assertEqual(texture.get('md5'), md5(body, usedforsecurity=False).hexdigest())
            with ZipFile(io.BytesIO(body)) as archive:
                self.assertEqual(archive.namelist(), [texture.get('name') + '.webp'])
                self.assertEqual(archive.read(archive.namelist()[0]), WEBP)


class CardArtHttpsTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_registered_texture_zip_is_served(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            package_card(root, UUID, WEBP)
            bundle = ArtBundle.load(root)
            [route] = bundle.downloads
            web = await asyncio.start_server(
                lambda reader, writer: handle_https(reader, writer, lambda msg: None, bundle.downloads),
                '127.0.0.1', 0, ssl=server_context(),
            )
            trust = ssl.create_default_context(cafile=str(CERTS / 'ca.pem'))
            async with web:
                for suffix, status in (('', b'200 OK'), ('-missing', b'404 Not Found')):
                    reader, writer = await asyncio.open_connection(
                        '127.0.0.1', web.sockets[0].getsockname()[1], ssl=trust, server_hostname='localhost')
                    try:
                        writer.write(f'GET {route}{suffix} HTTP/1.1\r\nHost: localhost\r\n\r\n'.encode('ascii'))
                        await writer.drain()
                        header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 2)
                        self.assertIn(status, header)
                        body = await asyncio.wait_for(reader.read(), 2)
                        self.assertEqual(body, b'{}' if suffix else bundle.downloads[route])
                    finally:
                        writer.close()
                        await writer.wait_closed()
