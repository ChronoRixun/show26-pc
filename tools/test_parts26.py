"""Exercise the multipart package writer and assembler with local fixture bytes."""

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
import warnings
from zipfile import ZipFile, ZipInfo


def tiny_payload():
    from fixture26 import fixture_notices
    return {
        **fixture_notices(('0.1.7', '0.1.8')),
        'runtime/relinker.exe': b'fixture runtime',
        'runtime/libs/libc.prx': b'fixture PRX',
        'server/olserver.py': b'fixture server',
        'server/servers_local.xml': b'<fixture/>',
        'tools/prepare26.py': b'fixture prepare',
        'tools/play26.py': b'fixture play',
        'runtime/tools/gen_key.exe': b'fixture gen_key',
        'runtime/tools/cert_write.exe': b'fixture cert_write',
        'python/python.exe': b'fixture Python',
        'python-packages/PIL/__init__.py': b'fixture Pillow',
        'source/AnyKyty-26.tar.gz': b'fixture source',
        'source/build-info.json': b'{}\n',
    }


def zip_record(path):
    data = path.read_bytes()
    return {'name': path.name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


class Multipart(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.files = tiny_payload()

    def release(self, folder='first', version='0.1.7', previous=None, channel='stable'):
        from parts26 import write_release
        output = self.root / folder
        write_release(output, self.files, version, channel, previous=previous)
        return output

    def assemble(self, index, target=None):
        if target is None:
            target = self.root / 'assembled'
        from parts26 import assemble
        assemble(index, target)
        return target

    def test_pipeline_content_is_pinned_in_both_inventories_and_excluded_from_source(self):
        from unittest.mock import patch
        import package26
        import prepare26 as prep

        source = self.root / 'private.kpm'
        source.write_bytes(b'fixture')
        with self.assertRaisesRegex(ValueError, 'pinned pipeline'):
            package26.pipeline_content(source)
        digest = prep.sha256(source)
        with patch.object(package26, 'PIPELINE_SHA256', digest):
            self.files.update(package26.pipeline_content(source))
        source.write_bytes(b'changed after validation')
        release = self.release()
        tree = self.assemble(release / 'set.json')
        row = f'{digest}  {prep.PIPELINE_MEMBER}'
        self.assertIn(row, (tree / 'SHA256SUMS.txt').read_text().splitlines())
        self.assertEqual((tree / prep.PIPELINE_MEMBER).read_bytes(), b'fixture')
        with ZipFile(release / 'show26-content-0.1.7.zip') as content:
            self.assertEqual(content.namelist(), [prep.PIPELINE_MEMBER])
        with ZipFile(release / 'show26-source-0.1.7.zip') as archive:
            self.assertFalse(any(name.endswith('.kpm') for name in archive.namelist()))
            self.assertNotIn(b'.kpm', archive.read('SHA256SUMS.txt'))
        with ZipFile(release / 'show26-pc-0.1.7.zip') as legacy:
            self.assertIn(row, legacy.read('SHA256SUMS.txt').decode().splitlines())
            self.assertEqual(legacy.read(prep.PIPELINE_MEMBER), b'fixture')

    def test_same_inputs_produce_same_archives_and_records(self):
        member = self.root / 'test-library'
        member.write_bytes(self.files['runtime/libs/libc.prx'])
        self.files['runtime/libs/libc.prx'] = member
        first = self.release()
        os.utime(member, (1_746_000_000, 1_746_000_000))
        self.files = dict(reversed(tuple(self.files.items())))
        second = self.release('repeat')
        self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()},
                         {p.name: p.read_bytes() for p in second.iterdir()})
        with ZipFile(first / 'show26-runtime-0.1.7.zip') as archive:
            self.assertEqual([name for name in archive.namelist() if name.startswith('runtime/')], ['runtime/libs/libc.prx', 'runtime/relinker.exe'])
            self.assertEqual({entry.date_time for entry in archive.infolist()}, {(1980, 1, 1, 0, 0, 0)})

    def test_server_only_update_reuses_prior_rows_and_assembles_set_version(self):
        self.files['content/PPSA30630/example.txt'] = b'immutable example'
        first = self.release() / 'set.json'
        self.files['server/olserver.py'] = b'updated server'
        second = self.release('second', '0.1.8', previous=first) / 'set.json'
        before = {r['part']: r for r in json.loads(first.read_text())['parts']}
        after = {r['part']: r for r in json.loads(second.read_text())['parts']}
        self.assertEqual(set(before), {'runtime', 'server', 'tools', 'python', 'content'})
        for role in ('runtime', 'tools', 'python', 'content'):
            self.assertEqual(before[role], after[role])
            self.assertTrue((second.parent / before[role]['name']).is_file())
        self.assertNotEqual(before['server']['sha256'], after['server']['sha256'])
        self.assertEqual(after['server']['version'], '0.1.8')
        tree = self.assemble(second)
        descriptor = tree / 'show26-package.json'
        manifest = json.loads(descriptor.read_text())
        self.assertEqual((manifest['format'], manifest['carry_over'], manifest['version']), (1, 1, '0.1.8'))
        self.assertEqual(manifest['tools']['certgen']['cert_write'], 'runtime/tools/cert_write.exe')
        self.assertEqual((tree / 'server/olserver.py').read_bytes(), b'updated server')
        self.assertEqual((tree / 'set.json').read_bytes(), second.read_bytes())
        self.assertEqual((tree / 'content/PPSA30630/example.txt').read_bytes(), b'immutable example')
        expected = {name: hashlib.sha256(data).hexdigest()
                    for name, data in self.files.items() if not name.startswith('source/')}
        expected['show26-package.json'] = hashlib.sha256(descriptor.read_bytes()).hexdigest()
        sums = (tree / 'SHA256SUMS.txt').read_bytes()
        self.assertEqual(sums, ''.join(f'{expected[name]}  {name}\n' for name in sorted(expected)).encode())
        self.assertFalse((tree / 'source').exists())

    def test_both_release_indexes_and_matching_source(self):
        output = self.release(channel='beta')
        full = output / 'show26-pc-0.1.7.zip'
        self.assertEqual(json.loads((output / 'show26-set.json').read_text()), {
            'schema': 1, 'game': 'show26', 'version': '0.1.7', 'channel': 'beta',
            'min_launcher': '1.2.1', 'package': zip_record(full),
        })
        index = json.loads((output / 'set.json').read_text())
        # Never change this number to make the test pass: launchers from 1.4.0 to 1.9.16-beta.7 read set.json only with exactly 1.4.0.
        self.assertEqual(index['min_launcher'], '1.4.0')
        self.assertEqual(index['schema'], 2)
        self.assertEqual(index['channel'], 'beta')
        self.assertEqual([row['part'] for row in index['parts']], ['runtime', 'server', 'tools', 'python'])
        for row in index['parts']:
            self.assertEqual({key: row[key] for key in ('name', 'size', 'sha256')},
                             zip_record(output / row['name']))
        with ZipFile(full) as legacy, ZipFile(output / 'show26-source-0.1.7.zip') as source:
            self.assertEqual(set(legacy.namelist()), set(self.files) | {'show26-package.json', 'SHA256SUMS.txt'})
            self.assertEqual(set(source.namelist()), {name for name in self.files if name.startswith('source/')}
                             | {'SHA256SUMS.txt'})
            self.assertEqual(source.read('source/AnyKyty-26.tar.gz'), legacy.read('source/AnyKyty-26.tar.gz'))
            self.assertEqual(json.loads(legacy.read('show26-package.json'))['version'], '0.1.7')
            self.assertIn(b'  source/AnyKyty-26.tar.gz\n', legacy.read('SHA256SUMS.txt'))

    def test_gate_refuses_missing_notices_and_source_before_publish(self):
        for name in ('server/LICENSE.xml', 'licenses/MIT.txt', 'licenses/runtime/GPL-2.0.txt',
                     'licenses/runtime/3rdparty/Vulkan-Headers/LICENSES/Apache-2.0.txt',
                     'licenses/runtime/3rdparty/libressl-openbsd/NOTICES.txt',
                     'python/LICENSE.txt', 'source/rebuild/tools/rebuild26.py', 'source/AnyKyty-26.tar.gz'):
            with self.subTest(name=name):
                self.files = tiny_payload()
                del self.files[name]
                with self.assertRaisesRegex(ValueError, 'missing required'):
                    self.release()
                self.assertFalse((self.root / 'first').exists())

    def test_gate_rejects_stale_reference_and_wrong_terms(self):
        from notices26 import source_link
        for name, old, error in (
                ('README.md', source_link('0.1.7'), 'source asset'),
                ('README.md', b'### GPL-2.0.txt', 'GPLv2'),
                ('README.md', b'### 3rdparty/mbedtls/LICENSE', 'Mbed TLS'),
                ('server/LICENSE.xml', b'Permission', 'server MIT')):
            with self.subTest(name=name, old=old):
                self.files = tiny_payload()
                self.files[name] = self.files[name].replace(old, b'wrong')
                with self.assertRaisesRegex(ValueError, error):
                    self.release()
                self.assertFalse((self.root / 'first').exists())

    def test_gate_checks_actual_source_asset_and_payload(self):
        from notices26 import check_release
        folder = self.release()
        source = folder / 'show26-source-0.1.7.zip'
        with ZipFile(source, 'a') as archive:
            archive.writestr('source/extra', b'changed')
        with self.assertRaisesRegex(ValueError, 'payloads differ'):
            check_release(folder)
        source.unlink()
        with self.assertRaisesRegex(ValueError, 'missing matching source'):
            check_release(folder)

    def test_assembler_requires_notices_with_good_outer_digest(self):
        index = self.release() / 'set.json'
        self.rewrite_role(index, 'server', ['server/olserver.py'])
        self.assert_refused(index, 'missing.*server/LICENSE.xml')

    def rewrite_role(self, index, role, entries):
        data = json.loads(index.read_text())
        row = next(row for row in data['parts'] if row['part'] == role)
        path = index.parent / row['name']
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', 'Duplicate name:', UserWarning)
            with ZipFile(path, 'w') as archive:
                for entry in entries:
                    archive.writestr(entry, b'replacement')
        row.update(zip_record(path))
        index.write_text(json.dumps(data), encoding='utf-8')

    def assert_refused(self, index, pattern):
        target = self.root / 'assembled'
        before = set(self.root.iterdir())
        with self.assertRaisesRegex(ValueError, pattern):
            self.assemble(index, target)
        self.assertFalse(target.exists())
        self.assertEqual(set(self.root.iterdir()), before)

    def test_role_allowlists_and_unsafe_archive_members(self):
        index = self.release() / 'set.json'
        symlink = ZipInfo('server/linked.py')
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        reparse = ZipInfo('server/reparse.py')
        reparse.create_system = 0
        reparse.external_attr = 0x400
        for entry, error in (
            ('tools/prepare26.py', 'server.*allowlist'),
            ('server/content/PPSA30630/cards/payload.py', 'server.*allowlist'),
            ('../server/refuse.py', 'unsafe'),
            ('server/data.py:alternate', 'unsafe'),
            ('server/CON.py', 'unsafe'),
            ('server/trailing.py.', 'unsafe'),
            ('server/folder/', 'unsafe|regular file'),
            (symlink, 'regular file'),
            (reparse, 'regular file'),
        ):
            with self.subTest(entry=entry):
                self.rewrite_role(index, 'server', ['server/olserver.py', entry])
                self.assert_refused(index, error)

    def test_collisions_and_generated_records_are_rejected(self):
        index = self.release() / 'set.json'
        for entries, error in (
            (['server/olserver.py', 'server/olserver.py'], 'collision'),
            (['server/olserver.py', 'server/OLSERVER.py'], 'collision'),
            (['server/olserver.py', 'SHA256SUMS.txt'], 'allowlist'),
        ):
            with self.subTest(entries=entries):
                self.rewrite_role(index, 'server', entries)
                self.assert_refused(index, error)
        self.files['python-packages/PIL/module'] = b'base'
        index = self.release('another') / 'set.json'
        self.rewrite_role(index, 'python', ['python/python.exe', 'python-packages/PIL/module',
                                           'python-packages/PIL/module/member'])
        self.assert_refused(index, 'collision')

    def test_assembler_checks_size_and_digest_before_opening_zip(self):
        index = self.release() / 'set.json'
        archive = index.parent / 'show26-server-0.1.7.zip'
        original = archive.read_bytes()
        archive.write_bytes(original + b'x')
        self.assert_refused(index, 'size')
        archive.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        self.assert_refused(index, 'SHA-256')

    def test_archive_hardlink_and_existing_destination_are_rejected(self):
        index = self.release() / 'set.json'
        archive = index.parent / 'show26-server-0.1.7.zip'
        copy = index.parent / 'other-name'
        os.link(archive, copy)
        self.assert_refused(index, 'regular file|link')
        copy.unlink()
        target = self.root / 'already-there'
        target.mkdir()
        (target / 'owned.txt').write_bytes(b'keep')
        with self.assertRaisesRegex((ValueError, FileExistsError), 'exists'):
            self.assemble(index, target)
        self.assertEqual((target / 'owned.txt').read_bytes(), b'keep')

    def test_good_outer_digest_cannot_hide_bad_zip_or_missing_entrypoint(self):
        index = self.release() / 'set.json'
        self.rewrite_role(index, 'server', ['server/other.py'])
        self.assert_refused(index, 'missing.*server/olserver.py')
        path = index.parent / 'show26-server-0.1.7.zip'
        path.write_bytes(b'not a zip')
        data = json.loads(index.read_text())
        data['parts'][1].update(zip_record(path))
        index.write_text(json.dumps(data), encoding='utf-8')
        self.assert_refused(index, 'ZIP')

    def test_manifest_rejects_duplicate_keys_and_inconsistent_parts(self):
        index = self.release() / 'set.json'
        raw = index.read_text()
        index.write_text(raw.replace('"schema": 2', '"schema": 2, "schema": 2'), encoding='utf-8')
        self.assert_refused(index, 'duplicate')
        for field, value in (('name', '../show26-runtime-0.1.7.zip'), ('version', '0.1.8'),
                             ('size', True), ('sha256', 'A' * 64), ('part', 'server')):
            with self.subTest(field=field):
                data = json.loads(raw)
                data['parts'][0][field] = value
                index.write_text(json.dumps(data), encoding='utf-8')
                self.assert_refused(index, 'part|size|version|SHA-256')

    def test_publisher_rejects_unknown_output_files(self):
        self.files['server/content/PPSA30630/cards/save.json'] = b'always local'
        with self.assertRaisesRegex(ValueError, 'allowlist'):
            self.release()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_loopback_feed_changes_only_server_and_names_each_local_asset(self):
        from fixture26 import make_fixture

        fixture = self.root / 'fixture'
        make_fixture(fixture, 8179)
        endpoint = fixture / 'repos/ChronoRixun/show26-pc/releases'
        self.assertEqual(endpoint.read_bytes(), (fixture / 'feeds/initial.json').read_bytes())
        feed = json.loads((fixture / 'feeds/updated.json').read_bytes())
        self.assertEqual([release['tag_name'] for release in feed], ['v0.1.7-fixture.1', 'v0.1.7-fixture'])
        sets = []
        for release in feed:
            self.assertTrue(release['prerelease'])
            version = release['tag_name'][1:]
            url_path = f'ChronoRixun/show26-pc/releases/download/{release["tag_name"]}'
            folder = fixture / url_path
            for asset in release['assets']:
                self.assertEqual(asset['browser_download_url'], f'http://127.0.0.1:8179/{url_path}/{asset["name"]}')
                self.assertEqual(asset['size'], (folder / asset['name']).stat().st_size)
            self.assertEqual({asset['name'] for asset in release['assets']}, {path.name for path in folder.iterdir()})
            index = json.loads((folder / 'set.json').read_bytes())
            self.assertEqual(index['version'], version)
            self.assemble(folder / 'set.json', self.root / version)
            sets.append({row['part']: row for row in index['parts']})
        self.assertEqual({role for role in sets[0] if sets[0][role] != sets[1][role]}, {'server'})


if __name__ == '__main__':
    unittest.main()
