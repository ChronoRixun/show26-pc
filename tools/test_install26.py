from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import prepare26 as prep


class SimulatedInterruption(BaseException):
    pass


@unittest.skipUnless(sys.platform == 'win32', 'Windows prepared runs')
class PersistentInstallTest(unittest.TestCase):
    def setUp(self):
        from install26 import Install

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.dump = root / 'app0'
        self.dump.mkdir()
        self.server = root / 'server'
        self.server.mkdir()
        (self.server / 'servers_local.xml').write_bytes(b'overlay')
        (self.server / 'prepare_guest.py').write_bytes(b'trust helper')
        self.build = root / 'build'
        self.relinker = self.build / 'core' / 'relinker' / 'relinker.exe'
        self.relinker.parent.mkdir(parents=True)
        self.relinker.write_bytes(b'relinker')
        (root / 'tools').mkdir()
        (root / 'tools' / 'unwrap_self.py').write_bytes(b'unwrap helper')
        self.library = root / 'libc.prx'
        self.library.write_bytes(b'runtime libc')
        net_library = root / 'libSceNet.prx'
        net_library.write_bytes(prep.BOX_SCORE_HOOK)
        self.graphics_library = root / 'libSceAgcDriver.prx'
        self.graphics_library.write_bytes(b'graphics runtime')
        (self.dump / 'eboot.bin').write_bytes(b'dump eboot')
        (self.dump / 'sce_module').mkdir()
        (self.dump / prep.DUMP_LIBC).write_bytes(b'dump libc')
        self.install = Install(root / 'install' / 'run', root / 'install' / 'import-cache', self.dump)
        mocks = self.enterContext(ExitStack())
        mocks.enter_context(patch.multiple(prep, ROOT=root, SERVER=self.server, RUNTIME=root, PACKAGED=False))
        self.verify_dump = mocks.enter_context(patch.object(prep, 'verify_dump', return_value={}))
        self.asset_sources = mocks.enter_context(
            patch.object(prep, 'asset_sources', return_value=({'app0/eboot.bin': self.dump / 'eboot.bin'}, {}))
        )
        mocks.enter_context(patch.object(
            prep, 'runtime_files', return_value={
                'libc.prx': self.library, 'libSceNet.prx': net_library, 'libSceAgcDriver.prx': self.graphics_library,
            },
        ))
        mocks.enter_context(patch.object(prep, 'create_certificates', side_effect=self.certificates))
        self.relink = mocks.enter_context(patch.object(prep, 'relink_images', side_effect=self.fake_relink))
        self.output = mocks.enter_context(redirect_stdout(io.StringIO()))

    @staticmethod
    def certificates(certs, *_):
        certs.mkdir()
        for name in prep.CERT_FILES:
            (certs / name).write_bytes(name.encode())

    @staticmethod
    def fake_relink(_dump, stage, _scratch, relinker, _runtime_bin, h2h, *, libc_free=False):
        for name in prep.BASE_IMAGES + (prep.H2H_IMAGES if h2h else ()):
            (stage / name).write_bytes(relinker.read_bytes() + name.encode())
        if not libc_free:
            libc = stage / prep.GUEST_LIBC
            libc.parent.mkdir(parents=True, exist_ok=True)
            libc.write_bytes(b'guest libc')

    def prepare(self, version='0.1.7', **options):
        self.install.prepare(self.build, self.library.parent, None, version, **options)

    def prepare_update(self, version):
        args = SimpleNamespace(
            dump=self.dump, output=self.install.run, import_cache=self.install.cache,
            build=self.build, runtime_bin=self.library.parent, openssl=sys.executable,
            fetch_cards=False, fetch_card_art=False, h2h=None, render_1080p=None,
            box_score_names=None, libc_free=None, verify_only=False, update_in_place=True,
        )
        prep.setup_run(args, package_version=version)

    def install_at_launcher_length(self, length):
        from install26 import Install

        root = self.dump.parent
        launcher = root / ('l' * (length - len(str(root)) - 1))
        self.assertEqual(len(str(launcher)), length)
        self.addCleanup(shutil.rmtree, prep.extended_path(launcher), ignore_errors=True)
        install_root = launcher / 'show-pc/data/games/show26'
        self.install = Install(install_root / 'run', install_root / 'import-cache', self.dump)
        return install_root

    def snapshot(self):
        return {
            str(path): (path.stat().st_mtime_ns, path.read_bytes())
            for path in prep.extended_path(self.install.root).rglob('*') if path.is_file()
        }

    def seed_shader_caches(self):
        caches = [self.install.run / '_PipelineCache']
        peer = self.install.run / 'peer'
        if peer.is_dir():
            caches.append(peer / '_PipelineCache')
        for cache in caches:
            cache.mkdir()
            (cache / 'PPSA30630.bin').write_bytes(b'warm cache')
        return caches

    def pipeline_package(self):
        root = self.dump.parent
        (root / 'show26-package.json').write_text('{}')
        shutil.copyfile(self.relinker, root / 'relinker.exe')
        source = root / prep.PIPELINE_MEMBER
        source.parent.mkdir(parents=True)
        source.write_bytes(b'pipeline fixture')
        digest = prep.sha256(source)
        self.enterContext(patch.multiple(prep, PACKAGED=True, PIPELINE_SHA256=digest,
                                         ONLINE_PATCHES=(), MENU_PATCHES=()))
        sums = root / 'SHA256SUMS.txt'
        sums.write_text(f'{digest}  {prep.PIPELINE_MEMBER}\n', encoding='ascii')
        return source, sums

    def test_pipeline_install_repair_peer_and_upgrade(self):
        source, sums = self.pipeline_package()
        self.prepare(h2h=True)
        self.prepare(verify=True)
        run = self.install.run
        paths = [run / prep.PIPELINE_ASSET, run / 'peer' / prep.PIPELINE_ASSET]
        stamp = json.loads((run / prep.STAMP).read_text())
        self.assertEqual(stamp['inputs']['pipeline_sha256'], prep.PIPELINE_SHA256)
        for path in paths:
            self.assertEqual(stamp['files'][path.relative_to(run).as_posix()], prep.PIPELINE_SHA256)
            self.assertEqual(path.read_bytes(), source.read_bytes())
        caches = self.seed_shader_caches()
        paths[0].unlink()
        paths[1].write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError, 'pipeline'):
            self.prepare(verify=True)
        self.prepare()
        self.prepare(verify=True)
        self.assertTrue(all(path.read_bytes() == source.read_bytes() for path in paths))
        source.unlink()
        sums.write_text('')
        self.prepare('0.1.8')
        self.prepare('0.1.8', verify=True)
        self.assertTrue(all(not path.exists() for path in paths))
        self.assertTrue(all((cache / 'PPSA30630.bin').read_bytes() == b'warm cache' for cache in caches))
        self.assertEqual(self.relink.call_count, 1)

    def test_pipeline_requires_exact_dump_and_packaged_inventory(self):
        source, sums = self.pipeline_package()
        for title, version in (('OTHER', prep.VERSION), (prep.TITLE, '01.017.000')):
            with self.subTest(title=title, version=version):
                self.assertIsNone(prep.packaged_pipeline(dict(title=title, version=version)))
        row = sums.read_text()
        for text in ('', row * 2, '0' * 64 + row[64:]):
            sums.write_text(text)
            with self.assertRaisesRegex(ValueError, 'inventory'):
                self.prepare()
        sums.write_text(row)
        source.write_bytes(b'wrong bytes')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.prepare()
        sums.write_text(f'{prep.sha256(source)}  {prep.PIPELINE_MEMBER}\n')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.prepare()
        sums.write_text(row)
        source.unlink()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.prepare()
        self.relink.assert_not_called()

    def test_unchanged_inputs_write_nothing_and_do_not_relink(self):
        self.prepare()
        key = self.install.selection()['input_key']
        self.assertRegex(key, r'^[0-9a-f]{64}$')
        self.assertEqual([path.name for path in self.install.prepared.iterdir()], [key])
        self.assertNotIn('using short generation name', self.output.getvalue())
        before = self.snapshot()
        self.prepare()
        self.prepare(verify=True)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.relink.call_count, 1)

    def managed_paths(self, launcher, version='0.1.7'):
        from install26 import Install

        root = launcher / 'data/games/show26'
        return (Install(root / 'run', root / 'import-cache', self.dump),
                launcher / 'packages/show26-sets' / version)

    def write_managed_package(self, package, version):
        package = prep.extended_path(package)
        (package / 'tools').mkdir(parents=True)
        (package / 'show26-package.json').write_text(json.dumps({'version': version}), encoding='utf-8')
        (package / 'SHA256SUMS.txt').write_text('fixture inventory\n', encoding='utf-8')
        shutil.copyfile(self.relinker, package / 'relinker.exe')
        shutil.copyfile(self.dump.parent / 'tools' / 'unwrap_self.py', package / 'tools' / 'unwrap_self.py')

    def test_moved_launcher_retains_its_selection_and_repoints_on_prepare(self):
        from install26 import atomic_record
        import play26

        version = '0.1.7'
        parent = self.dump.parent
        old_launcher = parent / ('l' * (246 - len(str(parent)) - 1))
        self.install, package = self.managed_paths(old_launcher, version)
        self.write_managed_package(package, version)
        self.asset_sources.return_value[1]['app0/PS5'] = str(self.dump / 'PS5')
        (self.dump / 'PS5').mkdir()
        with patch.multiple(prep, ROOT=package, RUNTIME=package, PACKAGED=True, ONLINE_PATCHES=()):
            self.prepare(version)
        original = self.install.selection()
        (prep.extended_path(self.install.cache) / 'retained.txt').write_text('retained card data')
        (self.install.run / 'player.txt').write_text('retained player data')
        self.assertGreater(len(original['import_cache']), 260)
        self.assertGreater(len(original['package']['path']), 260)

        new_launcher = parent / 'moved-launcher'
        prep.extended_path(old_launcher).rename(prep.extended_path(new_launcher))
        self.install, package = self.managed_paths(new_launcher, version)
        drive = 'Z:' if old_launcher.drive != 'Z:' else 'Y:'
        other_drive_launcher = drive + str(new_launcher)[len(new_launcher.drive):]
        for form, transform in (
            ('plain', str),
            ('extended', lambda path: str(prep.extended_path(path))),
            ('other drive', lambda path: other_drive_launcher + path[len(str(old_launcher)):]),
        ):
            with (
                self.subTest(form=form),
                patch.multiple(prep, ROOT=package, RUNTIME=package, PACKAGED=True, ONLINE_PATCHES=()),
                patch.multiple(play26, ROOT=package, PACKAGED=True),
            ):
                stale = {
                    **original, 'import_cache': transform(original['import_cache']),
                    'package': {**original['package'], 'path': transform(original['package']['path'])},
                }
                atomic_record(self.install.selection_path, stale)
                with play26.selected_install(self.install.root / 'run', self.install.cache, dry=True) as art_key:
                    self.assertEqual(art_key, original['art_key'])
                self.prepare(version, verify=True)
                self.assertEqual(json.loads(self.install.selection_path.read_bytes()), stale)
                self.prepare_update(version)
                selected = self.install.selection()
                self.assertEqual(selected['import_cache'], str(self.install.cache))
                self.assertEqual(selected['package'], {**original['package'], 'path': str(package)})
                self.prepare(version, verify=True)
        self.assertEqual((self.install.cache / 'retained.txt').read_text(), 'retained card data')
        self.assertEqual((self.install.run / 'player.txt').read_text(), 'retained player data')
        self.assertEqual(self.relink.call_count, 1)

    def linked_game(self, *names):
        """Give the made-up game folders that Prepare links to, each with one file."""
        for name in names or ('PS5', 'FRONTEND/STATS'):
            folder = self.dump / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'original.bin').write_bytes(name.encode())
            self.asset_sources.return_value[1][f'app0/{name}'] = str(folder)

    def assert_linked(self, *folders):
        for folder in folders:
            for name, target in self.asset_sources.return_value[1].items():
                self.assertTrue((folder / name).is_junction(), folder / name)
                self.assertEqual((folder / name / 'original.bin').read_bytes(), name.removeprefix('app0/').encode())
                self.assertEqual((Path(target) / 'original.bin').read_bytes(), name.removeprefix('app0/').encode())

    def lose_links(self, *folders, leave_folder):
        for folder in folders:
            for path in list(folder.rglob('*')):
                if path.is_junction():
                    path.rmdir()
                    if leave_folder:
                        path.mkdir()

    def test_links_lost_by_a_move_to_another_drive_are_made_again(self):
        self.linked_game()
        self.prepare(h2h=True)
        for leave_folder in (True, False):  # File Explorer leaves an empty folder, robocopy /XJ leaves nothing.
            for version in ('0.1.7', '0.1.8'):
                with self.subTest(leave_folder=leave_folder, version=version):
                    if version == '0.1.8':
                        self.graphics_library.write_bytes(b'graphics %d' % leave_folder)
                    generation = self.install.current(self.install.selection())[0]
                    self.lose_links(generation, self.install.run, leave_folder=leave_folder)
                    with self.assertRaisesRegex(ValueError, 'prepared junction'):
                        self.prepare(version, verify=True)
                    self.prepare(version)
                    self.prepare(version, verify=True)
                    self.assert_linked(generation, self.install.current(self.install.selection())[0], self.install.run)
        self.assertEqual(self.relink.call_count, 1)

    def test_a_link_that_became_a_folder_with_files_stops_everything(self):
        import play26

        self.linked_game()
        self.prepare()
        first = self.install.current(self.install.selection())[0]
        self.graphics_library.write_bytes(b'next graphics runtime')
        self.prepare('0.1.8')
        current = self.install.current(self.install.selection())[0]
        self.assertNotEqual(first, current)
        for folder in (self.install.run, current, first):
            for name in ('app0/PS5', 'app0/FRONTEND/STATS'):
                path = folder / name
                with self.subTest(folder=folder.name, name=name):
                    path.rmdir()
                    path.mkdir()
                    (path / 'only-copy.bin').write_bytes(b'original')
                    before = self.snapshot()
                    for action in (lambda: self.prepare('0.1.8'), lambda: self.prepare('0.1.7'),
                                   lambda: self.prepare('0.1.8', verify=True),
                                   lambda: play26.selected_install(self.install.root / 'run', self.install.cache, False).__enter__()):
                        with self.assertRaises(ValueError) as raised:
                            action()
                        self.assertIn(str(prep.plain_path(path)), str(raised.exception))
                        self.assertIn('may be your original game files', str(raised.exception))
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual((path / 'only-copy.bin').read_bytes(), b'original')
                    (path / 'only-copy.bin').unlink()
                    self.prepare('0.1.8')
                    if folder == first:  # Nobody checks an older generation until it is selected again.
                        path.rmdir()
                        prep.create_junction(self.dump / name.removeprefix('app0/'), path)
        self.assert_linked(self.install.run, current)

    def test_an_update_passes_when_the_links_of_the_old_generation_cannot_be_made_again(self):
        self.linked_game()
        self.prepare()
        generation = self.install.current(self.install.selection())[0]
        for name in ('app0/PS5', 'app0/FRONTEND/STATS'):
            (generation / name).rmdir()
        (generation / 'app0/FRONTEND').rmdir()
        (generation / 'app0/FRONTEND').write_bytes(b'')
        self.graphics_library.write_bytes(b'next graphics runtime')
        self.prepare('0.1.8')
        self.prepare('0.1.8', verify=True)
        self.assert_linked(self.install.run, self.install.current(self.install.selection())[0])
        self.assertEqual(self.relink.call_count, 1)

    def test_copies_of_the_game_are_named_together_and_can_be_moved_out(self):
        self.linked_game()
        self.prepare()
        app = self.install.run / 'app0'
        for name in ('PS5', 'FRONTEND/STATS'):
            (app / name).rmdir()
            shutil.copytree(self.dump / name, app / name)
        with self.assertRaises(ValueError) as raised:
            self.prepare()
        message = str(raised.exception)
        self.assertIn(str(prep.plain_path(app / 'PS5')), message)
        self.assertIn(f'beside it: {Path("FRONTEND/STATS")}. ', message)
        self.assertIn('If your game folder still has them', message)
        for name in ('PS5', 'FRONTEND/STATS'):
            (app / name).rename(self.dump.parent / Path(name).name)
        self.prepare()
        self.prepare(verify=True)
        self.assert_linked(self.install.run)

    def test_no_game_file_is_lost_when_a_move_took_them_along_and_the_player_moves_them_back(self):
        """Some programs move the files behind a link: they leave the game folder and lie where the link was."""
        self.linked_game()
        for number in range(5):
            (self.dump / 'PS5' / f'part{number}.bin').write_bytes(b'part %d' % number)
        self.prepare()
        first = self.install.current(self.install.selection())[0]
        self.graphics_library.write_bytes(b'next graphics runtime')
        self.prepare('0.1.8')
        current = self.install.current(self.install.selection())[0]
        (self.install.run / 'dd-state.json').write_bytes(b'progress')

        def contents(folder):
            return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}

        original = {name: contents(self.dump / name) for name in ('PS5', 'FRONTEND/STATS')}
        self.assertEqual(len(original['PS5']), 6)
        for folder in (self.install.run, current, first):
            for leaves_folder in (True, False):
                with self.subTest(folder=folder.name, leaves_folder=leaves_folder):
                    for name in original:
                        (folder / 'app0' / name).rmdir()
                        (self.dump / name).rename(folder / 'app0' / name)
                    for version in ('0.1.8', '0.1.9'):
                        with self.assertRaisesRegex(ValueError, 'may be your original game files'):
                            self.prepare(version)
                        self.assertEqual({name: contents(folder / 'app0' / name) for name in original}, original)
                    # The player moves the first folder back, is told about the second, and moves that one too.
                    for name in original:
                        with self.assertRaisesRegex(ValueError, 'may be your original game files'):
                            self.prepare('0.1.8')
                        (folder / 'app0' / name).rename(self.dump / name)
                        if leaves_folder:
                            (folder / 'app0' / name).mkdir()
                    self.prepare('0.1.8')
                    self.assertEqual({name: contents(self.dump / name) for name in original}, original)
                    self.assert_linked(self.install.run, current)
                    self.assertEqual((self.install.run / 'dd-state.json').read_bytes(), b'progress')
                    self.prepare('0.1.8', verify=True)
                    if folder == first:  # Going back to the older version makes its links again as well.
                        self.graphics_library.write_bytes(b'graphics runtime')
                        self.prepare()
                        self.assert_linked(self.install.run, first)
                        self.graphics_library.write_bytes(b'next graphics runtime')
                        self.prepare('0.1.8')
        self.assertEqual({name: contents(self.dump / name) for name in original}, original)

    def test_an_interrupted_switch_never_clears_a_folder_with_files(self):
        import install26

        self.linked_game()
        real = install26.atomic_record

        def interrupt(path, value):
            if path == self.install.selection_path:
                raise SimulatedInterruption
            real(path, value)

        with patch.object(install26, 'atomic_record', interrupt), self.assertRaises(SimulatedInterruption):
            self.prepare()
        self.assertTrue(self.install.pending.exists())
        # Undoing the first install removes its run, and clearing the finished switch removes its backups.
        for folder in (self.install.run, self.install.pending / 'old' / 'run', self.install.pending / 'new' / 'run'):
            path = folder / 'app0' / 'PS5'
            with self.subTest(folder=folder):
                if path.is_junction():
                    path.rmdir()
                path.mkdir(parents=True)
                (path / 'only-copy.bin').write_bytes(b'original')
                before = self.snapshot()
                with self.assertRaisesRegex(ValueError, 'may be your original game files'):
                    self.prepare()
                self.assertEqual(self.snapshot(), before)
                shutil.rmtree(path if folder == self.install.run else folder)
        self.prepare()
        self.assert_linked(self.install.run)

    def test_links_to_another_place_are_never_replaced_but_a_moved_game_gets_new_ones(self):
        self.linked_game()
        self.prepare()
        generation = self.install.current(self.install.selection())[0]
        elsewhere = self.dump.parent / 'elsewhere'
        elsewhere.mkdir()
        (elsewhere / 'original.bin').write_bytes(b'other')
        (generation / 'app0/PS5').rmdir()
        prep.create_junction(elsewhere, generation / 'app0/PS5')
        with self.assertRaisesRegex(ValueError, 'prepared junction app0/PS5 differs'):
            self.prepare()
        self.assertEqual((generation / 'app0/PS5').resolve(), prep.extended_path(elsewhere))

        moved = self.dump.with_name('moved-app0')
        self.dump.rename(moved)
        self.dump = self.install.dump = moved
        self.asset_sources.return_value[0]['app0/eboot.bin'] = moved / 'eboot.bin'
        self.linked_game()
        self.prepare()
        self.prepare(verify=True)
        self.assert_linked(self.install.run, self.install.current(self.install.selection())[0])
        self.assertEqual((elsewhere / 'original.bin').read_bytes(), b'other')

    def test_moved_cache_must_keep_its_tail_and_cannot_replace_an_existing_cache(self):
        from install26 import atomic_record

        parent = self.dump.parent
        self.install, _ = self.managed_paths(parent / 'launcher')
        self.prepare()
        selected = self.install.selection()
        other, _ = self.managed_paths(parent / 'other-launcher')
        other.cache.mkdir(parents=True)
        for cache in (other.cache, other.cache.with_name('different-cache'), parent / 'other-cache'):
            with self.subTest(cache=cache):
                atomic_record(self.install.selection_path, {**selected, 'import_cache': str(cache)})
                with self.assertRaisesRegex(ValueError, 'mismatched import cache'):
                    self.prepare_update('0.1.7')

        other.cache.rmdir()
        prep.create_junction(self.install.cache, other.cache)
        atomic_record(self.install.selection_path, {**selected, 'import_cache': str(other.cache)})
        self.prepare(verify=True)
        self.prepare_update('0.1.7')
        self.assertEqual(self.install.selection()['import_cache'], str(self.install.cache))

    def test_moved_package_still_requires_matching_hashes_and_version(self):
        from install26 import atomic_record
        import play26

        version = '0.1.7'
        self.install, package = self.managed_paths(self.dump.parent / 'launcher', version)
        _, old_package = self.managed_paths(self.dump.parent / 'old-launcher', version)
        self.write_managed_package(package, version)
        with (
            patch.multiple(prep, ROOT=package, RUNTIME=package, PACKAGED=True, ONLINE_PATCHES=()),
            patch.multiple(play26, ROOT=package, PACKAGED=True),
        ):
            self.prepare(version)
            selected = self.install.selection()
            for change in (
                {'manifest_sha256': '0' * 64},
                {'sums_sha256': '0' * 64},
                {'version': '0.1.8'},
                {'path': str(old_package.with_name('0.1.8'))},
            ):
                with self.subTest(change=change):
                    package_record = {**selected['package'], 'path': str(old_package), **change}
                    atomic_record(self.install.selection_path, {**selected, 'package': package_record})
                    with self.assertRaisesRegex(ValueError, 'not the selected persistent runtime'):
                        with play26.selected_install(self.install.run, self.install.cache, dry=True):
                            pass
                    with self.assertRaisesRegex(ValueError, 'does not match the supplied package'):
                        self.prepare(version, verify=True)

    def test_prepare_in_long_launcher_paths(self):
        asset = Path('app0', 'FRONTEND', 'f' * 114 + '.bin')
        link = Path('app0', 'FRONTEND', 'j' * 119)
        self.assertEqual(len(str(asset)), 132)
        (self.dump / 'fixture.bin').write_bytes(b'fixture asset')
        target = self.dump / 'PS5'
        target.mkdir()
        (target / 'fixture.bin').write_bytes(b'junction target')
        extended = '\\\\?\\'
        original_asset_sources = (
            {asset.as_posix(): self.dump / 'fixture.bin'},
            {link.as_posix(): target},
        )
        with patch.object(prep, 'asset_sources', return_value=original_asset_sources):
            for length in (100, 160):
                with self.subTest(launcher_length=length):
                    install_root = self.install_at_launcher_length(length)
                    self.prepare(h2h=True)
                    selected = self.install.selection()
                    key = selected['input_key']
                    self.assertEqual(len(key), 64)
                    draft = self.relink.call_args.args[1]
                    self.assertEqual(draft.name, 'g')
                    self.assertTrue(draft.parent.name.startswith('.b-'))
                    self.assertTrue(str(draft).startswith(extended))
                    generation = self.install.prepared / key[:16]
                    self.assertTrue(generation.is_dir())
                    for folder in (install_root / 'run', install_root / 'prepared' / key[:16]):
                        path = Path(extended + str(folder))
                        stamp = json.loads((path / prep.STAMP).read_bytes())
                        self.assertEqual(stamp['input_key'], key)
                        self.assertEqual(stamp['junctions'][link.as_posix()], str(target))
                        for side in (path, path / 'peer'):
                            self.assertEqual((side / asset).read_bytes(), b'fixture asset')
                            self.assertTrue((side / link).is_junction())
                            self.assertEqual((side / link).resolve(), Path(extended + str(target)))
                            self.assertEqual((side / link / 'fixture.bin').read_bytes(), b'junction target')
                    self.assertGreater(len(str(install_root / 'run' / asset)), 260)
                    self.prepare(verify=True)
                    (self.dump / 'fixture.bin').write_bytes(b'updated fixture asset')
                    self.prepare('0.1.8')
                    self.prepare('0.1.8', verify=True)
                    self.assertEqual(
                        (Path(extended + str(install_root / 'run')) / asset).read_bytes(), b'updated fixture asset',
                    )
                    self.assertEqual((target / 'fixture.bin').read_bytes(), b'junction target')
                    self.assertFalse(self.install.pending.exists())
                    (self.dump / 'fixture.bin').write_bytes(b'fixture asset')
        self.assertEqual(self.relink.call_count, 2)

    def test_generation_budget_counts_utf16_units_at_the_boundary(self):
        from install26 import Install

        for projected in (247, 248):
            with self.subTest(projected=projected):
                root = self.dump.parent / f'fit-{projected}'
                self.install = Install(root / 'run', root / 'import-cache', self.dump)
                prefix = root / 'prepared' / ('0' * 64) / 'app0' / 'FRONTEND'
                # A supplementary character takes two UTF-16 units in one filename.
                name = 'f' * (projected - len(str(prefix)) - 3) + '\U0001f9ea'
                relative = Path('app0', 'FRONTEND', name)
                self.asset_sources.return_value = ({relative.as_posix(): self.dump / 'eboot.bin'}, {})
                self.prepare()
                selected = self.install.selection()
                key = selected['input_key']
                generation, inventory = self.install.current(selected, verify=True)
                self.assertEqual(generation.name, key if projected == 247 else key[:16])
                self.assertEqual(inventory['input_key'], key)
                self.prepare(verify=True)
        self.assertEqual(self.output.getvalue().count('using short generation name'), 1)

    def test_restores_full_generation_after_short_update_at_100_characters(self):
        self.install_at_launcher_length(100)
        target = self.dump / 'PS5'
        target.mkdir()
        # This file would exceed the budget if Prepare followed the junction.
        (target / ('j' * 130 + '.bin')).write_bytes(b'junction contents')
        assets, _ = self.asset_sources.return_value
        original = assets, {'app0/PS5': target}
        self.asset_sources.return_value = original
        self.prepare(h2h=True)
        previous = self.install.selection()['input_key']
        full = self.install.prepared / previous
        self.assertTrue(full.is_dir())
        self.prepare(verify=True)

        asset = 'app0/FRONTEND/' + 'f' * 114 + '.bin'
        self.asset_sources.return_value = {**assets, asset: self.dump / 'eboot.bin'}, original[1]
        self.prepare_update('0.1.8')
        current = self.install.selection()['input_key']
        short = self.install.prepared / current[:16]
        self.assertTrue(short.is_dir())
        self.assertTrue((self.install.run / asset).is_file())
        self.prepare('0.1.8', verify=True)

        self.asset_sources.return_value = original
        with patch('install26.build_generation', side_effect=AssertionError('restore rebuilt the previous generation')):
            self.prepare_update('0.1.7')
        self.assertEqual(self.install.selection()['input_key'], previous)
        self.assertEqual(self.install.current(self.install.selection(), verify=True)[0], full)
        self.assertTrue(short.is_dir())
        self.assertFalse((self.install.run / asset).exists())
        self.prepare(verify=True)

    def test_legacy_generation_is_verified_and_reused_without_rebuild(self):
        from install26 import atomic_record

        self.prepare()
        first = self.install.selection()
        key = first['input_key']
        short = self.install.prepared / key[:16]
        legacy = self.install.prepared / key
        stamp = json.loads((legacy / prep.STAMP).read_bytes())
        del stamp['input_key']
        atomic_record(legacy / prep.STAMP, stamp)
        atomic_record(self.install.run / prep.STAMP, stamp)
        first['inventory_sha256'] = prep.sha256(legacy / prep.STAMP)
        atomic_record(self.install.selection_path, first)
        before = self.snapshot()
        self.prepare(verify=True)
        self.prepare()
        self.assertEqual(self.snapshot(), before)
        self.prepare('0.1.8')
        self.prepare('0.1.8', verify=True)
        self.assertEqual(self.install.selection()['input_key'], key)
        self.assertEqual(self.relink.call_count, 1)
        self.assertTrue(legacy.is_dir())
        self.assertFalse(short.exists())

    def test_existing_short_generation_is_reused_when_full_name_would_fit(self):
        self.prepare()
        selection = self.install.selection()
        key = selection['input_key']
        full = self.install.prepared / key
        short = self.install.prepared / key[:16]
        full.rename(short)
        before = self.snapshot()
        with patch('install26.build_generation', side_effect=AssertionError('reused generation was rebuilt')):
            self.prepare(verify=True)
            self.prepare()
        self.assertEqual(self.install.current(selection, verify=True)[0], short)
        self.assertEqual(self.snapshot(), before)

        self.graphics_library.write_bytes(b'different runtime')
        self.prepare_update('0.1.8')
        updated = self.install.selection()['input_key']
        self.assertTrue((self.install.prepared / updated).is_dir())
        self.graphics_library.write_bytes(b'graphics runtime')
        with patch('install26.build_generation', side_effect=AssertionError('restore rebuilt the short generation')):
            self.prepare_update('0.1.7')
        restored = self.install.selection()
        self.assertEqual(restored['input_key'], key)
        self.assertEqual(self.install.current(restored, verify=True)[0], short)
        self.assertFalse(full.exists())

    def test_collision_uses_longer_prefix_even_if_short_slot_later_disappears(self):
        from install26 import fingerprint

        def colliding_fingerprint(value):
            return ('c' * 16 + fingerprint(value)[16:]) if isinstance(value, dict) else fingerprint(value)

        self.install_at_launcher_length(160)
        with patch('install26.fingerprint', side_effect=colliding_fingerprint):
            self.prepare()
            first = self.install.selection()['input_key']
            short = self.install.prepared / first[:16]
            first_inventory = (short / prep.STAMP).read_bytes()
            self.graphics_library.write_bytes(b'different runtime')
            self.prepare('0.1.8')
            second = self.install.selection()['input_key']
            longer = self.install.prepared / second[:24]
            self.assertNotEqual(first, second)
            self.assertEqual((short / prep.STAMP).read_bytes(), first_inventory)
            self.assertTrue(longer.is_dir())
            self.prepare('0.1.8', verify=True)
            with patch('install26.build_generation', side_effect=AssertionError('collision restore rebuilt a generation')):
                for data, version, key, generation in (
                    (b'graphics runtime', '0.1.7', first, short),
                    (b'different runtime', '0.1.8', second, longer),
                ):
                    self.graphics_library.write_bytes(data)
                    self.prepare_update(version)
                    selected = self.install.selection()
                    self.assertEqual(selected['input_key'], key)
                    self.assertEqual(self.install.current(selected, verify=True)[0], generation)
                    self.assertEqual((self.install.run / 'libs' / self.graphics_library.name).read_bytes(), data)
                    self.assertTrue(short.is_dir())
                    self.assertTrue(longer.is_dir())
            short.rename(self.install.prepared / first)
            before = self.snapshot()
            self.prepare('0.1.8')
            self.prepare('0.1.8', verify=True)
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(short.exists())
            self.graphics_library.write_bytes(b'graphics runtime')
            self.prepare('0.1.7')
            self.assertEqual(self.install.selection()['input_key'], first)
            self.graphics_library.write_bytes(b'different runtime')
            self.prepare('0.1.8')
            self.assertEqual(self.install.current(self.install.selection(), verify=True)[0], longer)
            self.assertFalse(short.exists())
            self.assertEqual(self.relink.call_count, 1)

    def test_managed_render_height_switches_and_survives_an_update(self):
        with (
            patch.object(prep, 'RESOLUTION_TABLE_OFFSET', 4),
            patch.object(self.relink, 'side_effect', self.fake_render_relink),
        ):
            self.prepare(h2h=True, libc_free=True, render_1080p=True)
            caches = self.seed_shader_caches()
            legacy_key = self.install.selection()['input_key']
            self.prepare(render_height=720)
            run = self.install.run
            lower_key = self.install.selection()['input_key']
            self.assertNotEqual(legacy_key, lower_key)
            inputs = json.loads((run / prep.STAMP).read_bytes())['inputs']
            self.assertEqual(inputs['render_height'], 720)
            self.assertNotIn('render_1080p', inputs)
            self.assertFalse((run / 'app-1080.exe').exists())
            expected = b'head' + struct.pack('<II', 1280, 720) * 9 + b'app.exe'
            self.assertEqual((run / 'app-720.exe').read_bytes(), expected)
            self.assertEqual((run / 'peer' / 'app-h2h-720.exe').read_bytes(),
                             b'head' + struct.pack('<II', 1280, 720) * 9 + b'app-h2h.exe')
            for cache in caches:
                self.assertEqual((cache / 'PPSA30630.bin').read_bytes(), b'warm cache')
            self.prepare('0.1.8')
            self.prepare('0.1.8', verify=True)
            self.assertEqual(self.install.selection()['input_key'], lower_key)
            self.assertEqual(self.relink.call_count, 2)
            self.prepare('0.1.8', render_height=0)
            self.assertFalse((run / 'app-720.exe').exists())
            self.prepare('0.1.8', render_1080p=True)
            self.assertEqual(self.install.selection()['input_key'], legacy_key)
            self.assertEqual(self.relink.call_count, 3)
            for cache in caches:
                self.assertEqual((cache / 'PPSA30630.bin').read_bytes(), b'warm cache')

    @staticmethod
    def fake_render_relink(_dump, stage, _scratch, _relinker, _runtime_bin, h2h, *, libc_free):
        assert libc_free
        for name in prep.BASE_IMAGES + (prep.H2H_IMAGES if h2h else ()):
            (stage / name).write_bytes(b'head' + prep.RESOLUTION_TABLE + name.encode())

    def test_switching_away_from_a_modified_render_image_clears_caches(self):
        with (
            patch.object(prep, 'RESOLUTION_TABLE_OFFSET', 4),
            patch.object(self.relink, 'side_effect', self.fake_render_relink),
        ):
            self.prepare(libc_free=True, render_1080p=True)
            (cache,) = self.seed_shader_caches()
            image = self.install.run / 'app-1080.exe'
            with image.open('ab') as file:
                file.write(b'unrelated change')
            self.prepare(render_height=720)
            self.assertFalse(cache.exists())

    def test_box_score_defaults_on_and_preserves_an_existing_opt_out(self):
        def setting():
            receipt = json.loads((self.install.run / prep.STAMP).read_bytes())
            return receipt['inputs']['box_score_names']

        self.prepare()
        default_key = self.install.selection()['input_key']
        self.assertIs(setting(), True)

        self.prepare(box_score_names=False)
        disabled_key = self.install.selection()['input_key']
        self.assertIs(setting(), False)
        self.assertNotEqual(default_key, disabled_key)
        self.prepare('0.1.8')
        self.prepare('0.1.8', verify=True)
        self.assertIs(setting(), False)
        self.assertEqual(self.install.selection()['input_key'], disabled_key)

        self.prepare('0.1.8', box_score_names=True)
        self.assertIs(setting(), True)
        self.assertEqual(self.install.selection()['input_key'], default_key)
        self.assertEqual(self.relink.call_count, 1)

    def test_accepted_metadata_updates_managed_receipt_without_relink(self):
        self.prepare()
        original_key = self.install.selection()['input_key']
        line = 'accepted: sce_sys/param.json differs only in pubtools'
        accepted = {'sce_sys/param.json': {'sha256': 'f' * 64, 'acceptance': line}}
        self.verify_dump.return_value = accepted

        self.prepare()
        key = self.install.selection()['input_key']
        receipt = json.loads((self.install.run / prep.STAMP).read_bytes())
        self.assertNotEqual(key, original_key)
        self.assertEqual(receipt['inputs']['dump_metadata'], accepted)
        generation, _ = self.install.current(self.install.selection())
        self.assertIn(line, (generation / 'prepare.log').read_text(encoding='utf-8'))
        self.assertEqual(self.relink.call_count, 1)
        self.prepare(verify=True)

    def test_server_only_update_and_rollback_keep_both_shader_caches(self):
        self.prepare(h2h=True)
        first = self.install.selection()
        caches = self.seed_shader_caches()
        image = self.install.run / prep.BASE_IMAGES[0]
        mtime = image.stat().st_mtime_ns
        for version in ('0.1.8', '0.1.7'):
            (self.server / 'server-only.py').write_text(version)
            self.prepare(version)
            selection = self.install.selection()
            self.assertEqual(selection['package']['version'], version)
            self.assertEqual(selection['input_key'], first['input_key'])
            for cache in caches:
                self.assertEqual((cache / 'PPSA30630.bin').read_bytes(), b'warm cache')
            self.assertEqual(image.stat().st_mtime_ns, mtime)
        self.assertEqual(self.relink.call_count, 1)

    def test_tools_update_keeps_cache_when_relink_produces_identical_images(self):
        self.prepare()
        (cache,) = self.seed_shader_caches()
        original = self.install.selection()['input_key']
        (self.library.parent / 'tools' / 'unwrap_self.py').write_bytes(b'updated helper')
        self.prepare('0.1.8')
        self.assertNotEqual(self.install.selection()['input_key'], original)
        self.assertEqual(self.relink.call_count, 2)
        self.assertEqual((cache / 'PPSA30630.bin').read_bytes(), b'warm cache')

    def test_graphics_runtime_change_clears_both_caches_without_relinking(self):
        self.prepare(h2h=True)
        caches = self.seed_shader_caches()
        self.graphics_library.write_bytes(b'next graphics runtime')
        self.prepare('0.1.8')
        self.assertEqual(self.relink.call_count, 1)
        for cache in caches:
            self.assertFalse(cache.exists())

    def test_replacing_a_modified_runtime_file_also_clears_cache(self):
        self.prepare()
        (cache,) = self.seed_shader_caches()
        runtime = self.install.run / 'libs' / self.graphics_library.name
        runtime.write_bytes(b'modified runtime')
        self.prepare()
        self.assertEqual(runtime.read_bytes(), self.graphics_library.read_bytes())
        self.assertFalse(cache.exists())

    def test_engine_change_relinks_and_preserves_player_files(self):
        self.prepare()
        progress = self.install.run / 'dd-state.json'
        progress.write_bytes(b'progress')
        self.relinker.write_bytes(b'next relinker')
        self.prepare('0.1.8')
        self.assertEqual(self.relink.call_count, 2)
        self.assertEqual(progress.read_bytes(), b'progress')
        self.assertEqual((self.install.run / prep.BASE_IMAGES[0]).read_bytes(), b'next relinkerapp.exe')

    def test_online_cache_patch_changes_preparation_once(self):
        with patch.object(prep, 'ONLINE_PATCHES', ()):
            self.prepare()
        previous = self.install.selection()['input_key']
        progress = self.install.run / 'dd-state.json'
        progress.write_bytes(b'progress')

        self.prepare()
        prepared = self.install.selection()['input_key']
        self.assertNotEqual(prepared, previous)
        updated = json.loads((self.install.run / prep.STAMP).read_bytes())
        self.assertEqual(set(updated['inputs']['patches']), set(prep.ONLINE_PATCHES))
        self.assertEqual(progress.read_bytes(), b'progress')
        self.assertEqual(self.relink.call_count, 2)

        self.prepare()
        self.assertEqual(self.install.selection()['input_key'], prepared)
        self.assertEqual(self.relink.call_count, 2)

    def test_rollback_survives_missing_active_prepared_generation(self):
        self.prepare()
        previous = self.install.selection()['input_key']
        self.relinker.write_bytes(b'next relinker')
        self.prepare('0.1.8')
        (cache,) = self.seed_shader_caches()
        missing, _ = self.install.current(self.install.selection())
        shutil.rmtree(missing)
        self.relinker.write_bytes(b'relinker')
        self.prepare()
        self.assertFalse(cache.exists())
        self.assertEqual(self.install.selection()['input_key'], previous)
        self.assertEqual(self.relink.call_count, 2)

    def test_interrupted_switch_recovers_previous_selection_and_run(self):
        self.prepare()
        (cache,) = self.seed_shader_caches()
        before = self.snapshot()
        self.relinker.write_bytes(b'next relinker')
        rename = Path.rename
        image = self.install.run / prep.BASE_IMAGES[0]

        def interrupt(path, target):
            if target == image:
                raise SimulatedInterruption
            return rename(path, target)

        with patch.object(Path, 'rename', interrupt), self.assertRaises(SimulatedInterruption):
            self.prepare('0.1.8')
        self.assertTrue(self.install.pending.exists())
        self.assertFalse(cache.exists())
        self.install.recover()
        self.assertFalse(self.install.pending.exists())
        actual = self.snapshot()
        self.assertEqual({name: actual[name] for name in before}, before)

    def test_committed_switch_keeps_the_new_run_during_recovery(self):
        self.prepare()
        self.relinker.write_bytes(b'next relinker')
        recover = self.install.recover

        def interrupt_after_select():
            if self.install.pending.exists():
                raise SimulatedInterruption
            recover()

        with patch.object(self.install, 'recover', interrupt_after_select), self.assertRaises(SimulatedInterruption):
            self.prepare('0.1.8')
        self.assertEqual(self.install.selection()['package']['version'], '0.1.8')
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'needs recovery'):
            self.prepare('0.1.8', verify=True)
        self.assertEqual(self.snapshot(), before)
        recover()
        self.assertFalse(self.install.pending.exists())
        self.prepare('0.1.8', verify=True)

    def test_verify_only_writes_nothing_on_success_or_failure(self):
        self.prepare()
        before = self.snapshot()
        self.prepare(verify=True)
        self.assertEqual(self.snapshot(), before)
        (self.install.run / prep.BASE_IMAGES[0]).write_bytes(b'corrupt')
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.prepare(verify=True)
        self.assertEqual(self.snapshot(), before)

    def test_both_libc_modes_switch_and_reuse(self):
        self.prepare()
        linked = self.install.selection()['input_key']
        guest = self.install.run / prep.GUEST_LIBC
        self.assertTrue(guest.is_file())
        self.prepare(libc_free=True)
        self.assertFalse(guest.exists())
        self.assertNotEqual(self.install.selection()['input_key'], linked)
        self.prepare(libc_free=False)
        self.assertTrue(guest.is_file())
        self.assertEqual(self.install.selection()['input_key'], linked)
        self.assertEqual(self.relink.call_count, 2)

    def migrate_fixture(self, version, *, hardlinks, interrupt=False, stale_zip=False):
        from PIL import Image
        from card_art_runtime import publisher_texture
        from card_import26 import ITEMS_URL, META_URL, digest, encode, import_catalogue

        legacy = self.install.root.parent / 'legacy'
        old_run = legacy / 'out' / 'launcher-legacy'
        (old_run / '_sd').mkdir(parents=True)
        (old_run / '_sd' / 'save.bin').write_bytes(b'legacy player files')
        (old_run / 'dd-state.json').write_bytes(b'{"version":1}')
        (legacy / 'show26-package.json').write_bytes(encode({'format': 1, 'version': version}))
        (old_run / prep.STAMP).write_bytes(encode({'inputs': {
            'title': prep.TITLE, 'version': prep.VERSION, 'eboot_sha256': prep.EBOOT_SHA256,
            'package_version': version,
        }}))
        content = legacy / 'server' / 'content' / prep.TITLE
        raw = content / 'card-art'
        raw.mkdir(parents=True)
        uuid = 'a' * 32
        url = f'https://cards.theshow.com/mlb26/{uuid}-baked-lg.webp'
        card = dict(uuid=uuid, type='mlb_card', name='Fixture Player', series='Live', rarity='Diamond',
                    team='Mets', team_short_name='NYM', display_position='CF', ovr=90, baked_img_lg=url)
        responses = {
            META_URL: dict(series=[dict(name='Live', series_id=1)], sets=['']),
            ITEMS_URL.format(page=1): dict(page=1, total_pages=1, per_page=1, items=[card]),
        }
        import_catalogue(content / 'cards', fetch=lambda url: encode(responses[url]))
        picture = io.BytesIO()
        Image.new('RGB', (32, 32), 'red').save(picture, 'WEBP')
        webp = picture.getvalue()
        filename = uuid + '.webp'
        (raw / filename).write_bytes(webp)
        (raw / 'manifest.json').write_bytes(encode({'files': {
            filename: {'url': url, 'size': len(webp), 'sha256': digest(webp)},
        }}))
        (old_run / 'card-art').mkdir()
        archive = publisher_texture(uuid, webp)
        legacy_zip = old_run / 'card-art' / f'{uuid}.zip'
        legacy_zip.write_bytes(archive)
        if stale_zip:
            updated = io.BytesIO()
            Image.new('RGB', (32, 32), 'blue').save(updated, 'WEBP')
            webp = updated.getvalue()
            raw_file = raw / filename
            raw_file.write_bytes(webp)
            newer = legacy_zip.stat().st_mtime_ns + 2_000_000_000
            os.utime(raw_file, ns=(newer, newer))
            (raw / 'manifest.json').write_bytes(encode({'files': {
                filename: {'url': url, 'size': len(webp), 'sha256': digest(webp)},
            }}))
            archive = publisher_texture(uuid, webp)
        (old_run / '_PipelineCache').mkdir()
        (old_run / '_PipelineCache' / 'shader').write_bytes(b'stale cache')
        (old_run / 'peer').mkdir()
        (old_run / 'peer' / 'unknown-progress').write_bytes(b'kept with legacy')
        source_files = (*tuple((content / 'cards').iterdir()), raw / filename)
        if hardlinks:
            for source in source_files:
                os.link(source, legacy / source.name)
                self.assertEqual(source.stat().st_nlink, 2)

        args = SimpleNamespace(
            dump=self.dump, output=self.install.run, import_cache=self.install.cache,
            legacy_package=legacy, carry_from=old_run, carry_check=False,
            package_version='0.1.7', build=self.build, runtime_bin=self.library.parent, openssl=None,
            fetch_cards=False, fetch_card_art=False, h2h=None, render_1080p=None, box_score_names=None,
            libc_free=None, verify_only=False, update_in_place=False,
        )
        with (
            patch.object(prep.shutil, 'which', return_value=sys.executable),
            patch.object(prep, 'fetch_cards', side_effect=AssertionError('migration contacted the publisher')),
            patch('carry26.validate_dd') as validate,
            patch('carry_cards26.publisher_texture', wraps=publisher_texture) as render,
        ):
            if interrupt:
                from install26 import atomic_record

                def interrupt_before_select(path, value):
                    if path == self.install.selection_path:
                        raise SimulatedInterruption
                    atomic_record(path, value)

                with patch('install26.atomic_record', side_effect=interrupt_before_select):
                    with self.assertRaises(SimulatedInterruption):
                        prep.carry_run(args)
                self.assertTrue(self.install.pending.exists())
                self.assertTrue(self.install.run.is_dir())
                self.assertFalse(self.install.selection_path.exists())
                alternate = self.install.root.parent / 'other-legacy'
                shutil.copytree(legacy, alternate)
                other_args = SimpleNamespace(**vars(args))
                other_args.legacy_package = alternate
                other_args.carry_from = alternate / old_run.relative_to(legacy)
                with self.assertRaisesRegex(ValueError, 'belongs to a different legacy migration'):
                    prep.carry_run(other_args)
            self.assertEqual(prep.carry_run(args), 0)
        self.assertEqual(render.call_count, int(stale_zip))
        self.assertEqual(prep.plain_path(validate.call_args.kwargs['imported_path']),
                         self.install.cache / 'cards' / 'items-mlb_card.json')
        receipt = json.loads((self.install.run / 'carry-over.json').read_bytes())
        if not interrupt:
            self.assertEqual(receipt['card_cache']['copied'], len(source_files))
            self.assertEqual(receipt['card_cache']['linked'], 0)
            self.assertEqual(receipt['card_cache']['textures']['reused'], int(not stale_zip))
        self.assertFalse(self.install.pending.exists())
        self.assertEqual(receipt['legacy_cleanup']['unclassified_run_entries'], ['peer'])
        self.assertFalse((self.install.run / '_PipelineCache').exists())
        self.assertEqual((self.install.run / '_sd' / 'save.bin').read_bytes(), b'legacy player files')
        self.assertEqual((self.install.cache / 'textures' / self.install.selection()['art_key'] /
                          f'{uuid}.zip').read_bytes(), archive)
        targets = {}
        for source in source_files:
            target = self.install.cache / source.relative_to(content)
            self.assertFalse(os.path.samefile(source, target))
            self.assertEqual(target.stat().st_nlink, 1)
            targets[target] = source.read_bytes()
        shutil.rmtree(legacy)
        for target, data in targets.items():
            self.assertEqual(target.read_bytes(), data)

    def test_migrates_015_files_with_verified_texture_reuse(self):
        self.migrate_fixture('0.1.5', hardlinks=False)

    def test_migrates_016_hard_links_into_independent_copies(self):
        self.migrate_fixture('0.1.6', hardlinks=True)

    def test_migration_retry_recovers_a_staged_but_unselected_run(self):
        self.migrate_fixture('0.1.6', hardlinks=True, interrupt=True)

    def test_migration_rebuilds_legacy_zip_older_than_its_raw_picture(self):
        self.migrate_fixture('0.1.6', hardlinks=False, stale_zip=True)

    def test_art_regenerates_only_for_changed_pictures_or_format(self):
        from PIL import Image
        import carry_cards26 as art

        raw = self.install.cache / 'card-art'
        raw.mkdir(parents=True)
        same = 'a' * 32
        changed = 'b' * 32
        Image.new('RGB', (48, 48), 'red').save(raw / f'{same}.webp', 'WEBP')
        Image.new('RGB', (48, 48), 'blue').save(raw / f'{changed}.webp', 'WEBP')
        with patch.object(art, 'publisher_texture', wraps=art.publisher_texture) as render:
            self.prepare()
            before = self.install.selection()['art_key']
            self.assertEqual(render.call_count, 2)
            self.prepare('0.1.8')
            self.assertEqual(self.install.selection()['art_key'], before)
            self.assertEqual(render.call_count, 2)
            Image.new('RGB', (48, 48), 'green').save(raw / f'{changed}.webp', 'WEBP')
            self.prepare('0.1.8')
            after = self.install.selection()['art_key']
            self.assertNotEqual(after, before)
            self.assertEqual(render.call_count, 3)
            self.assertEqual(render.call_args.args[0], changed)
            with patch.object(art, 'TEXTURE_FORMAT', art.TEXTURE_FORMAT + 1):
                self.prepare('0.1.8')
                self.assertNotEqual(self.install.selection()['art_key'], after)
                self.assertEqual(render.call_count, 5)
        self.assertEqual(self.relink.call_count, 1)

    def test_missing_texture_generation_is_rebuilt_from_local_cache(self):
        from PIL import Image

        raw = self.install.cache / 'card-art'
        raw.mkdir(parents=True)
        Image.new('RGB', (48, 48), 'red').save(raw / ('a' * 32 + '.webp'), 'WEBP')
        self.prepare()
        key = self.install.selection()['art_key']
        prepared = self.install.cache / 'textures' / key
        shutil.rmtree(prepared)
        self.prepare()
        self.assertEqual(self.install.selection()['art_key'], key)
        self.assertTrue(prepared.is_dir())
        self.assertEqual(self.relink.call_count, 1)


if __name__ == '__main__':
    unittest.main()
