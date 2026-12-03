"""Write the show26-set.json release asset the show-pc launcher reads.

Schema 1, strict: no other fields. Usage:
    python tools/set26.py out/package/show26-pc-0.1.5.zip --channel beta|stable [--out path]

channel is "beta" exactly when the GitHub release is a pre-release, else "stable".
"""

import argparse
import hashlib
import json
from pathlib import Path
import re

MIN_LAUNCHER = '1.2.1'
NAME = re.compile(r'show26-pc-(\d+\.\d+\.\d+)\.zip')


def set_record(package: Path, channel: str) -> dict:
    match = NAME.fullmatch(package.name)
    if not match:
        raise ValueError(f'expected show26-pc-<version>.zip, got {package.name}')
    if channel not in ('beta', 'stable'):
        raise ValueError('channel must be beta or stable')
    digest = hashlib.sha256()
    with package.open('rb') as source:
        for block in iter(lambda: source.read(1 << 20), b''):
            digest.update(block)
    return {
        'schema': 1, 'game': 'show26', 'version': match.group(1), 'channel': channel,
        'min_launcher': MIN_LAUNCHER,
        'package': {'name': package.name, 'size': package.stat().st_size, 'sha256': digest.hexdigest()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('package', type=Path)
    parser.add_argument('--channel', required=True, choices=('beta', 'stable'))
    parser.add_argument('--out', type=Path, help='default: show26-set.json next to the package')
    args = parser.parse_args()
    out = args.out or args.package.with_name('show26-set.json')
    out.write_text(json.dumps(set_record(args.package, args.channel), separators=(',', ':')) + '\n',
                   encoding='utf-8', newline='\n')
    print(f'Wrote {out}')


if __name__ == '__main__':
    main()
