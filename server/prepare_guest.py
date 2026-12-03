"""Install the loopback root in a private copy of the pinned AnyKyty PE."""

import argparse
import hashlib
import ssl
import struct
from pathlib import Path

APP_SHA256 = 'e245df318518feb878672695fd4be67b787e15115df7ef668fe1596722cf0501'
# The head-to-head relink with the listener, waits, startup-reset, ping and rematch patches
# (notes/server/step7-head-to-head.md) keeps the trust bundle at the same RVA.
H2H_REMATCH_SHA256 = '40df1f163a76ca71a9bdffdca963e9412de082bf73bfc56548f1f9162ba8f141'
# Test variant: the rematch relink plus anykyty/patches/show26-h2h-online-bypass.toml.
H2H_BYPASS_SHA256 = 'f18d301af5bc1d5e49517388b69994d9b3ffbb3b87c8e03ad9d022af9d58569b'
PINNED = {APP_SHA256, H2H_REMATCH_SHA256, H2H_BYPASS_SHA256}
LIBC_FREE_PINNED = {
    'f6b9ee211b746de18bfe5fea8654c183a8401b473fb9abd4005e9b041df6005f',
    '3b1012863e131d81810843c850c74e11457d5ab767e90985d1ef525a1523b7b4',
    'c9b28694b5ba163feb71ddb46d5cc510438285f2a4a72ab3a6c8e5a89a24f50a',
}
ONLINE_CACHE_SHA256 = 'ebd3e986972b5b426dc7408afddb4ec0596c4193b8763f3caf5486f1720768a0'
LIBC_FREE_ONLINE_CACHE_SHA256 = '13b6f7a594987ebe80ecf5453cc0467db472398e95ffe8383efe0d7c5b07defb'
TRUST_RVA = 0x2C5104B
TRUST_LENGTH = 6863
TRUST_SHA256 = 'cd354ba3887ee7e779ccbdb4db8d39ea68767ff4bbcdc91ab8d08ea2903d464a'


def section_offset(image, rva, size):
    pe_offset = struct.unpack_from('<I', image, 0x3c)[0]
    if image[:2] != b'MZ' or image[pe_offset:pe_offset + 4] != b'PE\0\0':
        raise ValueError('input is not a PE')
    section_count = struct.unpack_from('<H', image, pe_offset + 6)[0]
    optional_size = struct.unpack_from('<H', image, pe_offset + 20)[0]
    section_table = pe_offset + 24 + optional_size
    for i in range(section_count):
        address, raw_size, pointer = struct.unpack_from('<III', image, section_table + i * 40 + 12)
        if address <= rva and rva + size <= address + raw_size:
            return pointer + rva - address
    raise ValueError('trust region is outside PE file data')


def install_root(original, output, ca, *, libc_free=False, online_cache_budget=False):
    if original.resolve() == output.resolve():
        raise ValueError('output must be a different executable')
    image = bytearray(original.read_bytes())
    digest = hashlib.sha256(image).hexdigest()
    fingerprint = f'observed SHA-256 {digest}, {len(image)} bytes'
    if online_cache_budget:
        pinned = {LIBC_FREE_ONLINE_CACHE_SHA256 if libc_free else ONLINE_CACHE_SHA256}
    else:
        pinned = LIBC_FREE_PINNED if libc_free else PINNED
    if digest not in pinned:
        raise ValueError(f'unexpected PPSA30630 01.018.000 AnyKyty executable ({fingerprint})')
    offset = section_offset(image, TRUST_RVA, TRUST_LENGTH + 1)
    if (hashlib.sha256(image[offset:offset + TRUST_LENGTH]).hexdigest() != TRUST_SHA256 or
            image[offset + TRUST_LENGTH] != 0):
        raise ValueError(f'guest trust bundle differs from the pinned bytes ({fingerprint})')

    pem = ca.read_bytes().replace(b'\r\n', b'\n').strip() + b'\n'
    if len(pem) > TRUST_LENGTH or pem.count(b'-----BEGIN CERTIFICATE-----') != 1 or b'PRIVATE KEY' in pem:
        raise ValueError('expected one public PEM CA certificate')
    parsed = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    parsed.load_verify_locations(cadata=pem.decode('ascii'))
    if parsed.cert_store_stats()['x509_ca'] != 1:
        raise ValueError('certificate is not a CA')

    image[offset:offset + TRUST_LENGTH] = pem.ljust(TRUST_LENGTH, b'\0')
    with output.open('xb') as executable:
        executable.write(image)
    print(f'Installed the local trust root at PE RVA {TRUST_RVA:#x} in {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('ca', type=Path)
    parser.add_argument('--libc-free', action='store_true')
    parser.add_argument('--online-cache-budget', action='store_true')
    args = parser.parse_args()
    install_root(args.original, args.output, args.ca, libc_free=args.libc_free,
                 online_cache_budget=args.online_cache_budget)
