import asyncio
import hashlib
import io
import json
import os
import socket
import sys
import ssl
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import patch

import olserver as ol
from dd import DiamondDynasty, load_catalogue


class BindConflictTest(unittest.IsolatedAsyncioTestCase):
    async def test_bind_failure_reports_the_loopback_port_owner(self):
        with socket.socket() as listener:
            listener.bind((ol.BIND, 0))
            listener.listen()
            port = listener.getsockname()[1]
            with self.assertRaises(SystemExit) as raised:
                await ol.bind_listener(asyncio.start_server(lambda r, w: None, ol.BIND, port), port)
        pid = os.getpid() if sys.platform == 'win32' else 'unknown'
        self.assertEqual(str(raised.exception),
                         f'Another Show 26 local server is already running (PID {pid}, run folder unknown). '
                         'Close it, or end that process, then press Play again.')


class LoopbackTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.logs = []
        self.server = await ol.start_binary(self.logs.append, port=0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.addAsyncCleanup(self.close_server)

    async def close_server(self):
        self.server.close()
        await self.server.wait_closed()

    async def test_player_name_in_account_and_dd_profile(self):
        trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        for override, code, account_id, expected in (
            ('TestName26', ol.AUTH_CODE, ol.ACCOUNT_ID, 'TestName26'),
            ('Player', ol.AUTH_CODE, ol.ACCOUNT_ID, 'Player'),
            ('1<&bad', ol.AUTH_CODE, ol.ACCOUNT_ID, 'ScoutLocal'),
            ('', ol.AUTH_CODE, ol.ACCOUNT_ID, 'ScoutLocal'),
            ('TestName26', ol.AUTH_CODE + '-2', ol.ACCOUNT_ID + 1, 'ScoutLocal2'),
        ):
            with self.subTest(override=override, account=account_id):
                with patch.dict(os.environ, {'APS5_LOCAL_NP_NAME': override}):
                    server = await ol.start_binary(self.logs.append, port=0)
                async with server:
                    reader, writer = await asyncio.open_connection(ol.BIND, server.sockets[0].getsockname()[1],
                                                                   ssl=trust)
                    state = bytearray()

                    async def exchange(name, payload, response):
                        writer.write(ol.chunk(ol.frame(name, payload)))
                        await writer.drain()
                        message, reply = await asyncio.wait_for(ol.read_frame(reader, state), 2)
                        self.assertEqual(message, ol.IDS[response])
                        return ol.Reader(reply)

                    try:
                        await exchange('olAuthLoginPS5V2', ol.Writer().string(code), 'olAuthLoginResultV3')
                        ticket = await exchange('olAccountLoginRequest', b'', 'olAccountLoginResponse')
                        self.assertEqual((ticket.u8(), ticket.u64(), ticket.u64(), ticket.string()),
                                         (0, account_id, account_id, expected))
                        if code == ol.AUTH_CODE:
                            route = 'mlb_login.post_update'
                            reply = await exchange('olServiceRequest', ol.Writer().u32(1).string(route).string('{}'),
                                                   'olServiceResponse')
                            self.assertEqual((reply.u32(), reply.string()), (1, route))
                            profile = ET.fromstring(reply.string()).find('response/player_profile')
                            self.assertEqual((profile.get('player_id'), profile.get('player_name')),
                                             (str(account_id), expected))
                    finally:
                        writer.close()
                        await writer.wait_closed()

    async def test_show26_startup(self):
        self.assertEqual(len(ol.IDS), 162)
        self.assertEqual(ol.IDS['olUniversalProfileRegisterClient'], 0x11ec81fa)
        self.assertEqual(ol.IDS['olChallengeRequestMatchH2H'], 0xbac0a2be)
        trust = ssl.create_default_context(cafile=str(Path(ol.CERTS) / 'ca.pem'))
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port, ssl=trust)
        state = bytearray()

        async def send(name, body=b''):
            writer.write(ol.chunk(ol.frame(name, body)))
            await writer.drain()

        async def receive(expected):
            type_id, body = await asyncio.wait_for(ol.read_frame(reader, state), 2)
            self.assertEqual(type_id, ol.IDS[expected])
            return body

        try:
            await send('olAuthLoginPS5V2', ol.Writer().string(ol.AUTH_CODE))
            self.assertEqual((await receive('olAuthLoginResultV3'))[0], 1)
            await send('olAccountLoginRequest')
            self.assertEqual((await receive('olAccountLoginResponse'))[0], 0)
            await send('olQueryService')
            address = await receive('olServiceAnswer')
            self.assertEqual(address[1:5], bytes((127, 0, 0, 1)))
            self.assertEqual(struct.unpack_from('>H', address, 17)[0], self.port)
            await send('olServiceRegisterClient')
            await receive('olServerPing')
            await send('olClientPong')
            await send('olServiceRequest', ol.Writer().u32(9).string('policy.view').string(''))
            reply = ol.Reader(await receive('olServiceResponse'))
            self.assertEqual(reply.u32(), 9)
            self.assertEqual(reply.string(), 'policy.view')
            self.assertIn('is_accepted="true"', reply.string())
            self.assertTrue(any('policy.view' in line and 'bytes' in line for line in self.logs))
            self.assertFalse(any(ol.AUTH_CODE in line for line in self.logs))
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_storylines_routes_return_unavailable(self):
        trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port, ssl=trust)
        state = bytearray()
        try:
            routes = ('storylines.list_groups', 'storylines.view_progress', 'storylines.skip_episode', 'policy.view')
            for req_id, route in enumerate(routes, start=1):
                with self.subTest(route=route):
                    body = ol.Writer().u32(req_id).string(route).string('{}')
                    writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                    await writer.drain()
                    type_id, body = await asyncio.wait_for(ol.read_frame(reader, state), 2)
                    self.assertEqual(type_id, ol.IDS['olServiceResponse'])
                    reply = ol.Reader(body)
                    self.assertEqual((reply.u32(), reply.string()), (req_id, route))
                    result = ET.fromstring(reply.string())
                    if route == 'policy.view':
                        self.assertEqual(result.findtext('status/id'), '0')
                        self.assertEqual(result.find('response/policy').get('is_accepted'), 'true')
                    else:
                        self.assertEqual(result.findtext('status/id'), '1')
                        self.assertEqual(result.findtext('status/message'),
                                         'Storylines is not available on the local server.')
                        self.assertIsNotNone(result.find('response'))
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_untrusted_ca_rejected(self):
        trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with self.assertRaises(ssl.SSLCertVerificationError):
            await asyncio.open_connection('127.0.0.1', self.port, ssl=trust)

    async def test_dd_service_reconnect_and_pack_replay(self):
        catalogue = load_catalogue(ol.ROSTER_SOURCE)
        trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'state.json'

            async def connect():
                server = await ol.start_binary(self.logs.append, port=0, dd=DiamondDynasty(path, catalogue))
                peer = server.sockets[0].getsockname()[1]
                reader, writer = await asyncio.open_connection('127.0.0.1', peer, ssl=trust)
                data = bytearray()
                seq = 0

                async def request(route, **params):
                    nonlocal seq
                    seq += 1
                    body = ol.Writer().u32(seq).string(route).string(json.dumps(params))
                    writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                    await writer.drain()
                    message, answer = await asyncio.wait_for(ol.read_frame(reader, data), 2)
                    self.assertEqual(message, ol.IDS['olServiceResponse'])
                    result = ol.Reader(answer)
                    self.assertEqual((result.u32(), result.string()), (seq, route))
                    return ET.fromstring(result.string())

                return server, writer, request

            first, writer, request = await connect()
            async with first:
                try:
                    welcome = (await request('show_shop_product.redeem_all')).find('response/purchases/purchase')
                    self.assertEqual(welcome.get('name'), 'Launch Bundle - PlayStation')
                    self.assertEqual((await request('universal_profile.view_currency'))
                                     .find('response/wallet').get('currency'), '5000')
                    await request('arena_team.create', name='Loopback')
                    await request('arena_squad.swap_player', type1='lineup', type2='lineup', slot_from='0', slot_to='1')
                    saved = (await request('arena_squad.view_lineup')).find('response/arena_lineups/lineup')
                    pack = next(row for row in (await request('inventory.view_packs')).findall('response/items/item')
                                if row.get('name') == 'DD Starter Pack')
                    self.assertIsNotNone(pack)
                    opened = (await request('inventory.open_pack', item_id=pack.get('id'))).find('response/items/item')
                finally:
                    writer.close()
                    await writer.wait_closed()
            second, writer, request = await connect()
            async with second:
                try:
                    self.assertIsNone((await request('show_shop_product.redeem_all'))
                                      .find('response/purchases/purchase'))
                    after = (await request('arena_squad.view_lineup')).find('response/arena_lineups/lineup')
                    replay = (await request('inventory.open_pack', item_id=pack.get('id'))).find('response/items/item')
                    self.assertEqual(ET.tostring(saved), ET.tostring(after))
                    self.assertEqual(opened.attrib, replay.attrib)
                    remaining = (await request('inventory.view_packs')).findall('response/items/item')
                    self.assertEqual([(row.get('name'), row.get('quantity')) for row in remaining],
                                     [('The Show Pack', '10')])
                finally:
                    writer.close()
                    await writer.wait_closed()

    async def test_https_maintenance_and_hostname(self):
        web = await asyncio.start_server(
            lambda r, w: ol.handle_https(r, w, self.logs.append),
            '127.0.0.1', 0, ssl=ol.server_context(),
        )
        port = web.sockets[0].getsockname()[1]
        trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
        async with web:
            with self.assertRaises(ssl.SSLCertVerificationError):
                await asyncio.open_connection('127.0.0.1', port, ssl=trust, server_hostname='wrong.invalid')
            reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=trust, server_hostname='localhost')
            try:
                writer.write(b'GET /maint/message.json HTTP/1.1\r\nHost: localhost\r\n\r\n')
                await writer.drain()
                reply = await asyncio.wait_for(reader.read(), 2)
                self.assertTrue(reply.startswith(b'HTTP/1.1 200 OK\r\n'))
                self.assertTrue(reply.endswith(b'\r\n\r\n{}'))
                self.assertIn('[https] <- GET /maint/message.json (0 body bytes)', self.logs)
            finally:
                writer.close()
                await writer.wait_closed()

    async def test_roster_archives(self):
        for kind, (member_name, names) in ol.ROSTERS.items():
            with self.subTest(kind=kind):
                archive = await asyncio.to_thread(ol.build_roster, kind)
                with zipfile.ZipFile(io.BytesIO(archive)) as contents:
                    self.assertEqual(contents.namelist(), [member_name])
                    bundle = contents.read(member_name)
                sizes = struct.unpack_from('<III', bundle)
                offset = 12
                for size, name in zip(sizes, names, strict=True):
                    original = (ol.ROSTER_SOURCE / name).read_bytes()
                    self.assertEqual(size, len(original))
                    self.assertEqual(bundle[offset:offset + size], original)
                    offset += size
                self.assertEqual(len(bundle), offset)
                elem = ET.fromstring(ol.roster_reply(kind, archive)).find('response/content_update')
                self.assertEqual(int(elem.attrib['size']), len(archive))
                self.assertEqual(elem.attrib['md5'], hashlib.md5(archive, usedforsecurity=False).hexdigest())
                self.assertTrue(elem.attrib['content_url'].endswith(ol.roster_route(kind)))


if __name__ == '__main__':
    unittest.main()
