# Reuse relative VGPR values at control-flow joins

[Source patch](relative-vgpr.patch) for the AnyKyty runtime in
[Show 26 PC v0.1.18](https://github.com/ChronoRixun/show26-pc/releases/tag/v0.1.18).
Rebuild the graphics module to use this change.

LowerRelativeVgprs skips a store when every predecessor records the same
value for the slot. An unknown predecessor or a conflicting value prevents
reuse. Phi loads retain priority. Vulkan optimization flags stay unchanged.

## Apply and verify

Use `source/AnyKyty-26.tar.gz` from `show26-pc-0.1.18.zip`
(SHA-256 `f923b268423a3b6935c2a028819ef482ef2b49e074929fe51572a8fde05cb1f8`).
The runtime revision is `909db9eca716c150c5ae92bb13ef85fe31f0d2c2`
as recorded in the stable package’s `source/build-info.json`.

From a fresh extracted `AnyKyty-26` tree, follow the Windows prerequisites in
`docs/dev/BUILD.md`. Set `$patch` to the absolute patch path and `$ffmpeg` to
the unpacked MinGW x64 FFmpeg directory with `include` and `lib`.

```powershell
git init
git config core.autocrlf false
git apply --check $patch
git apply $patch
cmake -S . -B ../build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ "-DFFMPEG_PREBUILT_DIR=$ffmpeg"
cmake --build ../build --target core/libs/libs/libSceAgcDriver.prx --parallel 6
```

## Regression tests

In the configured build tree, enable tests and run the native checks.

~~~powershell
cmake -S . -B ../build -DBUILD_TESTING=ON
cmake --build ../build --target kyty_shim_relative_vgpr_stages_tests kyty_shim_recompiler_robustness_tests --parallel 3
ctest --test-dir ../build -R '^kyty_shim_(relative_vgpr_stages|recompiler_.*)$' --output-on-failure
~~~

The new join cases expect zero stores for two matching slots, one store
when one slot differs and two stores for an unresolved loop back edge.
