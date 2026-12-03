import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import play26
from uniform_cache26 import (
    COMPRESSOR_HASHES, READBACK_SWITCH, SHADER_SELECTION, readback_forced, readback_requested, repair_blank_uniforms,
)


def texture(name, pixels):
    record = bytearray(0x2a0)
    struct.pack_into('<8s5I', record, 0, b'TX12PS5\0', 12, len(record) + len(pixels),
                     len(record) + len(pixels), 1, 0x130)
    record[0x30:0x30 + len(name)] = name
    struct.pack_into('<I', record, 0x80, len(pixels))
    struct.pack_into('<I', record, 0x154, len(record))
    return record + pixels


def uniform(jersey, pants, *, socks=b'', palette=b'\x01' * 32):
    header = bytearray(0x180)
    struct.pack_into('<4sHH4sI', header, 0, b'VERS', 2, 12, b'DUNI', 0x30168)
    records = [
        texture(b'ColorPalette', palette),
        texture(b'pants-color', pants),
        texture(b'jersey-color', jersey),
        texture(b'pants-normal', pants),
        texture(b'jersey-normal', jersey),
    ]
    if socks:
        records.append(texture(b'StanceSocks-color', socks))
    sizes = [len(record) for record in records]
    return header + b''.join(records) + struct.pack('<45I', *sizes, *([0] * (45 - len(sizes))))


class UniformCacheTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = [
            self.root / 'download0' / 'ARENAUNIFORMS' / side / 'GENERATEDUNIFORM.BIN'
            for side in ('HOME', 'AWAY')
        ]
        for path in self.files:
            path.parent.mkdir(parents=True)

    def test_backs_up_entirely_zero_and_metadata_only_caches(self):
        for path, data in zip(self.files, (bytes(512), uniform(bytes(128), bytes(128), socks=b'x'))):
            path.write_bytes(data)
        self.assertEqual(repair_blank_uniforms(self.root), 2)
        for path in self.files:
            self.assertFalse(path.exists())
            self.assertTrue(path.with_suffix('.BIN.blank-bak').exists())
        self.assertEqual(repair_blank_uniforms(self.root), 0)

    def test_keeps_a_single_backup_of_the_current_blank_cache(self):
        path = self.files[0]
        path.with_suffix('.BIN.blank-bak').write_bytes(b'older')
        data = uniform(bytes(32), bytes(32))
        path.write_bytes(data)
        self.assertEqual(repair_blank_uniforms(self.root), 1)
        self.assertEqual(path.with_suffix('.BIN.blank-bak').read_bytes(), data)

    def test_preserves_populated_or_unrecognized_caches(self):
        path = self.files[0]
        blank = bytes(32)
        valid = uniform(blank, blank)
        for data in (b'', b'not a uniform', valid[:-1], uniform(blank, blank, palette=blank),
                     uniform(b'\x01' + blank, blank), uniform(blank, blank + b'\x01')):
            with self.subTest(size=len(data), prefix=data[:8]):
                path.write_bytes(data)
                self.assertEqual(repair_blank_uniforms(self.root), 0)
                self.assertEqual(path.read_bytes(), data)
                self.assertFalse(path.with_suffix('.BIN.blank-bak').exists())

    def test_switch_is_on_unless_set_to_zero(self):
        self.assertTrue(readback_requested({}))
        self.assertTrue(readback_requested({READBACK_SWITCH: '1'}))
        self.assertFalse(readback_requested({READBACK_SWITCH: '0'}))
        self.assertTrue(readback_forced({READBACK_SWITCH: '1'}))
        self.assertFalse(readback_forced({}))

    def test_runtime_support_needs_the_driver_switch(self):
        libs = self.root / 'lane' / 'libs'
        self.assertFalse(play26.readback_supported(self.root / 'lane'))
        libs.mkdir(parents=True)
        (libs / 'libSceAgcDriver.prx').write_bytes(b'old driver')
        self.assertFalse(play26.readback_supported(self.root / 'lane'))
        (libs / 'libSceAgcDriver.prx').write_bytes(b'x' + SHADER_SELECTION.encode('ascii') + b'y')
        self.assertTrue(play26.readback_supported(self.root / 'lane'))

    def test_launcher_forwards_shader_selection_unless_opted_out(self):
        for supplied in (None, '0', '1'):
            with self.subTest(switch=supplied):
                environment = {SHADER_SELECTION: 'deadbeef'}
                if supplied is not None:
                    environment[READBACK_SWITCH] = supplied
                with patch.dict('os.environ', environment, clear=True):
                    inherited = play26.game_environment(self.root, local=True, guarded=True)
                    self.assertNotIn(SHADER_SELECTION, inherited)
                    with patch.object(play26, 'spawn') as spawn:
                        play26.start_game(self.root, 'a', 'online', 'app-online.exe', inherited,
                                          self.root, 65, True, None)
                    expected = None if supplied == '0' else ','.join(COMPRESSOR_HASHES)
                    self.assertEqual(spawn.call_args.args[2].get(SHADER_SELECTION), expected)
