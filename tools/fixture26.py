"""Generate the tiny two-release Show 26 update feed for loopback tests."""

import argparse
from pathlib import Path

from notices26 import INSTALLED, REQUIRED, server_notice, source_link, tools_terms
from parts26 import json_bytes, staged_tree, write_release


REPO = 'ChronoRixun/show26-pc'
VERSIONS = ('0.1.7-fixture', '0.1.7-fixture.1')


def fixture_notices(versions):
    files = {path: b'fixture notice' for path in INSTALLED | REQUIRED['source']}
    files['licenses/MIT.txt'] = b'Permission is hereby granted (fixture)'
    files['server/LICENSE.xml'] = server_notice(files['licenses/MIT.txt'])
    # The loopback feed specifically exercises server-only updates. Both
    # synthetic source references are known before the first fixture is made.
    files['README.md'] = b'\n'.join(map(source_link, versions)) + b'\n' + tools_terms(files.__getitem__)
    return files


def fixture_payload():
    return {
        **fixture_notices(VERSIONS),
        'runtime/relinker.exe': b'Fixture only: Windows relinker goes here.\n',
        'runtime/libs/libc.prx': b'Fixture only: built runtime libraries go here.\n',
        'runtime/tools/cert_write.exe': b'Fixture only: certificate utility goes here.\n',
        'runtime/tools/gen_key.exe': b'Fixture only: certificate utility goes here.\n',
        'server/olserver.py': b'# Show 26 fixture server revision A\n',
        'server/servers_local.xml': b'<fixture/>\n',
        'tools/prepare26.py': b'# Fixture only: package preparation script\n',
        'tools/play26.py': b'# Fixture only: package play script\n',
        'python/python.exe': b'Fixture only: embeddable Windows Python goes here.\n',
        'python/python314._pth': b'python314.zip\n.\n../tools\n../server\n../python-packages\n',
        'python-packages/PIL/__init__.py': b'# Fixture only: installed Pillow files go here\n',
        'source/AnyKyty-26.tar.gz': b'Fixture only: matching runtime source archive goes here.\n',
        'source/build-info.json': json_bytes({'fixture': True}),
    }


def release_row(folder, port):
    return {
        'tag_name': folder.name,
        'prerelease': True,
        'draft': False,
        'assets': [{
            'name': asset.name,
            'size': asset.stat().st_size,
            'browser_download_url': f'http://127.0.0.1:{port}/{REPO}/releases/download/{folder.name}/{asset.name}',
        } for asset in sorted(folder.iterdir())],
    }


def readme(port):
    return f"""# Show 26 multipart loopback fixture

Use a launcher 1.4.0 fixture build and select the beta Show 26 channel.
From the Show 26 project root, serve these files on IPv4 loopback.

```powershell
python -B -m http.server {port} --bind 127.0.0.1 --directory out/fixture-017
```

In the shell that starts the launcher fixture, set
`$env:LAUNCHER_FIXTURE_PORT = '{port}'`. Enable its isolated test instance
with `-portable -test-instance show26-017`.

The active release list is `repos/{REPO}/releases`. It starts with
`v{VERSIONS[0]}`. After the first fetch, offer the second release and
run the update check from the same launcher test instance and digest cache.

```powershell
Copy-Item out/fixture-017/feeds/updated.json out/fixture-017/repos/{REPO}/releases
```

The launcher should fetch the new index and only the changed server ZIP
when the first set's archives are still cached. The runtime, tools and
Python rows are identical. Copy `feeds/initial.json` over the active list to
reset the offer. Both tags carry the legacy full ZIP and index too.

The stand-in runtime files occupy `runtime/relinker.exe` and `runtime/libs/`.
The embeddable Python files would go under `python/` and Pillow under
`python-packages/`. These tiny payloads exercise package and download checks.
They cannot prepare a dump, start the game, or produce a readiness receipt.

To assemble the fixture independently from the project root, use a new
destination directory.

```powershell
python -B tools/parts26.py assemble out/fixture-017/{REPO}/releases/download/v{VERSIONS[1]}/set.json out/fixture-017-assembled
```
"""


def make_fixture(output, port):
    if not 1 <= port <= 65535:
        raise ValueError('fixture port must be between 1 and 65535')
    with staged_tree(output) as stage:
        downloads = stage / REPO / 'releases/download'
        downloads.mkdir(parents=True)
        first, second = (downloads / f'v{version}' for version in VERSIONS)
        files = fixture_payload()
        write_release(first, files, VERSIONS[0], 'beta')
        files['server/olserver.py'] = b'# Show 26 fixture server revision B\n'
        write_release(second, files, VERSIONS[1], 'beta', previous=first / 'set.json')
        initial = [release_row(first, port)]
        updated = [release_row(second, port), *initial]
        feeds = stage / 'feeds'
        feeds.mkdir()
        (feeds / 'initial.json').write_bytes(json_bytes(initial))
        (feeds / 'updated.json').write_bytes(json_bytes(updated))
        endpoint = stage / 'repos' / REPO / 'releases'
        endpoint.parent.mkdir(parents=True)
        endpoint.write_bytes(json_bytes(initial))
        (stage / 'README.md').write_text(readme(port), encoding='utf-8', newline='\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'out/fixture-017')
    parser.add_argument('--port', type=int, default=8177)
    args = parser.parse_args()
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        make_fixture(args.output, args.port)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Fixture failed: {error}\n')
    print(f'Wrote loopback fixture at {args.output.absolute()}')


if __name__ == '__main__':
    main()
