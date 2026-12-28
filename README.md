# show26-pc

MLB The Show 26 on a Windows PC, from your own PS5 copy, with a local stand-in for the online Diamond Dynasty card mode.

This project runs your own decrypted PS5 copy of *MLB The Show 26* (`PPSA30630`, update `01.018.000`) on Windows through [AnyKyty](https://github.com/simnJS/AnyPS5), which is built on AnyPS5 and the Kyty graphics core. It also includes a small server that runs on your own machine and answers the game where the publisher's servers would, so Diamond Dynasty and its single-player modes work without the publisher's servers. It contains none of the game's files: you supply your own copy.

**Status: 0.1.18, an early release.** Exhibition, Road to the Show and Diamond Dynasty's single-player modes work, with programs, Team Affinity, Conquest, Showdown, Mini Seasons, Moments and Diamond Quest content. Franchise starts, simulates, saves and loads; we haven't played one through yet, so please tell us how far you get. Storylines isn't available yet: the game says so and returns to the menu. Copies extracted from a PKG are supported, and with launcher 1.4.0 updates download only the parts that changed and keep your saves and cards. Mod packs (text, rosters, card art) work through the Mods page of launcher 1.9.7 or newer. 0.1.16 fixes the card download, which stopped after The Show's site added cards from a new series. 0.1.15 fixes black faces on created and generated players and the crash at Great American Ball Park (Cincinnati), prepares shaders before the title screen, and tells you when game files are missing or damaged. Head-to-head is not in yet, and Diamond Quest is not fully tested. The beta fixes long hair that stuck out or covered the face, and it makes Set up easier: it rebuilds a changed `FILELIST_PS5.BIN` from your own game files and says what is wrong when it stops. It also adds an experimental tool that turns your own ZIP of the Korean PS5 community translation (version 066) into a local mod. This repository contains nothing from the translation. It adds the free Holiday Bundle to the Diamond Dynasty shop, a World Baseball Classic Mini Season with a tournament, and an offline check of the downloaded card files (`--verify-cards`). Beta.2 removes the second of two short hitches after a pitch on cards with about 12 GB or more, and turns on lighter shadows by default on 8 GB cards. 0.1.18-beta.3 fixes a crash while a stadium loads, seen on a graphics card with 8 GB. 0.1.18-beta.4 adds an experimental switch for a shorter pause before pitches, off by default; it needs launcher 1.9.16-beta.2 or newer. 0.1.18-beta.5 fixes the stadium light with that switch on, a hang that could happen when you close the game, and blank names in the Korean translation. 0.1.18-beta.6 starts even when the recorded list of shaders is damaged or a leftover temporary file is in the way, no longer hides all saves when one can't be read, and returns to 60 FPS after you move the window to another monitor. Show 26 also keeps working after you move the whole launcher folder to another place on the same drive with File Explorer (not to another drive).

**Community:** join [The Show PC Community on Discord](https://discord.gg/uJ729Q9TYJ) for help and news.

## Download

Get the latest `show26-pc-*.zip` from [Releases](https://github.com/ChronoRixun/show26-pc/releases). Check its SHA-256 against the release notes, then follow the setup below. Or use [the show-pc launcher](https://github.com/ChronoRixun/show-pc-launcher/releases) 1.2.0 or later: its Show 26 tile checks your dump, sets up the package and starts the game and the local server.

This repository holds the setup and play scripts (`tools/`), the local server (`server/`) and the runtime patch manifests (`anykyty/`). The release ZIP contains the built runtime and its complete corresponding source.

## What you need

- A Windows 11 x64 PC. Windows 10 compatibility is unverified.
- A graphics card with a Vulkan 1.3 driver. A minimum graphics card and CPU have yet to be established.
- **Tested on our own PCs:** NVIDIA GeForce RTX 5070 (12 GB) with an AMD Ryzen 7 5700X, and RTX 5060 Ti (8 GB) with an Intel Core i7-14700F, both on Windows 11. We haven't tested AMD or Intel graphics cards ourselves. Please report how yours does.
- Players have also run it on NVIDIA cards from the GTX 1660 Ti to the RTX 5090 Laptop, and on an AMD Radeon RX 7900 XTX. On cards with 6 GB it is clearly slower: about 21 to 25 FPS while pitching on an RTX 2060 at 1080p.
- Python, local certificate setup and optional picture support come in the package.
- Your own decrypted, extracted PS5 copy of MLB The Show 26, title **PPSA30630**, update **01.018.000**. The extracted folder must contain `eboot.bin`, `sce_sys` and the other game folders.
- An NTFS drive with at least 4 GiB free for the ZIP, setup and generated files, in addition to your dump. Saves, caches and optional card art take extra space.

## Set up

1. Extract the entire ZIP into a new folder on your PC. Keep the extracted game dump in a separate folder. Leave it there while you play.
2. Open PowerShell in the folder where you extracted the ZIP. Replace the example path below with the path to your own dump.

   ```powershell
   .\python\python.exe -B tools\prepare26.py "D:\My Dumps\Show 26\app0"
   ```

   Setup checks your dump, builds the Windows game executable from your own files, and makes a local certificate for the local service. It writes its output to the `game` folder in the package folder.

3. Check the setup and start the game.

   ```powershell
   .\python\python.exe -B tools\play26.py --dry-run online
   .\python\python.exe -B tools\play26.py online
   ```

   `online` starts the local service for modes such as Diamond Dynasty. It runs on your PC. Choose `offline` in the command for offline play. This release has no multiplayer over the internet. Saves and caches stay in `game`. The two-copy head-to-head test on a single PC requires adding `--h2h` on initial setup.

## Korean translation (experimental)

If you already have the Korean PS5 community translation (통합 한글패치 066, `MLB26_KR_066_FINAL.zip`), this package can turn it into a mod on your PC. Your game folder isn't changed and the scripts in the ZIP aren't run. You need an original, unpatched game folder and about 3 GB of free space. Nothing from the translation is included here.

Open PowerShell in the folder where you extracted this package. With the launcher, that is `packages\show26-sets\<version>` in its data folder. Replace the example paths with your own.

```powershell
.\python\python.exe -B tools\korean26.py "C:\Downloads\MLB26_KR_066_FINAL.zip" "D:\My Dumps\Show 26\app0" "D:\Show 26 mods\korean-066"
```

Move the finished `korean-066` folder into `data\games\show26\data\mods` in the launcher's data folder, then open the **Mods** page of the Show 26 tile and check that it is on. It is switched on when it appears. With launcher 1.9.16-beta.5 or newer you don't need these steps: open **MLB The Show 26 > Mods**, choose **Add mod (.zip)** and pick the ZIP. Commentary captions aren't included. If you made the pack with 0.1.18-beta.4 or older, make it once more, because many short names were blank with it: delete the old pack first, then add it again. The pack contains parts of the game, so please don't share it.

Translation by a Korean PS5 community. Korean font: Galmuri by Lee Minseo, SIL Open Font License 1.1. The importer copies the font's licence into the pack.

## Road to the Show careers from the Switch version (experimental)

If you have a save folder from the Switch version of MLB The Show 26 on your PC, this package can add its Road to the Show careers to your saves. It only adds careers. It never changes or replaces one you already have, and careers that are already there are skipped. Franchise and other modes aren't included. If a save doesn't have exactly the expected format, for example after a game update, nothing is added and you get a message.

1. Start the game once, then close the game and the launcher.
2. Make a copy of the folder `data\games\show26\run\_sd` in the launcher's data folder. That is your backup.
3. Open PowerShell in the folder where you extracted this package. With the launcher, that is `packages\show26-sets\<version>` in its data folder. Replace the example paths with your own. The first line only checks the careers and lists them; the second one adds them:

```powershell
.\python\python.exe -B tools\switch_save26.py check "D:\My Switch save"
.\python\python.exe -B tools\switch_save26.py convert "D:\My Switch save" "D:\The Show PC\show-pc\data\games\show26\run\_sd\savedata"
```

The folder you give must hold the career folders, named `CARR` followed by 16 characters. When it says "Done", start the game and open Road to the Show. If a career doesn't load, close the game and delete only the new `CARR` folder.

## Optional Diamond Dynasty cards

The base local roster works offline. To get the public card list, run the same setup command again with `--fetch-cards`. For the list and pictures, use `--fetch-card-art`. Use the same setup options as on the first run, including `--h2h` if you chose it. These options contact the publisher's public sites from your PC and save the results into your installation. Allow extra time and disk space for the pictures. The setup checks its art cache on a repeat run.

## Known limitations

- **Diamond Quest** is new and not fully tested. Starting a quest, the board, rolling and moving, and opponent challenges work. Finishing a stadium game and leaving with the treasure (Leave Safely) have not yet been tested in the game.
- There is no head-to-head play yet, and no Marketplace.
- The native box score can show the wrong club names. Scores and rewards are correct.
- A few cards still use a silhouette instead of a player picture.

## Files and licences

`SHA256SUMS.txt` lists the hashes of the files in this package. The game files, publisher card list and pictures come from your own setup.

The [root MIT licence](LICENSE) covers our tools and local server. The runtime and the patches under `anykyty/` use [GNU GPL version 2](anykyty/LICENSE). The exception in that directory is [launch.py](anykyty/scripts/launch.py), our independently written MIT process launcher. The packaged runtime helpers `pad_input.py` and `unwrap_self.py` come from AnyKyty and use GPLv2. Third-party components retain their own terms.

For the matching release, download `show26-source-<version>.zip` beside `set.json`, using the version of the set. The full ZIP contains the same source. See [rebuild26.py](tools/rebuild26.py) for the compiler versions, certificate utilities and packaging inputs. Run `python tools/parts26.py check <release-directory>` to check the finished ZIPs against the [notice manifest](tools/notices26.json).

The runtime comes from the Show 26 branch. Its pinned source and submodule revisions are recorded in `source/build-info.json`. The package includes the local Git source archive in `source/AnyKyty-26.tar.gz`. It leaves out one QuickJS submodule, `test262`, which holds the JavaScript conformance tests. Nothing in the build uses it, so the runtime builds without it. The runtime statically links FFmpeg 7.1.1 under LGPL-2.1-or-later. The remaining notices are in `licenses`, `python/LICENSE.txt` and the picture library's licence under `python-packages`.

## Credits

This project is built on other people's work:

- **AnyKyty** by simnJS (GPL-2.0), built on **AnyPS5** by boykopovar and the **Kyty** graphics core by InoriRus (MIT). Their notices are in `licenses/runtime` and the source archive.
- **FFmpeg 7.1.1** by the FFmpeg developers (LGPL-2.1-or-later), with the MinGW build recipe from KytyPS5.
- **GCC runtime libraries** (`libgcc_s_seh-1.dll`, `libstdc++-6.dll`) by the Free Software Foundation, under GPL-3.0 with the GCC Runtime Library Exception 3.1. The texts are in `licenses/toolchain/gcc` (`COPYING3`, `COPYING.RUNTIME`, `COPYING.LIB`).
- **MinGW-w64 winpthreads** (`libwinpthread-1.dll`) by the MinGW-w64 project. The terms are in `licenses/toolchain/winpthreads/COPYING`.
- These three DLLs come from the **WinLibs** GCC 15.2.0 / MinGW-w64 14.0.0 UCRT r7 build by Brecht Sanders (`licenses/toolchain/version_info.txt`).
- **Python 3.14** by the Python Software Foundation (PSF licence, `python/LICENSE.txt`) and **Pillow** by Jeffrey A. Clark and contributors (MIT-CMU).
- **Mbed TLS** by the Mbed TLS contributors (Apache-2.0 or GPL-2.0-or-later), for the certificate tools.
- [Fastball](https://github.com/sam110411/fastball) by samuel (sam110411), a separate project for the Switch version: its research helped with the team and Road to the Show equipment. No code or data from it is included.

MLB The Show 26 belongs to its publishers. This package contains none of the game's files: you supply your own copy.

Extract `source/AnyKyty-26.tar.gz` to find `AnyKyty-26/third-party-sources/ffmpeg-source-mingw-x64.tar.gz`. That tarball contains the exact patched FFmpeg source, LGPL text, build recipe and generated configuration. The upstream reference is in `licenses/ffmpeg/SOURCE.txt`. To relink the runtime with a modified FFmpeg, rebuild the static MinGW x64 libraries using the recipe and configuration in that tarball. Follow `docs/dev/BUILD.md` in the runtime source archive and set `FFMPEG_PREBUILT_DIR` to the directory containing the rebuilt FFmpeg `include/` and `lib/` directories.
