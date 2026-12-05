# Agent guidance for MLB The Show 26 PC

These instructions apply to work in this repository and to pull-request review.

## Sources of truth

Start with [README.md](README.md). Follow `tools/prepare26.py`, `tools/install26.py`, `tools/set26.py`, `tools/package26.py` and `tools/play26.py` for the setup and package paths. Read `server/olserver.py` and the affected `server/dd_*.py` tests and implementation for local service changes. Runtime patch manifests are in `anykyty/patches/`.

Use `main`. For runtime changes, name the exact AnyKyty source revision and package build you tested. Preserve source credits, third-party notices and licence boundaries.

## Content and privacy

Use the [contribution rules](CONTRIBUTING.md#what-belongs-in-git) for every file, test, log and attachment. Keep all game and firmware content, keys, disassembly/decompiler output, shader dumps, captures, game text beyond a few words, and personal data outside the tree. Use synthetic fixtures and document observable formats and behaviour in your own words. Keep original and modified game files, including mod packs built from them, out of this repository's pull requests, issues and attachments. See the [mod contribution rules](CONTRIBUTING.md#mods) and the launcher's [mod format documentation](https://github.com/ChronoRixun/show-pc-launcher/blob/main/docs/mods.md).

Run `python tools/check_no_game_content.py --staged` before every commit and review the staged content and its provenance yourself. Review exact-path allowlist entries against the Git blob and its provenance.

## Implementation and review

- Review server protocol fields, save and progression compatibility, retry behaviour and authored content revisions. Keep fixtures generated and separate from player data.
- Follow the package manifest, part validation, setup migration and rollback paths together. Check that users can retry an interrupted update while keeping saves and cards.
- For runtime patches, verify the matching build identifiers and review shader/translation correctness, Pascal/Turing fallbacks and memory budgets. Record GPU and driver coverage and limits.

Review the code along its normal call paths. For a finding, give the file and line, trigger and consequence. Keep test data synthetic and report the tests, skips and remaining uncertainty. Get the maintainer's approval for publishing, releases, deployment, desktop testing or game launches.

## Validation

The published runtime source archive contains `docs/dev/BUILD.md`. Follow the [README source and licence instructions](README.md#files-and-licences) for the exact AnyKyty and FFmpeg inputs. There is no native build entry point in this checkout.

Run the local service and setup/packaging tests from the root on Windows:

~~~powershell
python -m unittest discover -s server
python -m unittest discover -s tools
~~~

For fresh-clone TLS tests, create local fixture certificates in `server/certs/` with `create_certificates` in [tools/prepare26.py](tools/prepare26.py) and OpenSSL 3. Some server tests require a prepared game-data run, and a shader-selection test loads `tools/pad_input.py` from the matching AnyKyty source under `anykyty/AnyKyty-26/`. Keep those inputs outside Git and record missing prerequisites or skips.

~~~bash
python tools/check_no_game_content.py --self-test
python tools/check_no_game_content.py --staged
python tools/check_no_game_content.py --all
~~~
