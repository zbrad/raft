# RAFT 26.12.00 — GB10 / DGX Spark (CUDA 13.3) — v26.12.0-20261215.0-gb10-cu133

**Package**: `raft-26.12.0-20261215.0-gb10-cu133.tar.bz2` · aarch64 · SM_121a · built and tested at `22884fce`

## Install

```
CUDA_TAG=cu133
TAG=v26.12.0-20261215.0-gb10-${CUDA_TAG}
mkdir -p ~/opt && cd ~/opt
gh release download "${TAG}" -R zbrad/raft -p "raft-*-gb10-${CUDA_TAG}.tar.bz2*"
sha256sum -c raft-*-gb10-${CUDA_TAG}.tar.bz2.sha256
tar xjf raft-*-gb10-${CUDA_TAG}.tar.bz2                  # extracts into raft-26.12.0-20261215.0-gb10-${CUDA_TAG}/
```

- **Build against it:** `cmake -Draft_DIR=~/opt/raft-26.12.0-20261215.0-gb10-${CUDA_TAG}/lib/cmake/raft ...`. The installed CMake config files need **CMake 4.0 or newer**.
- **Run:** put the package `lib/` first on `LD_LIBRARY_PATH` and point it at the matching toolkit (`/usr/local/cuda-13.3/lib64`); the libraries use `RUNPATH $ORIGIN`.
- **Needs:** aarch64, GB10 (SM 12.1), driver R580 or newer.

## Components

| Component | Shipped file | Device code | Tests | Result |
|---|---|---|---|---|
| RAFT 26.12.00 | `libraft-gb10-cu133.so` | yes (sm_121a) | full suite, 16 gtest binaries | 16/16 passed; 7,655 tests passed |
| rmm | `librmm-cu133.so` | no | covered by the RAFT suite | passed |
| rapids_logger | `librapids_logger-cu133.so` | no | covered by the RAFT suite | passed |
| nvtx3 | headers + CMake config | no | consumer configure against the package alone | passed |
| Package as extracted | `raft-26.12.0-20261215.0-gb10-cu133.tar.bz2` | | smoke: 3 binaries (`CORE_TEST_NOCUDA` 23, `MATRIX_SELECT_TEST` 602 / 81 skipped, `UTILS_TEST` 237) | passed |

## This release

- **Upstream RAFT 26.12.00**, the release tag. The previous cu133 release, `v0.20261015.0-gb10-cu133`, was built from a 26.12
  pre-release snapshot (2026-10-08).
- **Per-toolkit library names.** The rapids chain ships as `librmm-cu133.so` and `librapids_logger-cu133.so` (the previous cu133
  release shipped `librmm-tuned.so` and `librapids_logger-tuned.so`), so packages built for different toolkits cannot load each other's copies. Consumers built
  against `v0.20261015.0-gb10-cu133` must be rebuilt against this release.
- **Tag format**: `v<upstream>-<YYYYMMDD>.<seq>-<variant>-<cuda>`, naming the upstream release; earlier tags were `v0.<YYYYMMDD>.<seq>-...`.
- Built with the toolkit's build venv (Python 3.14, CMake 4.4.4, Ninja); the host's CMake is 3.30.

**Supersedes** `v0.20261015.0-gb10-cu133`, which stays published for consumers that pin its URL.

## Tested

- Full suite (`tuned/full_test.sh`, 2026-12-15, 02:10Z–02:27Z): **16/16 gtest binaries passed**, 7,655 tests passed (log attached).
- Smoke-tested as packaged: the tarball was extracted and checked on its own; `librmm-cu133.so`, `librapids_logger-cu133.so` and
  `libraft-gb10-cu133.so` resolve to files inside the package, and a consumer configures against the package alone (log attached).
  Three binaries, not the suite.

**Not in this release:** the Python wheels (cu134 only).
