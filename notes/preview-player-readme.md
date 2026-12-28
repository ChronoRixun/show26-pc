# MLB The Show 26 for Windows

**Community:** join [The Show PC Community on Discord](https://discord.gg/uJ729Q9TYJ) for help and news.

## What you need

- A Windows 11 x64 PC. Windows 10 compatibility is unverified.
- A graphics card with a Vulkan 1.3 driver.
- **Minimum / tested hardware** — Start with 8 GB of VRAM and 16 GB of system RAM as a provisional minimum. Tested on an RTX 5070 (12 GB, driver 621.40), Ryzen 7 5700X and 32 GB RAM on Windows 11. The test game peaked at 5.18 GiB of game VRAM and 10.83 GiB of game RAM working set at default settings. A minimum GPU and CPU model are still unverified. Other graphics cards, including AMD and Intel, are untested. Please report how yours does.
- **6 GB graphics cards** — If play on the field is much slower than the menus, the game is probably running out of graphics memory (Task Manager shows Dedicated GPU memory near full and Shared GPU memory climbing). Set up again with a render cap and pass the same option to Play: `--render-1080p` first, or the experimental `--render-height 900` or `--render-height 720` for a smaller cap. In testing, 720p lowered peak graphics memory from about 5.3 to 4.7 GiB and made field play faster. Judge it on a second game, after the first game has built the shader cache. On a GTX 1660 Ti (6 GB), the 1080p cap reduced the spill (shared GPU memory 1.2 GB instead of 2.1 GB and climbing), but play on the field still slowed down over time. Start with 1080p on cards with 8 GB or less and try 720p on 6 GB cards. Both lower caps are still experimental; please report your results, including Dedicated and Shared GPU memory on the field. With a 720p, 900p or 1080p cap, the game now sharpens the enlarged picture with FSR 1 when the window is bigger than the render size. To turn the sharpening off, set the user environment variable `ANYPS5_UPSCALE=none`; to change its strength, set `ANYPS5_FSR_SHARPNESS` (0.0 = strongest, default 0.5). To set a user environment variable in any Windows language: press Win+R, run `rundll32 sysdm.cpl,EditEnvironmentVariables`, click New under the user variables, enter the name and value, click OK twice, then restart the launcher. Delete the variable in the same window to go back to the default.
- **Graphics memory** — The game now tries to keep frequently used buffers in graphics memory and can move them back there after a temporary spill into system RAM. On cards with a device-local budget of 6.5 GiB or less, the default upload buffer is still 64 MiB, saving 448 MiB of staging memory. On graphics cards with 8 GB or less, shadows are drawn at half size (slightly softer) to save graphics memory and shorten a pause after each pitch; set `KYTY_SHADOW_SCALE=0` to turn that off, or `2` to turn it on for larger cards. When at least 8 GiB of graphics memory is available to the game after a reserve for Windows, which usually means a card with 12 GB or more, it keeps textures in memory longer, which removes the second of the two short pauses after each pitch; set `KYTY_VRAM_REUSE_HEADROOM=0` to turn that off.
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

## Mods

Use a launcher with the **Show 26 Mods** page. Follow the launcher's [pack.json guide](https://github.com/ChronoRixun/show-pc-launcher/blob/main/docs/mods.md#mod-pack-layout) for `files` and `redirects`, and include `"game": "show26"`. Use paths relative to app0, including the `PS5/` prefix where present, such as `PS5/UI/FRONTEND/FRONTEND.LANG_EN`. Textures must use the game's PS5 format (`TX12PS5`). No texture writer is included.

Roster packs target six tables under `FRONTEND/STATS/`. Default uses `PLAYERS.BIN`, `ROSTERS.BIN` and `STATS.BIN`. Live uses `PLAYERS_LIVE.BIN`, `ROSTERS_LIVE.BIN` and `STATS_LIVE.BIN`. Diamond Dynasty keeps the original tables. Share only files you authored or redirects to the player's own copy.

### Korean translation (experimental)

If you already have the Korean PS5 community translation (통합 한글패치 066, `MLB26_KR_066_FINAL.zip`), this package can turn it into a mod on your PC. Your game folder isn't changed and the scripts in the ZIP aren't run. You need an original, unpatched game folder and about 3 GB of free space. Nothing from the translation is included here.

Open PowerShell in the folder where you extracted this package. With the launcher, that is `packages\show26-sets\<version>` in its data folder. Replace the example paths with your own.

```powershell
.\python\python.exe -B tools\korean26.py "C:\Downloads\MLB26_KR_066_FINAL.zip" "D:\My Dumps\Show 26\app0" "D:\Show 26 mods\korean-066"
```

Move the finished `korean-066` folder into `data\games\show26\data\mods` in the launcher's data folder, then open the **Mods** page of the Show 26 tile and check that it is on. It is switched on when it appears. With launcher 1.9.16-beta.5 or newer you don't need these steps: open **MLB The Show 26 > Mods**, choose **Add mod (.zip)** and pick the ZIP. Commentary captions aren't included. If you made the pack with 0.1.18-beta.4 or older, make it once more, because many short names were blank with it: delete the old pack first, then add it again. The pack contains parts of the game, so please don't share it.

Translation by a Korean PS5 community. Korean font: Galmuri by Lee Minseo, SIL Open Font License 1.1. The importer copies the font's licence into the pack.

### Road to the Show careers from the Switch version (experimental)

If you have a save folder from the Switch version of MLB The Show 26 on your PC, this package can add its Road to the Show careers to your saves. It only adds careers. It never changes or replaces one you already have, and careers that are already there are skipped. Franchise and other modes aren't included. If a save doesn't have exactly the expected format, for example after a game update, nothing is added and you get a message.

1. Start the game once, then close the game and the launcher.
2. Make a copy of the folder `data\games\show26\run\_sd` in the launcher's data folder. That is your backup.
3. Open PowerShell in the folder where you extracted this package. With the launcher, that is `packages\show26-sets\<version>` in its data folder. Replace the example paths with your own. The first line only checks the careers and lists them; the second one adds them:

```powershell
.\python\python.exe -B tools\switch_save26.py check "D:\My Switch save"
.\python\python.exe -B tools\switch_save26.py convert "D:\My Switch save" "D:\The Show PC\show-pc\data\games\show26\run\_sd\savedata"
```

The folder you give must hold the career folders, named `CARR` followed by 16 characters. When it says "Done", start the game and open Road to the Show. If a career doesn't load, close the game and delete only the new `CARR` folder.

## Controls

Xbox controllers, DualShock 4 and DualSense work over USB or Bluetooth. The game shows PlayStation button prompts. A keyboard also works: Enter or Space = Cross, Esc = Options, WASD = left stick, arrow keys = d-pad.

F11 switches between fullscreen and a window, F2 switches to borderless, and the window title shows the FPS.

To change buttons, create a text file named `anyps5-input.ini` in the folder that holds the game's `app.exe` (the `game` folder for a manual install, or `data\games\show26\run` for a launcher install). Put one change per line:

```
# swap the bottom and right face buttons
SDLButton:a = Circle
SDLButton:b = Cross
```

On the left, use the controller button by its Xbox position: `a`, `b`, `x`, `y`, `leftshoulder`, `rightshoulder`, `leftstick`, `rightstick`, `back`, `start`, `dpup`, `dpdown`, `dpleft` or `dpright`. On the right, put the PlayStation button it should press: `Cross`, `Circle`, `Triangle`, `Square`, `L1`, `R1`, `L2`, `R2`, `L3`, `R3`, `Options`, `Up`, `Down`, `Left`, `Right`, or `NONE` to turn it off. Keyboard keys can be rebound the same way, for example `Square = F`. Press F1 in the game to reload the file. The triggers can't be swapped this way. The game's own controller settings work as well.

## Automatic shader preparation

On the first start with the optional pipeline manifest, the runtime prepares shaders automatically from your own game files. The manifest is for PPSA30630 version 01.018.000. It holds shader fingerprints and pipeline settings only, no game code or assets. Coverage was tested on the 720p Exhibition route. Other stadiums, lighting and modes can still compile new shaders.

Play skips the guarded offline warm-up when this manifest is staged. For packages without it, add `--prewarm` before `offline` or `online` in your Play command to warm an empty cache before the normal title menu opens. Keep your usual `--run`, `--import-cache` and render options. Play runs an isolated offline Exhibition using your prepared installation, with progress in the terminal. Allow several minutes and at least 16 GiB of free RAM. The warm-up saves its cache locally after it reaches the field and spends two minutes there. Stadiums, lighting and modes outside that session can still compile new shaders. On a brand-new save the warm-up can stop at the first-boot setup screens; play past them once, then use `--prewarm`.

## Optional Diamond Dynasty cards

The base local roster works offline. To get the public card list, run the same setup command again with `--fetch-cards`. For the list and pictures, use `--fetch-card-art`. Use the same setup options as on the first run, including `--h2h` if you chose it. These options contact the publisher's public sites from your PC and save the results into your installation. Allow extra time and disk space for the pictures. The setup checks its art cache on a repeat run.

### Check and update cards

Use the same app0 and run folders as setup. Keep `--import-cache` if you used it. Choose one flag per run.

- `--verify-cards` checks your saved list, mapped pictures and game textures offline. It shows the list date and names up to 200 missing or damaged pictures. Press Ctrl+C to cancel.
- `--check-new-cards` contacts the public site to compare the card count and series. It can miss rating changes and swaps that leave the count unchanged.

Neither check changes your files. The last line gives the result in JSON. Exit code 0 means all clear, 3 means files need attention or an update is available, and 1 means the check failed or was canceled.

To update or resume a download, run `--fetch-card-art` again. It refreshes the full list, reuses valid pictures and prepares any textures that need updating.

When you choose **Set up a newer version**, your card list and cached pictures carry over even if you are offline.

## Known limitations

- **The game closes right after Play?** The game now retries startup with fewer optional graphics features if device creation fails. If it still closes, update your graphics driver. On an RTX 5060 Ti, NVIDIA driver 610.88 failed to start 0.1.10, while 621.47 worked.

- **Diamond Quest** is new and not fully tested. Starting a quest, the board, rolling and moving, and opponent challenges work. Finishing a stadium game and leaving with the treasure (Leave Safely) have not yet been tested in the game.
- There is no head-to-head play yet, and no Marketplace.
- New setups use matchup names in Diamond Dynasty box scores and line scores. Managed updates keep your saved choice. Add `--box-score-names` or `--no-box-score-names` in Prepare to change that choice on a managed install, or before `online` in Play to change it for one session.
- A few cards still use a silhouette instead of a player picture.
- Custom uniforms are now fixed. A uniform that rendered as a smear in an earlier version is rebuilt on the next launch, and the old copy is kept next to it as `.blank-bak`. To turn the fix off, set `BB_SHOW_UNIFORM_READBACK=0` before starting the game.

## Files and licences

`SHA256SUMS.txt` lists the hashes of the files in this package. The game files, publisher card list and pictures come from your own setup.

The local service and the setup and play scripts use the MIT licence. The runtime from the Show 26 branch uses GPL-2.0. Its pinned source and submodule revisions are recorded in `source/build-info.json`, beside `source/AnyKyty-26.tar.gz`. These files are in the legacy full ZIP and in the matching `show26-source-<version>.zip` release asset for multipart installs. The archive leaves out one QuickJS submodule, `test262`, which holds the JavaScript conformance tests. Nothing in the build uses it, so the runtime builds without it. The runtime statically links FFmpeg 7.1.1 under LGPL-2.1-or-later. The remaining notices are in `licenses`, `python/LICENSE.txt` and the picture library's licence under `python-packages`.

## Credits

This project is built on other people's work:

- **AnyKyty** by simnJS (GPL-2.0), built on **AnyPS5** by boykopovar and the **Kyty** graphics core by InoriRus (MIT). Their notices are in `licenses/runtime` and the source archive.
- **FFmpeg 7.1.1** by the FFmpeg developers (LGPL-2.1-or-later), with the MinGW build recipe from KytyPS5.
- **GCC runtime libraries** (`libgcc_s_seh-1.dll`, `libstdc++-6.dll`) by the Free Software Foundation, under GPL-3.0 with the GCC Runtime Library Exception 3.1. The texts are in `licenses/toolchain/gcc` (`COPYING3`, `COPYING.RUNTIME`, `COPYING.LIB`).
- **MinGW-w64 winpthreads** (`libwinpthread-1.dll`) by the MinGW-w64 project. The terms are in `licenses/toolchain/winpthreads/COPYING`.
- These three DLLs come from the **WinLibs** GCC 15.2.0 / MinGW-w64 14.0.0 UCRT r7 build by Brecht Sanders (`licenses/toolchain/version_info.txt`).
- **Python 3.14** by the Python Software Foundation (PSF licence, `python/LICENSE.txt`) and **Pillow** by Jeffrey A. Clark and contributors (MIT-CMU).
- **Fastball**: the team and Road to the Show equipment here was worked out with the help of the research in [Fastball](https://github.com/sam110411/fastball) by samuel (sam110411), MIT, a separate project for the Switch version. No code or data from it is included.
- **Mbed TLS** by the Mbed TLS contributors (Apache-2.0 or GPL-2.0-or-later), for the certificate tools.

MLB The Show 26 belongs to its publishers. This package contains none of the game's files: you supply your own copy.

Extract `source/AnyKyty-26.tar.gz` to find `AnyKyty-26/third-party-sources/ffmpeg-source-mingw-x64.tar.gz`. That tarball contains the exact patched FFmpeg source, LGPL text, build recipe and generated configuration. The upstream reference is in `licenses/ffmpeg/SOURCE.txt`. To relink the runtime with a modified FFmpeg, rebuild the static MinGW x64 libraries using the recipe and configuration in that tarball. Follow `docs/dev/BUILD.md` in the runtime source archive and set `FFMPEG_PREBUILT_DIR` to the directory containing the rebuilt FFmpeg `include/` and `lib/` directories.
