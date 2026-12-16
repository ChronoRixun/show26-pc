"""Rebuild the Show 26 Windows x64 release binaries, optionally package from Git.

Use Python 3.14 x64 and Git for Windows. Extract AnyKyty-26.tar.gz in a
short directory outside any Git checkout (preserve symlinks), then run

  python source/rebuild/tools/rebuild26.py --source AnyKyty-26 --work build26 --winlibs C:/gcc/mingw64 --llvm C:/llvm --ffmpeg C:/ffmpeg

Use WinLibs GCC 15.2.0 POSIX SEH UCRT MinGW-w64 14.0.0 r7 (includes CMake
4.3.1 and Ninja 1.13.2) and LLVM 21.1.8 with clang, clang++ and llvm-profdata.
Unpack ffmpeg-mingw-x64.zip from
https://github.com/KytyPS5/ext-ffmpeg-core/releases/tag/9ac4cfd195f1
(SHA256 e4be9938b321da5f53e248d8ae947c984390e09d0f59fb6855644a972126e26b)
into --ffmpeg or rebuild it from the archive under third-party-sources.
The directory contains include, lib and share/ffmpeg. Use fresh build dirs.
The source snapshot builds without private Git history. Revision strings
can be unknown in snapshot builds. See docs/dev/BUILD.md for prerequisites.

For a stamped release run this script from the project Git checkout and
point --source at a clean show26 checkout with pinned submodules. Add
--version VERSION --channel beta --inputs INPUTS --output NEW_DIRECTORY.
Use stable for stable releases. INPUTS contains the following files
(the hashes are checked by package26.py).
  ffmpeg-source-mingw-x64.tar.gz  from third-party-sources
  python-3.14.7-embed-amd64.zip   from source/dependencies or python.org
  pillow-13.0.0-cp314-cp314-win_amd64.whl  from PyPI
Git for Windows supplies mingw64/share/licenses/{gcc-libs,libwinpthread}.
Use --toolchain-notices to override its location. The packager reads
tools, patches, launcher, README and server from project HEAD by default.
It verifies the relinker and two PRX stamps before archiving. Rerun the
gate with python tools/parts26.py check NEW_DIRECTORY. No upload is made.
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from package26 import FFMPEG_SOURCE, PILLOW_WHEEL, PYTHON_ZIP

OPTIONS = """
BUILD_SHARED_LIBS=OFF BUILD_TESTING=ON
APS5_AGC_CREATE_LOG=ON APS5_ENABLE_TIMING_LOG=OFF APS5_ENABLE_TRACY=OFF
ANYPS5_BUILD_FUZZERS=OFF ANYPS5_BUILD_WASM=OFF ANYPS5_ENABLE_ASAN=OFF
ANYPS5_ENABLE_SPIRV_TOOLS=OFF ANYPS5_ENABLE_TSAN=OFF ANYPS5_KYTY_DLL=OFF
ANYPS5_KYTY_FUZZERS=OFF ANYPS5_KYTY_JOBS=4 ANYPS5_KYTY_PGO_GENERATE=OFF
ANYPS5_KYTY_PGO=core/kyty/pgo/kyty_gpu.proftext ANYPS5_KYTY_THIN_LTO=OFF
ANYPS5_LIBRESSL_ORACLE=OFF ANYPS5_LTO=OFF ANYPS5_MARCH= ANYPS5_PGO=
ANYPS5_RELINKER_CLI=ON ANYPS5_RELINKER_ONLY=OFF ANYPS5_USE_SYSTEM_DEPS=OFF
ANYPS5_VIDEO_OUT_TEST_DRIVER=windows
""".split()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for option in ('source', 'work', 'winlibs', 'llvm', 'ffmpeg'):
        parser.add_argument('--' + option, required=True, type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--version')
    parser.add_argument('--channel', choices=['beta', 'stable'])
    parser.add_argument('--output', type=Path)
    parser.add_argument('--inputs', type=Path)
    parser.add_argument('--toolchain-notices', type=Path)
    args = parser.parse_args()
    packaging = (args.version, args.channel, args.output, args.inputs)
    if any(packaging) and not all(packaging):
        parser.error('supply --version, --channel, --output and --inputs together')
    gcc = args.winlibs.resolve() / 'bin'
    clang = args.llvm.resolve() / 'bin'
    os.environ['PATH'] = os.pathsep.join((str(gcc), str(clang), os.environ['PATH']))
    cmake = gcc / 'cmake.exe'
    build = args.work.resolve() / 'runtime'
    cert = args.work.resolve() / 'mbedtls'
    common = [cmake, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release',
              f'-DCMAKE_MAKE_PROGRAM={gcc}/ninja.exe', f'-DCMAKE_C_COMPILER={gcc}/gcc.exe']

    def run(*command):
        print(subprocess.list2cmdline(command), flush=True)
        if not args.dry_run:
            subprocess.run(command, check=True)

    if not args.dry_run:
        if 'gcc-15.2.0-mingw-w64ucrt-14.0.0-r7' not in (gcc.parent / 'version_info.txt').read_text():
            parser.error('expected WinLibs GCC 15.2.0 UCRT r7')
        for exe, version in ((clang / 'clang++.exe', '21.1.8'), (gcc / 'g++.exe', '15.2.0'),
                             (cmake, '4.3.1'), (gcc / 'ninja.exe', '1.13.2')):
            if version not in subprocess.check_output([exe, '--version'], text=True).splitlines()[0]:
                parser.error(f'expected {exe.name} {version}')
    run(*common, '-S', args.source, '-B', build, f'-DCMAKE_CXX_COMPILER={gcc}/g++.exe',
        f'-DPython3_EXECUTABLE={sys.executable}', f'-DFFMPEG_PREBUILT_DIR={args.ffmpeg.resolve()}',
        f'-DANYPS5_KYTY_SYSROOT={gcc.parent}', f'-DANYPS5_KYTY_C_COMPILER={clang}/clang.exe',
        f'-DANYPS5_KYTY_CXX_COMPILER={clang}/clang++.exe', *('-D' + opt for opt in OPTIONS))
    run(cmake, '--build', build)
    run(*common, '-S', args.source / '3rdparty/mbedtls', '-B', cert,
        '-DENABLE_PROGRAMS=ON', '-DENABLE_TESTING=OFF', '-DMBEDTLS_FATAL_WARNINGS=OFF',
        '-DUSE_STATIC_MBEDTLS_LIBRARY=ON', '-DUSE_SHARED_MBEDTLS_LIBRARY=OFF',
        '-DCMAKE_C_FLAGS=-ffunction-sections -fdata-sections',
        '-DCMAKE_EXE_LINKER_FLAGS=-static -Wl,--gc-sections,--no-insert-timestamp')
    run(cmake, '--build', cert, '--target', 'gen_key', 'cert_write')
    if args.version:
        run(sys.executable, Path(__file__).with_name('package26.py'),
            '--source', args.source, '--build', build, '--runtime-bin', gcc, '--cert-build', cert,
            '--version', args.version, '--channel', args.channel, '--output', args.output,
            '--ffmpeg-source', args.inputs / FFMPEG_SOURCE, '--python-zip', args.inputs / PYTHON_ZIP,
            '--pillow-wheel', args.inputs / PILLOW_WHEEL,
            *(['--toolchain-notices', args.toolchain_notices] if args.toolchain_notices else []))


if __name__ == '__main__':
    main()
