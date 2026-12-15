# RAFT 26.12.00 — GB10 / DGX Spark (CUDA 13.3) — v26.12.0-20261215.1-gb10-cu133

**Package**: `raft-26.12.0-20261215.1-gb10-cu133.tar.bz2` · aarch64 · SM_121a · built and tested at `04e0db1e`

## Install

```
CUDA_TAG=cu133
TAG=v26.12.0-20261215.1-gb10-${CUDA_TAG}
mkdir -p ~/opt && cd ~/opt
gh release download "${TAG}" -R zbrad/raft -p "raft-*-gb10-${CUDA_TAG}.tar.bz2*"
sha256sum -c raft-*-gb10-${CUDA_TAG}.tar.bz2.sha256
tar xjf raft-*-gb10-${CUDA_TAG}.tar.bz2                  # extracts into raft-26.12.0-20261215.1-gb10-${CUDA_TAG}/
```

- **Build against it:** `cmake -Draft_DIR=~/opt/raft-26.12.0-20261215.1-gb10-${CUDA_TAG}/lib/cmake/raft ...`. The installed CMake config files need **CMake 4.0 or newer**.
- **Run:** put the package `lib/` first on `LD_LIBRARY_PATH` and point it at the matching toolkit (`/usr/local/cuda-13.3/lib64`); the libraries use `RUNPATH $ORIGIN`.
- **Needs:** aarch64, GB10 (SM 12.1), driver R580 or newer.

## Components

| Component | Shipped file | Device code | Tests | Result |
|---|---|---|---|---|
| RAFT 26.12.00 | `libraft-gb10-cu133.so` | yes (sm_121a) | full suite, 16 gtest binaries | 16/16 passed; 7,655 tests passed |
| rmm | `librmm-cu133.so` | no | covered by the RAFT suite | passed |
| rapids_logger | `librapids_logger-cu133.so` | no | covered by the RAFT suite | passed |
| CCCL 3.6.0 | headers + CMake config | | covered by the RAFT suite | passed |
| nvtx3 | headers + CMake config | no | consumer configure against the package alone | passed |
| Package as extracted | `raft-26.12.0-20261215.1-gb10-cu133.tar.bz2` | | smoke: 3 binaries (`CORE_TEST_NOCUDA` 23, `MATRIX_SELECT_TEST` 602 / 81 skipped, `UTILS_TEST` 237) | passed |

## This release

- **CCCL 3.6.0**, from rapids-cmake's `v26.12.00` release tag (`9c21ab54`). The previous cu133 release,
  `v26.12.0-20261215.0-gb10-cu133`, shipped CCCL 3.5.0 from an earlier rapids-cmake pin (`61a96c8f`). cuVS 26.12.00 needs
  CCCL 3.6: its sparse distance uses `cuda::hash`, which 3.5.0 lacks. CCCL is the only package that differs between the two pins.
- Same RAFT source (upstream 26.12.00), library names and tag format as `v26.12.0-20261215.0-gb10-cu133`.
- Built with the toolkit's build venv (Python 3.14, CMake 4.4.4, Ninja); the host's CMake is 3.30.

**Supersedes** `v26.12.0-20261215.0-gb10-cu133`, which stays published for consumers that pin its URL; the cuVS release
`v26.10.0-20261215.0-gb10-cu133` was built against it.

## Tested

- Full suite (`tuned/full_test.sh`, 2026-12-15, 05:29Z–05:46Z): **16/16 gtest binaries passed**, 7,655 tests passed (log attached).
- Smoke-tested as packaged: the tarball was extracted and checked on its own; `librmm-cu133.so`, `librapids_logger-cu133.so` and
  `libraft-gb10-cu133.so` resolve to files inside the package, and a consumer configures against the package alone (log attached).
  Three binaries, not the suite.

**Not in this release:** the Python wheels (cu134 only).
