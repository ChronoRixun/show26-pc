# Source map for 0.1.15-beta.8

The setup and play tools in this tree match the beta.8 release candidate. The runtime source is supplied separately under [its own licence](../LICENSE). The accompanying patch is source code for the runtime. It is not a game patch and does not belong in a player installation.

## Reproduce the runtime source change

1. Verify the [beta.7 source ZIP](https://github.com/ChronoRixun/show26-pc/releases/download/v0.1.15-beta.7/show26-source-0.1.15-beta.7.zip) against SHA-256 `0da394c74e48708309a9ef7c4829872259310837a24761f2ebb457e7bac279f8`. Extract its `source/AnyKyty-26.tar.gz` into a fresh directory outside any other Git checkout.
2. In the extracted `AnyKyty-26` directory, initialize an empty repository with `git init` and set `git config core.autocrlf false`. Run `git apply --check <path-to-patch>`, then `git apply <path-to-patch>`, using the absolute path to [0.1.15-beta.8.patch](0.1.15-beta.8.patch).
3. Check the resulting files against these SHA-256 values. The rest of the runtime tree, including submodule contents, is unchanged. Compare files and modes, since archive timestamps can differ.

| File | SHA-256 after applying the patch |
| --- | --- |
| `core/kyty/graphics/host_gpu/renderer/cache/textureCache.cpp` | `9c9d1511acd669647fd7ddd522d0c63596eee94f6e58cc3b6788b83685b355e2` |
| `core/libs/prx/libSceAgcDriver/KytyShim/tests/ImageWriteBackAlias.cpp` | `368796886fc9e9d06c10c04332a9cf23009342e3ebcdfa1365f81527ea367c02` |

The change makes GPU-written tiled storage images available when the game reads them. It includes a regression test for this readback. The candidate was checked on Windows with an RTX 5070 using default texture cleanup and delayed cleanup. Testing on a physical 24 GB card remains open.
