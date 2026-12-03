"""Detect recoverable blank Show 26 generated uniform caches."""

import os
import stat
from struct import Struct, unpack_from


READBACK_SWITCH = 'BB_SHOW_UNIFORM_READBACK'
SHADER_SELECTION = 'KYTY_READBACK_STORAGE_SHADER_HASHES'
COMPRESSOR_HASHES = (
    '7cd6fe7bc9ab0294', '88436d76d409da2d', '3951d513e60af22f',
    '7e3757ff0e8101b3', 'aeb64b59e9731176', 'a2accb2cf601af59',
    '4c217af82918aebd', 'a9acdcdccde19fff',
)


def readback_requested(environ=os.environ):
    """Read-back is on by default; BB_SHOW_UNIFORM_READBACK=0 turns it off."""
    return environ.get(READBACK_SWITCH, '1').strip() != '0'


def readback_forced(environ=os.environ):
    return environ.get(READBACK_SWITCH, '').strip() == '1'


UNIFORM_HEADER = b'VERS\x02\0\x0c\0DUNI\x68\x01\x03\0'
TEXTURE_MAGIC = b'TX12PS5\0\x0c\0\0\0'
FIRST_TEXTURE = 0x180
RECORD_SIZES = Struct('<45I')
GARMENTS = {b'jersey-color', b'pants-color', b'jersey-normal', b'pants-normal'}


def is_zero_range(file, size):
    while size:
        block = file.read(min(size, 1024 * 1024))
        if not block or block.count(0) != len(block):
            return False
        size -= len(block)
    return True


def is_blank_uniform(file, size):
    header = file.read(len(UNIFORM_HEADER))
    if not header or header == bytes(len(header)):
        return bool(size) and file.tell() <= size and is_zero_range(file, size - file.tell())
    footer = size - RECORD_SIZES.size
    if header != UNIFORM_HEADER or footer < FIRST_TEXTURE:
        return False
    file.seek(footer)
    table = file.read(RECORD_SIZES.size)
    if len(table) != RECORD_SIZES.size:
        return False
    sizes = RECORD_SIZES.unpack(table)
    if sum(sizes) != footer - FIRST_TEXTURE:
        return False
    offset = FIRST_TEXTURE
    blank = set()
    for length in filter(None, sizes):
        if length < 0x158:
            return False
        file.seek(offset)
        texture = file.read(0x158)
        if (len(texture) != 0x158 or not texture.startswith(TEXTURE_MAGIC)
                or unpack_from('<II', texture, 0xc) != (length, length)):
            return False
        name = texture[0x30:0x70].split(b'\0', 1)[0]
        if offset == FIRST_TEXTURE and name != b'ColorPalette':
            return False
        if name in GARMENTS or offset == FIRST_TEXTURE:
            payload_size = unpack_from('<I', texture, 0x80)[0]
            payload_start = unpack_from('<I', texture, 0x154)[0]
            if (not payload_size or payload_start < 0x158
                    or payload_start + payload_size != length):
                return False
            file.seek(offset + payload_start)
            zero = is_zero_range(file, payload_size)
            if offset == FIRST_TEXTURE and zero:
                return False
            if name in GARMENTS:
                if not zero or name in blank:
                    return False
                blank.add(name)
        offset += length
    return blank == GARMENTS


def repair_blank_uniforms(run):
    repaired = 0
    for side in ('HOME', 'AWAY'):
        path = run / 'download0' / 'ARENAUNIFORMS' / side / 'GENERATEDUNIFORM.BIN'
        if path.resolve() != path:
            continue
        try:
            info = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        with path.open('rb') as file:
            opened = os.fstat(file.fileno())
            if not os.path.samestat(info, opened) or not is_blank_uniform(file, opened.st_size):
                continue
        latest = path.stat(follow_symlinks=False)
        if not os.path.samestat(opened, latest) or (
                latest.st_size, latest.st_mtime_ns) != (opened.st_size, opened.st_mtime_ns):
            continue
        backup = path.with_suffix('.BIN.blank-bak')
        path.replace(backup)
        print(f'Backed up blank generated uniform {path} to {backup}', flush=True)
        repaired += 1
    return repaired
