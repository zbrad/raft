#!/bin/bash
# tuned-common.sh — shared build-tooling functions for the GB10/RTX40/RTX50
# "tuned-builds" fleet (pytorch, llama.cpp, flash-attention, flashinfer,
# raft, cuvs, faiss, and downstream consumers like vllm/ComfyUI/open-webui).
#
# Source this file; it defines functions only (no exports) so it's safe to
# source before or after a repo's own tuned/env.sh sets its device-specific
# vars. The ONE intentional side effect is the loud-failure ERR trap
# installed at the bottom of this file (see "Loud failures" there; opt out
# with GPU_TUNED_NO_ERR_TRAP=1). Every function takes its inputs as explicit
# arguments -- none of them read a repo-specific global var name (that's
# the whole point: this file is meant to be byte-identical across every
# consumer, so it's fetched/vendored, not hand-copied-and-edited).
#
# Consuming repo's own tuned/env.sh is still where device-specific stuff
# lives: reading tuned/devices/<variant>.conf, exporting whatever
# arch/toolkit env vars that repo's build system actually expects
# (TORCH_CUDA_ARCH_LIST, FA2_TUNED_ARCH, FLASHINFER_CUDA_ARCH_LIST, ...),
# and any host-assertion call using the generic functions below.
#
# Repo: https://github.com/zbrad/tuned-common

# gpu_tuned_installed_cuda_toolkits — lists installed /usr/local/cuda-<ver>
# toolkit versions, sorted ascending. Generic replacement for each repo's
# own <prefix>_installed_cuda_toolkits() (pytorch_/flash_attn_/cuvs_/
# faiss_/llama_tuned_ — same body every time, only the name differed).
gpu_tuned_installed_cuda_toolkits() {
    local d
    for d in /usr/local/cuda-[0-9]*; do
        [ -d "$d" ] && basename "$d" | sed 's/^cuda-//'
    done | sort -V
}

# gpu_tuned_assert_platform <expected-uname-m> <variant-label> — fail
# loudly if this host's CPU architecture doesn't match, rather than
# letting a mismatched build silently produce a wrong-architecture
# artifact that only surfaces as a confusing failure several steps later.
# Python since 2026-12-12: tuned_common.shell_commands (assert-platform); the text above is its specification.
gpu_tuned_assert_platform() {
    _gpu_tuned_py assert-platform "${1:-}" "${2:-}"
}

# gpu_tuned_assert_host_os <expected-os> <variant-label> — the OS counterpart of
# gpu_tuned_assert_platform: fail loudly when the host OS is not the one the
# variant's device file declares in GPU_TUNED_HOST_OS. Without this the variant
# name is only a string, so `bash tuned/build.sh rtx50-win` would run happily in
# WSL and produce a Linux ELF labelled as a Windows artifact — exactly the
# bleedover that per-toolkit and per-variant output trees exist to prevent.
#
# WSL reports Linux and is treated as linux, deliberately. A WSL build emits an
# ordinary Linux ELF: libcuda.so.1 resolves by SONAME, from /usr/lib/wsl/lib
# under WSL and from the driver package on bare Linux, so the artifact is the
# same one and must not be labelled differently. There is no separate wsl value.
# Python since 2026-12-12: tuned_common.shell_commands (assert-host-os); the text above is its specification.
gpu_tuned_assert_host_os() {
    _gpu_tuned_py assert-host-os "${1:-}" "${2:-}"
}

# gpu_tuned_verify_arch <path-to-.so> <expected-arch> — confirms a
# compiled library's embedded cubin(s) are EXACTLY sm_<expected-arch>
# (dots stripped automatically, e.g. "12.1a" -> "sm_121a"), via cuobjdump.
# Fails if no cubins are found, if MULTIPLE arch targets are embedded
# (this is supposed to be a single-arch tuned build, not a fat multi-arch
# one), or if the one found doesn't match.
# Python since 2026-12-12: tuned_common.shell_commands (verify-arch, on CudaCheck); the text above is its specification.
gpu_tuned_verify_arch() {
    local so_file="$1" expected_arch="$2"
    _gpu_tuned_py verify-arch "${so_file}" "${expected_arch}"
}

# gpu_tuned_verify_cuda_compat <path-to-.so> <expected-cuda-ver> —
# confirms the NEEDED libcudart.so.<major> matches the CUDA major version
# this build expects. CUDA's runtime ABI is only forward-compatible within
# the same major version, so a minor-version mismatch is fine but a major
# mismatch is a real problem.
# Python since 2026-12-12: tuned_common.shell_commands (verify-cuda-compat, on CudaCheck); the text above is its specification.
gpu_tuned_verify_cuda_compat() {
    local so_file="$1" expected_cuda_ver="$2"
    _gpu_tuned_py verify-cuda-compat "${so_file}" "${expected_cuda_ver}"
}

# gpu_tuned_verify_cccl_version <cccl-src-dir> <min-version> — confirms the
# CCCL version CPM fetched into <cccl-src-dir> (read from its
# cccl-version.json, e.g. {"major":3,"minor":5,"patch":0}) is >=
# <min-version> ("major.minor.patch"). Warns (does not fail) rather than
# erroring if cccl-version.json isn't found, since not every CCCL-consuming
# repo necessarily vendors it via CPM the same way -- this is a targeted
# regression guard, not a hard CCCL dependency check.
#
# Why this exists: raft hit a real memory-corruption bug on Blackwell/
# SM_12x (thrust::exclusive_scan silently writing OOB when its input and
# output iterators have mismatched types) that turned out to already be
# fixed upstream in CCCL -- backported to branch/3.4.x and first released
# in CCCL v3.4.0. A raft-side fix was opened (NVIDIA/raft#3141) then
# closed once that was verified empirically (reverted the fix, reran
# clean under compute-sanitizer + the full regression suite against
# current CCCL). Without this check, silently pinning an older CCCL
# (e.g. rolling back a rapids-cmake pin) would reintroduce that exact bug
# with no build-time signal.
# Python since 2026-12-12: tuned_common.shell_commands (verify-cccl-version, on CudaCheck); the text above is its specification.
gpu_tuned_verify_cccl_version() {
    local cccl_src_dir="$1" min_version="$2"
    _gpu_tuned_py verify-cccl-version "${cccl_src_dir}" "${min_version}"
}

# gpu_tuned_load_toolkit <data-dir> <variant> <toolkit-id> — selects a CUDA
# toolkit from <data-dir>/toolkits/<toolkit-id>.env (e.g. cu133), then
# reads the optional <data-dir>/toolkits/<variant>-<toolkit-id>.env, which
# overrides any key (both as plain KEY="value" lines, through Python; see below). The toolkit is always one that was named: there is no
# default and no "highest defined" or "newest installed" guess, so a build can
# never silently use a toolkit nobody chose. With no id it is an error that
# lists the defined toolkits (with their CUDA version and whether the install
# is present) and says how to name one (CUDA_TAG or CUDA_VER). Only when both
# stdin and stderr are a terminal does it instead ask which of the listed
# toolkits to use, for this run only; it still never picks one itself, and a
# script, pipe or CI run (no terminal) gets the error. An unknown id is an
# error that lists the defined toolkits too, and an already-set CUDA_HOME that
# differs from the toolkit's is rejected rather than trusted. It only ever
# reads the toolkit files, never /usr/local/cuda or what happens to be
# installed. Exports CUDA_VER, CUDA_TAG, CUDA_HOME, GPU_TUNED_TOOLKIT_LIB_DIR
# (the toolkit's own targets/<arch>-linux/lib, from GPU_TUNED_PLATFORM when
# set, else uname -m) and prepends $CUDA_HOME/bin to PATH. It does not check
# the install: call gpu_tuned_verify_toolkit for that.
gpu_tuned_load_toolkit() {
    local data_dir="$1" variant="$2" tk="${3:-}"
    if [[ -z "${tk}" ]]; then
        local id v home defined listing="" ids=() vers=() homes=() n
        defined="$(_gpu_tuned_py toolkit-list "${data_dir}")" || return 1
        while IFS=$'\t' read -r id v home; do
            [[ -n "${id}" ]] || continue
            ids+=("${id}"); vers+=("${v}"); homes+=("${home}")
            listing+=" ${id}(${v})"
        done <<< "${defined}"
        if [[ -t 0 && -t 2 && ${#ids[@]} -gt 0 ]]; then
            echo "No toolkit was specified. Defined toolkits (set CUDA_TAG or CUDA_VER to skip this question):" >&2
            for n in "${!ids[@]}"; do
                home="${homes[${n}]}"
                printf '  %d) %s  CUDA %s  %s\n' "$((n + 1))" "${ids[${n}]}" "${vers[${n}]}" "$([[ -d "${home}" ]] && echo "installed at ${home}" || echo "NOT installed (${home})")" >&2
            done
            local answer
            read -r -p "Use which toolkit (number or id, empty to cancel)? " answer </dev/stdin || answer=""
            if [[ "${answer}" =~ ^[0-9]+$ && "${answer}" -ge 1 && "${answer}" -le ${#ids[@]} ]]; then
                tk="${ids[$((answer - 1))]}"
            else
                for id in "${ids[@]}"; do [[ "${answer}" == "${id}" ]] && tk="${id}"; done
            fi
            if [[ -z "${tk}" ]]; then
                echo "ERROR: gpu_tuned_load_toolkit: no toolkit chosen ('${answer}')." >&2
                return 1
            fi
            echo "[toolkit] using ${tk}: chosen at the prompt for this run; set CUDA_TAG=${tk} to skip the question." >&2
        else
            echo "ERROR: gpu_tuned_load_toolkit: no toolkit specified. The toolkit is never defaulted or guessed: name it with CUDA_TAG (e.g. CUDA_TAG=cu133) or CUDA_VER (e.g. CUDA_VER=13.3)." >&2
            echo "       available toolkits:${listing:- (none defined under ${data_dir}/toolkits)}" >&2
            return 1
        fi
    fi
    # Reading and checking toolkits/<tk>.env and toolkits/<variant>-<tk>.env is Python since 2026-12-11
    # (tuned_common.shell_commands toolkit-env, ToolkitSpec.read): the files are read as plain KEY="value" lines and
    # printed shell-quoted, never sourced. A refusal (no such file, a key unset, a TOOLKIT_ID that is not <tk>, a
    # malformed line) leaves the caller's variables as they were.
    local assignments
    assignments="$(_gpu_tuned_py toolkit-env "${data_dir}" "${variant}" "${tk}")" || return 1
    unset TOOLKIT_ID TOOLKIT_CUDA_VER TOOLKIT_CUDA_HOME TOOLKIT_NVCC_RELEASE TOOLKIT_NCCL_VERSION
    eval "${assignments}"
    if [[ -n "${CUDA_HOME:-}" && "${CUDA_HOME}" != "${TOOLKIT_CUDA_HOME}" ]]; then
        echo "ERROR: gpu_tuned_load_toolkit: CUDA_HOME is '${CUDA_HOME}' but toolkit ${tk} requires ${TOOLKIT_CUDA_HOME}." >&2
        echo "       Unset CUDA_HOME or point it at the toolkit-versioned directory." >&2
        return 1
    fi
    local platform="${GPU_TUNED_PLATFORM:-$(uname -m)}" target
    case "${platform}" in
        aarch64) target="sbsa-linux" ;;
        x86_64) target="x86_64-linux" ;;
        *) echo "ERROR: gpu_tuned_load_toolkit: unsupported platform '${platform}'" >&2; return 1 ;;
    esac
    export CUDA_VER="${TOOLKIT_CUDA_VER}"
    export CUDA_TAG="${tk}"
    export CUDA_HOME="${TOOLKIT_CUDA_HOME}"
    export GPU_TUNED_TOOLKIT_LIB_DIR="${CUDA_HOME}/targets/${target}/lib"
    export PATH="${CUDA_HOME}/bin:${PATH}"
}

# gpu_tuned_verify_toolkit — after gpu_tuned_load_toolkit, confirms the
# install matches its definition: nvcc exists under CUDA_HOME and reports the
# declared "release X.Y", and (when TOOLKIT_NCCL_VERSION is set) the installed
# libnccl2 package is exactly that version. A mismatched NCCL is the quiet
# failure: apt holds one libnccl2 at a time, so a toolkit other than the one
# it was built for would be bundled with a foreign NCCL.
# Python since 2026-12-12: tuned_common.shell_commands (verify-toolkit, on ToolkitSpec.verify_install) checks the
# loaded toolkit, CUDA_HOME, nvcc and NCCL, and prints the OK line; the PATH gate stays here (it tests what this shell
# resolves) and runs after the NCCL check now, before the OK line is printed. The TOOLKIT_* values go as arguments:
# gpu_tuned_load_toolkit sets them with eval and does not export them.
gpu_tuned_verify_toolkit() {
    local ok
    ok="$(_gpu_tuned_py verify-toolkit "${TOOLKIT_ID:-}" "${CUDA_HOME:-}" "${TOOLKIT_CUDA_HOME:-}" \
        "${TOOLKIT_NVCC_RELEASE:-}" "${TOOLKIT_NCCL_VERSION:-}")" || return 1
    gpu_tuned_check_toolkit_path || return 1
    printf '%s\n' "${ok}"
}

# gpu_tuned_check_toolkit_path -- the PATH gate for the selected toolkit (called by gpu_tuned_verify_toolkit; scripts that
# rebuild PATH afterwards can call it again). The build's CUDA tools must be the ones under $CUDA_HOME, never whatever the
# login shell or update-alternatives happens to put first (/usr/local/cuda/bin follows the alternatives link to the newest
# toolkit). Fails when the first `nvcc` on PATH is not under $CUDA_HOME. Every other directory on PATH that holds an nvcc of a
# different toolkit is listed as a warning (they are shadowed while $CUDA_HOME/bin is first, but a script that resets PATH
# would pick one up); GPU_TUNED_STRICT_TOOLKIT_PATH=1 makes that a failure too. With such a warning it also prints where the
# /usr/local/cuda (update-alternatives) link points when that is a different toolkit, as information only.
# Python since 2026-12-14: tuned_common.shell_commands (check-toolkit-path, on ToolkitSpec.path_gate); the text above is
# its specification. The nvcc this shell resolves (`command -v`, so its hash table counts) and the values go in as
# arguments.
gpu_tuned_check_toolkit_path() {
    _gpu_tuned_py check-toolkit-path "${CUDA_HOME:-}" "$(command -v nvcc 2>/dev/null || true)" "${PATH}" \
        "${GPU_TUNED_STRICT_TOOLKIT_PATH:-}"
}

# gpu_tuned_assert_versioned_runpath <so>... -- fail if a library's RUNPATH/RPATH points through the unversioned
# /usr/local/cuda[-<major>] (the update-alternatives link), which would bind a different toolkit than the one it was built with.
# Python since 2026-12-12: tuned_common.shell_commands (assert-versioned-runpath, on LoaderCheck); the text above is its specification.
gpu_tuned_assert_versioned_runpath() {
    _gpu_tuned_py assert-versioned-runpath "$@"
}

# gpu_tuned_verify_toolkit_libs <elf>... — resolves each file's libraries
# with ldd under LD_LIBRARY_PATH=$GPU_TUNED_TOOLKIT_LIB_DIR and requires that
# libcudart/libcublas/libcublasLt come from under CUDA_HOME and that no
# library comes from a different /usr/local/cuda* tree. Without this, the
# loader's ld.so.conf entries (which follow the /usr/local/cuda symlink to the
# newest toolkit) can satisfy the lookup from the wrong version and a
# "does it load" test passes against the wrong runtime.
# Python since 2026-12-12: tuned_common.shell_commands (verify-toolkit-libs, on LoaderCheck); the text above is its specification.
gpu_tuned_verify_toolkit_libs() {
    _gpu_tuned_py verify-toolkit-libs "${CUDA_HOME:-}" "${GPU_TUNED_TOOLKIT_LIB_DIR:-}" "$@"
}

# gpu_tuned_load_repo_env <file> — sources a repo's tuned/repo.env, which holds
# only what is specific to that repo (CMake flags, paths, extra packages) and
# must never change what the shared device and toolkit files decided. After
# sourcing, every protected key (hardware, toolkit, CUDA_*) is compared with
# its value from before; ALL changed, newly set or unset keys are reported in
# one loud block and the function fails, so a repo cannot quietly drift from
# the shared definitions. Call it after gpu_tuned_load_toolkit.
GPU_TUNED_PROTECTED_KEYS=(
    GPU_TUNED_VARIANT GPU_TUNED_PLATFORM GPU_TUNED_HOST_OS GPU_TUNED_CUDA_ARCH GPU_TUNED_HW_LABEL
    GPU_TUNED_TOOLKIT_LIB_DIR CUDA_VER CUDA_TAG CUDA_HOME
    TOOLKIT_ID TOOLKIT_CUDA_VER TOOLKIT_CUDA_HOME TOOLKIT_NVCC_RELEASE TOOLKIT_NCCL_VERSION
)
gpu_tuned_load_repo_env() {
    local file="$1"
    if [[ ! -f "${file}" ]]; then
        echo "ERROR: gpu_tuned_load_repo_env: no such file: ${file}" >&2
        return 1
    fi
    local k
    local -A was_set=() was_val=()
    for k in "${GPU_TUNED_PROTECTED_KEYS[@]}"; do
        if [[ -n "${!k+x}" ]]; then was_set[${k}]=1; was_val[${k}]="${!k}"; else was_set[${k}]=0; fi
    done
    # shellcheck disable=SC1090
    source "${file}"
    local conflicts=""
    for k in "${GPU_TUNED_PROTECTED_KEYS[@]}"; do
        if [[ -n "${!k+x}" ]]; then
            if [[ "${was_set[${k}]}" -eq 0 ]]; then
                conflicts+="    ${k}: was unset, ${file##*/} sets it to '${!k}'"$'\n'
            elif [[ "${!k}" != "${was_val[${k}]}" ]]; then
                conflicts+="    ${k}: '${was_val[${k}]}' -> '${!k}'"$'\n'
            fi
        elif [[ "${was_set[${k}]}" -eq 1 ]]; then
            conflicts+="    ${k}: '${was_val[${k}]}' -> (unset)"$'\n'
        fi
    done
    if [[ -n "${conflicts}" ]]; then
        echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!" >&2
        echo "ERROR: ${file} conflicts with the shared device/toolkit definitions:" >&2
        printf '%s' "${conflicts}" >&2
        echo "  repo.env may only add repo-specific settings. Remove these lines, or" >&2
        echo "  change the shared file in zbrad/tuned-common if the shared value is wrong." >&2
        echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!" >&2
        return 1
    fi
}

# gpu_tuned_public_repo_url <remote-url> — the public https form of a git
# remote, safe to stamp into a published binary: scp-style and ssh:// remotes
# become https://<host>/<path>, any userinfo (including an `org-123@` SSH host
# alias or an embedded token) is dropped, and a trailing .git is removed.
gpu_tuned_public_repo_url() {
    printf '%s' "${1:-}" | sed -E \
        's#\.git$##; s#^ssh://[^@/]*@([^/:]+)(:[0-9]+)?/#https://\1/#; s#^[^@/:]+@([^:/]+):#https://\1/#; s#^(https?://)[^/@]*@#\1#'
}

# gpu_tuned_git_provenance [fork-url] — one line naming the exact fork and
# upstream commits the current checkout was built from, for the build-info
# stamp. Run from inside the repo (like the stamp itself). Always returns 0 and
# never prints to stderr: every git call is guarded, so a non-fork, a shallow
# or temp-dir wheel build, or a missing upstream ref yields an explicit marker
# instead of tripping the ERR trap.
#
#   fork <url> sha <40-hex>[ dirty][ tag <tuning-tag>], upstream <url> ref <ref> base <40-hex> nearest <tag>+<N>
#
#  - fork sha is the full HEAD hash; " dirty" is added if tracked files differ
#    from HEAD (the stamp would otherwise misidentify the build).
#  - fork tag is GPU_TUNED_BUILD_INFO_TAG if the caller supplies it, else a
#    tuning-* tag already pointing at HEAD. A release script usually tags only
#    after the build, so the caller (or the release-tag helper) must pass it.
#  - upstream ref is GPU_TUNED_UPSTREAM_REF (declare it per repo, e.g. in
#    tuned/repo.env: upstream/master) or, failing that, upstream/HEAD if git
#    has one. It is NOT guessed from main/master/develop: several upstreams
#    release from a branch that main does not contain.
#  - upstream base is merge-base(HEAD, ref): the upstream commit our tuned work
#    sits on. nearest is the closest upstream tag at or before it and the
#    distance from it; our own tuning-* tags are excluded.
#  - Never fetches. upstream/* is as fresh as the last fetch; build-time
#    freshness is not the stamp's job.
#  - Non-forks stamp "upstream none"; an undeclared ref stamps
#    "ref undeclared"; an unresolvable one "base unknown".
# Python since 2026-12-13: tuned_common.shell_commands (git-provenance, on CheckoutProvenance.line); the text above is its
# specification. GPU_TUNED_BUILD_INFO_TAG and GPU_TUNED_UPSTREAM_REF go as arguments (repo.env sets them unexported).
gpu_tuned_git_provenance() {
    _gpu_tuned_py git-provenance "${1:-}" "${GPU_TUNED_BUILD_INFO_TAG:-}" "${GPU_TUNED_UPSTREAM_REF:-}"
}

# gpu_tuned_embed_build_info <so-or-bin-path> <variant> <package> <version>
# [hw-label] [repo-url] [section-name] — embeds a greppable build-info
# string into a custom ELF section on the given file, readable later via
# `readelf -p <section> <file>` or plain `strings`. Safe at runtime: a
# custom section with no program-header entry is simply ignored by the
# dynamic loader. Idempotent: strips any prior stamp of the same section
# name first (re-running --add-section on an existing section name
# empirically corrupts objcopy's own in-place rewrite).
#
# Section defaults to .<package>_build_info (non-alnum chars in <package>
# replaced with '_') -- pass [section-name] explicitly (with or without
# the leading '.') to override, e.g. when several different packages
# must all land in the SAME fixed section for a downstream consumer that
# greps one constant name (see zbrad/raft's raft_wheel_common.sh, which
# stamps both libraft and librmm into .raft_build_info regardless of
# which package is being stamped).
#
# Always stamps the exact source commit (git rev-parse --short HEAD, run
# from the caller's cwd -- every tuned/build.sh|wheel.sh invokes this from
# REPO_ROOT) in addition to <version>, rather than trusting <version> to
# carry it. It didn't always: some tuned-builds version schemes embed a
# git sha in the version string itself (e.g. pytorch's old
# BASE.dev<date>+git<sha>...), others (e.g. a plain semver, or a
# tuning.<N> commit-count scheme) don't -- a caller passing one of the
# latter used to leave the stamped binary itself with no way back to the
# exact commit, unlike its GitHub release title. Auto-detecting here
# means it can't be forgotten by a caller either way.
#
# Optional GPU_TUNED_BUILD_INFO_DEPS (env var, single line): what this
# artifact bundles or was built against, appended as ", deps <text>" so it
# is readable from the binary itself (e.g. "kvikio 26.12.00, raft
# v26.12-gb10-cu134-g9d97792e"). Unset, the stamp is unchanged. An env var
# rather than an 8th argument so the per-repo embed_build_info wrappers need
# no change.
#
# The stamp also records the fork and upstream commits (see
# gpu_tuned_git_provenance), placed before ", commit <short>" so anything
# already parsing that field is unaffected. Env inputs, all optional:
# GPU_TUNED_UPSTREAM_REF (the upstream ref to base on) and
# GPU_TUNED_BUILD_INFO_TAG (the tuning tag this build will be released as).
gpu_tuned_embed_build_info() {
    local target="$1" variant="$2" package="$3" version="$4" hw_label="${5:-${2}}" repo_url="${6:-}" section_override="${7:-}"
    local section tmp git_sha provenance
    if [ -n "${section_override}" ]; then
        section="${section_override}"
        [[ "${section}" == .* ]] || section=".${section}"
    else
        section=".$(printf '%s' "${package}" | tr -c 'A-Za-z0-9' '_')_build_info"
    fi
    git_sha="$(git rev-parse --short HEAD 2>/dev/null)" || git_sha="unknown"
    provenance="$(gpu_tuned_git_provenance "${repo_url}")"
    tmp="$(mktemp)"
    {
        printf '%s-%s build: %s v%s (%s)' "${package}" "${variant}" "${package}" "${version}" "${hw_label}"
        [ -n "${repo_url}" ] && printf ', %s' "${repo_url}"
        printf ', %s' "${provenance}"
        printf ', commit %s' "${git_sha}"
        [ -n "${GPU_TUNED_BUILD_INFO_DEPS:-}" ] && printf ', deps %s' "${GPU_TUNED_BUILD_INFO_DEPS//$'\n'/ }"
        printf ', built %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } > "${tmp}"
    objcopy --remove-section "${section}" "${target}" 2>/dev/null || true
    objcopy --add-section "${section}=${tmp}" "${target}"
    rm -f "${tmp}"
}

# gpu_tuned_verify_build_info <file> <package> <expected-version>
# [section-override] — reads back the ELF section gpu_tuned_embed_build_info
# stamped and confirms it exists and actually carries <expected-version>.
# Exists because a stamp can be silently discarded downstream of where it
# was applied: a packaging step (e.g. scikit-build-core's `python -m build
# --wheel`) can run its own fresh install pass into a temp prefix sourced
# from the build tree's own compiled output, never touching -- and
# therefore never carrying forward -- whatever copy was stamped earlier.
# Confirmed empirically for pytorch's wheel.sh: a test marker stamped on
# the pre-build .so did not survive into the built wheel at all. Call this
# on the FINAL shipped artifact (the built wheel's own contents, or the
# installed file in a consuming venv), not just right after stamping a
# pre-build copy -- checking only the latter would have reported success
# in the exact case that was actually broken.
#
# <expected-version> is a substring match (the section's full message
# includes package/variant/hw_label/commit/timestamp around it), so pass
# just the version string, not the whole expected message. Commit sha is
# deliberately not checked: a consumer generally knows the version it
# asked for but not independently which commit that version maps to --
# report the section's full content instead of gating on it.
#
# Hard-fails (non-zero, message to stderr) if the section is missing
# entirely or present but doesn't mention <expected-version>; prints the
# section's content and returns 0 on success.
# Python since 2026-12-12: tuned_common.shell_commands (verify-build-info, on BuildInfo.section_name/section_text);
# the text above is its specification. It reads the section table itself instead of objcopy --dump-section, which
# (binutils 2.42) exits 0 for a section that does not exist: a missing section is now "has no <section> section", as
# documented, where the bash version said "section is empty".
gpu_tuned_verify_build_info() {
    _gpu_tuned_py verify-build-info "${1:-}" "${2:-}" "${3:-}" "${4:-}"
}

# gpu_tuned_protect_torch_pin <venv-dir> [<exact-torch-version>] — guards a
# venv's tuned (non-PyPI) torch install against being silently swapped out
# by a companion package's exact torch pin (e.g. `pip install torchvision`
# hard-pins torch==2.13.0 and, without this, pip's resolver just
# uninstalls whatever tuned build is there and installs that instead --
# no warning). <exact-torch-version> is read directly from the venv
# itself (`<venv-dir>/bin/python -c 'import torch; print(torch.__version__)'`)
# when omitted; pass it explicitly only to override.
#
# Deriving the version from the venv, rather than requiring the caller to
# type or copy it in, is deliberate: a hand-typed/copy-pasted version
# string from a DIFFERENT repo or session is exactly how zbrad/ComfyUI's
# constraints-gb10.txt ended up pinning a torch build
# (2.15.0+gb10.cu133.tuning.v29) that was never actually installed there
# -- the real install stayed at
# 2.14.0.dev20260707+gitc36325c5ba.gb10.cu133, so the guard was silently
# protecting the wrong version (confirmed 2026-09-22; see that repo's
# tuned_torch_venv_pip_constraint.md).
#
# The GPU codename (variant) is likewise extracted from the version
# string itself -- the first "<variant>.cu<digits>" match (e.g. "gb10" in
# "0.7.0+gb10.cu134.tuning.35", or in the legacy dev form
# "2.14.0.dev20260707+gitc36325c5ba.gb10.cu133") -- and used to name the
# constraints file (constraints-<variant>.txt) instead of the old
# hardcoded "constraints-gb10.txt", which was wrong for any rtx40/rtx50
# venv this ran against. Fails loudly, rather than defaulting to "gb10",
# if no variant marker is found.
#
# Writes <venv-dir>/../constraints-<variant>.txt (one line: the pinned
# torch version) and <venv-dir>/pip.conf (constraint= pointing at it) --
# pip reads {sys.prefix}/pip.conf automatically for any venv-prefixed
# `pip`/`python -m pip` invocation, no activation needed. Idempotent:
# safe to call again after rebuilding/reinstalling the tuned torch wheel.
#
# Effect once wired in: a future `pip install torchvision` (or anything
# else that hard-pins torch) fails loudly with a ResolutionImpossible
# conflict instead of silently downgrading torch. When that happens and
# the package is actually needed: `pip install --no-deps <package>`, then
# manually verify it still works against the tuned torch (a real call on
# a CUDA tensor, not just import -- see zbrad/ComfyUI project memory
# for the torchvision/torchaudio compatibility checks done this way).
gpu_tuned_protect_torch_pin() {
    local venv_dir="$1" torch_version="${2:-}"
    if [[ -z "${venv_dir}" ]]; then
        echo "ERROR: gpu_tuned_protect_torch_pin: usage: gpu_tuned_protect_torch_pin <venv-dir> [<exact-torch-version>]" >&2
        return 1
    fi
    if [[ ! -d "${venv_dir}" ]]; then
        echo "ERROR: gpu_tuned_protect_torch_pin: no such venv dir: ${venv_dir}" >&2
        return 1
    fi
    if [[ -z "${torch_version}" ]]; then
        local py="${venv_dir}/bin/python"
        if [[ ! -x "${py}" ]]; then
            echo "ERROR: gpu_tuned_protect_torch_pin: no python at ${py}" >&2
            return 1
        fi
        torch_version="$("${py}" -c 'import torch; print(torch.__version__)' 2>/dev/null)" || true
        if [[ -z "${torch_version}" ]]; then
            echo "ERROR: gpu_tuned_protect_torch_pin: '${py} -c \"import torch\"' produced no version -- is torch installed in ${venv_dir}?" >&2
            return 1
        fi
    fi

    # A wheel label spells a hyphenated variant with dots (gpu_tuned_variant_label),
    # and a dotted label cannot be split back on its own: "+g9710.rtx50.win.cu134"
    # reads exactly like an scm prefix in front of a one-segment variant. So when the
    # build's own variant is known, trust it; otherwise take the last segment, which
    # is right for every single-segment variant and is what this always did.
    local variant
    if [[ -n "${GPU_TUNED_VARIANT:-}" ]] && gpu_tuned_valid_variant "${GPU_TUNED_VARIANT}" \
        && [[ "${torch_version}" == *"$(gpu_tuned_variant_label "${GPU_TUNED_VARIANT}").cu"* ]]; then
        variant="${GPU_TUNED_VARIANT}"
    else
        variant="$(grep -oE '[a-z][a-z0-9]*\.cu[0-9]+' <<< "${torch_version}" | head -1 | sed -E 's/\.cu[0-9]+$//')" || true
    fi
    if [[ -z "${variant}" ]]; then
        echo "ERROR: gpu_tuned_protect_torch_pin: no '<variant>.cu<digits>' marker found in '${torch_version}' -- not a tuned build?" >&2
        return 1
    fi

    local repo_dir constraints_file
    repo_dir="$(cd "${venv_dir}/.." && pwd)"
    constraints_file="${repo_dir}/constraints-${variant}.txt"

    cat > "${constraints_file}" <<EOF
# Pins the ${variant}-tuned torch build so any future \`pip install\` in
# this venv is forced to keep it -- without this, pip's resolver treats
# an exact torch pin from a dependency (e.g. torchvision/torchaudio
# hard-pinning a specific torch version) as authoritative and silently
# uninstalls the tuned build in favor of a generic PyPI one. Wired in via
# <venv>/pip.conf's [install] constraint=. Generated by
# gpu_tuned_protect_torch_pin (zbrad/tuned-common), which reads this
# version directly from the venv's own \`torch.__version__\` -- rerun it
# whenever the tuned torch wheel is rebuilt/reinstalled to refresh this
# pin, rather than hand-editing the version string below.
torch==${torch_version}
EOF

    cat > "${venv_dir}/pip.conf" <<EOF
[install]
constraint = ${constraints_file}
EOF

    echo "OK: pinned torch==${torch_version} for ${venv_dir} (constraint: ${constraints_file})"
}

# gpu_tuned_short_ver <version-string> — reduces a "x.y.z..." version (any
# number of trailing dot-separated components -- patch, build metadata,
# etc.) to "x.y", stripping leading zeros from x/y (e.g. "26.10.00" ->
# "26.10", "01.02.3" -> "1.2"). Errors rather than silently echoing the
# unmodified input if <version-string> doesn't have at least an "x.y."
# prefix to reduce. Consolidates a regex independently duplicated 5 times
# across raft's and faiss's own package.sh/release.sh/wheel.sh.
gpu_tuned_short_ver() {
    local version="$1" short
    short="$(printf '%s' "${version}" | sed -E 's/^0*([0-9]+)\.0*([0-9]+)\..*/\1.\2/')"
    if [[ ! "${short}" =~ ^[0-9]+\.[0-9]+$ ]]; then
        echo "ERROR: gpu_tuned_short_ver: could not reduce '${version}' to an 'x.y' short version (expected at least 'x.y.<something>')." >&2
        return 1
    fi
    echo "${short}"
}

# gpu_tuned_cuda_subdir <base-dir> <cuda-tag> [<variant>] — prints
# <base-dir>/<cuda-tag>[/<variant>], the CUDA-version-specific form of a
# per-repo output directory, so builds against two CUDA toolkits never share
# one (a shared build dir carries the other toolkit's CMake cache, a shared
# staging or dist dir gets overwritten or deleted by the other toolkit's
# run, and a shared test log lets one toolkit's results satisfy the other's
# publish gate). <cuda-tag> is the "cu133" form; <variant> is optional.
# Fails (exit 1, message on stderr) on a malformed tag or variant.
gpu_tuned_cuda_subdir() {
    local base="$1" cuda_tag="$2" variant="${3:-}"
    if [[ -z "${base}" ]]; then
        echo "ERROR: gpu_tuned_cuda_subdir: base dir is empty." >&2
        return 1
    fi
    if [[ ! "${cuda_tag}" =~ ^cu[0-9]{3,4}$ ]]; then
        echo "ERROR: gpu_tuned_cuda_subdir: cuda tag '${cuda_tag}' is not of the form cu<digits> (e.g. cu133)." >&2
        return 1
    fi
    if [[ -z "${variant}" ]]; then
        echo "${base}/${cuda_tag}"
    elif [[ "${variant}" =~ ^[a-z0-9_-]+$ ]]; then
        echo "${base}/${cuda_tag}/${variant}"
    else
        echo "ERROR: gpu_tuned_cuda_subdir: variant '${variant}' is malformed." >&2
        return 1
    fi
}

# gpu_tuned_out_dir <kind> <repo-root> <cuda-tag> [<variant>] — an output directory in the
# per-toolkit tree, tuned/build/<cuda-tag>/ (gitignored via build/), the layout raft and cuvs use
# (changed 2026-10-12 from cpp/build/<cuda>/<variant> and dist/<cuda>/<variant>):
#   build    -> <repo-root>/tuned/build/<cuda-tag>/cmake      the one fixed compile path per toolkit
#   dist     -> <repo-root>/tuned/build/<cuda-tag>/dist       built wheels/tarballs
#   dist shared -> <repo-root>/tuned/build/<cuda-tag>/dist-shared   a SIBLING of dist, never inside
#                   it: wheel.sh clears dist before copying the shared wheels in from here
#   releases -> <repo-root>/tuned/build/<cuda-tag>/releases   generated release inputs (checksums,
#                   test logs); the tracked RELEASE_NOTES_*.md stay in tuned/releases/
# There is no variant level: two variants never share a build tree (gpu_tuned_claim_toolkit_tree
# refuses it). The fixed path is what lets ccache hit and keeps ninja's log for timings. <variant>
# is accepted for source compatibility and only validated; "shared" selects dist-shared. Repos with
# a different layout (faiss) call gpu_tuned_cuda_subdir directly. Fails on an unknown kind or a
# malformed tag or variant.
gpu_tuned_out_dir() {
    local kind="$1" root="$2" cuda_tag="$3" variant="${4:-}" base
    base="$(gpu_tuned_cuda_subdir "${root}/tuned/build" "${cuda_tag}" "${variant}")" || return 1
    base="${base%/"${variant}"}"
    case "${kind}" in
        build) echo "${base}/cmake" ;;
        dist)
            if [[ "${variant}" == shared ]]; then echo "${base}/dist-shared"; else echo "${base}/dist"; fi
            ;;
        releases) echo "${base}/releases" ;;
        *)
            echo "ERROR: gpu_tuned_out_dir: unknown kind '${kind}' (expected build, dist or releases)." >&2
            return 1
            ;;
    esac
}

# gpu_tuned_claim_toolkit_tree <repo-root> <cuda-tag> <variant> — create tuned/build/<cuda-tag>/ and
# record which variant owns it in .variant. With no variant level in the layout, a tree last used
# by another variant would silently mix their objects; this refuses instead (a separate checkout,
# or a different machine, is the way to build another variant). Idempotent for the same variant.
gpu_tuned_claim_toolkit_tree() {
    local root="$1" cuda_tag="$2" variant="$3" dir owner
    [[ -n "${variant}" ]] || { echo "ERROR: gpu_tuned_claim_toolkit_tree: a variant is required." >&2; return 1; }
    dir="$(gpu_tuned_cuda_subdir "${root}/tuned/build" "${cuda_tag}")" || return 1
    mkdir -p "${dir}"
    if [[ -f "${dir}/.variant" ]]; then
        owner="$(cat "${dir}/.variant")"
        if [[ "${owner}" != "${variant}" ]]; then
            echo "ERROR: gpu_tuned_claim_toolkit_tree: ${dir} was built for variant '${owner}', not '${variant}'. Use a separate checkout for another variant." >&2
            return 1
        fi
    else
        printf '%s\n' "${variant}" > "${dir}/.variant"
    fi
}

# gpu_tuned_wheel_version <wheel-path> <pkg-name-prefix> — extracts the
# full version string from a built wheel's filename: the segment between
# "<pkg-name-prefix>-" and the next "-", e.g.
# "flash_attn-2.7.2.post1+cu133-cp312-cp312-linux_aarch64.whl" with prefix
# "flash_attn" -> "2.7.2.post1+cu133". <pkg-name-prefix> is inlined into a
# sed pattern as-is (no regex-escaping) -- fine for the plain
# alnum/underscore package names used across this fleet, not a general-
# purpose escape-anything helper. Callers strip any "+local" segment
# themselves (${VERSION%%+*} -- trivial bash, not worth a function) when
# they need a release-tag-safe base version instead of the full one.
# Consolidates a regex independently duplicated 3 times across
# flash-attention's, flash-attention-vllm's, and vllm's own wheel.sh/
# release.sh.
# Python since 2026-12-13: tuned_common.shell_commands (wheel-version, on WheelLabel.version); the text above is its specification.
gpu_tuned_wheel_version() {
    _gpu_tuned_py wheel-version "${1:-}" "${2:-}"
}

# gpu_tuned_require_clean_tree — refuses (returns 1) unless the git checkout in
# the current directory has no uncommitted changes to tracked files. Called by
# gpu_tuned_publish_release, so a published build always matches the commit its
# build-info stamp names (a dirty tree stamps " dirty"). Untracked files are
# ignored: build output lands there and would make every build dirty. There is
# deliberately no override; local test builds don't publish. Prints which tree
# it checked, because a few release scripts do not cd to the repo root first.
# Python since 2026-12-12: tuned_common.shell_commands (require-clean-tree, on ReleaseRepo); the text above is its specification.
gpu_tuned_require_clean_tree() {
    _gpu_tuned_py require-clean-tree "$(pwd)"
}

# --- JSON build-info stamp (docs/ARCHITECTURE.md, "Build info") -------------------------------------
# One line of strict JSON in the fixed ELF section .tuned_build_info, readable with
#   gpu_tuned_read_build_info <file> | jq .      (or: readelf -p .tuned_build_info <file>)
# It replaces the free-text stamp of gpu_tuned_embed_build_info, which stays for repos that have not
# moved. Fields are given as name=value arguments: a dotted name nests (fork.url=... puts "url" in the
# "fork" object), a :int, :bool or :null suffix on the name sets the JSON type (everything else is a
# string). The writer is python3's json module (tuned_common.build_info since 2026-12-12), so quoting and
# escaping are never hand-built.

# gpu_tuned_build_info_json [name[:type]=value]... -- prints the JSON object, "schema" first. Fails loudly
# on a bad name, a bad int or bool, a duplicate, or a name that is both a value and a parent.
# Python since 2026-12-12: tuned_common.shell_commands (build-info-json, on BuildInfo); the text above is its specification.
gpu_tuned_build_info_json() {
    _gpu_tuned_py build-info-json "$@"
}

# gpu_tuned__build_info_full [name[:type]=value]... -- (internal) prints the JSON object for the arguments plus the
# checkout's git fields and a UTC "built" time (arguments win over the automatic fields). Run from inside the repo.
# The git fields are gpu_tuned__git_info_fields' (removed 2026-12-13: this was its only caller), whose text was:
#   gpu_tuned__git_info_fields -- name=value lines describing the checkout: fork.url, fork.commit (40 hex),
#   fork.dirty, fork.commit_count (a repo-relative count, information only: never an identity), and, when an
#   `upstream` remote exists, upstream.url, upstream.ref (GPU_TUNED_UPSTREAM_REF, else upstream/HEAD, else null),
#   upstream.base (merge-base with the ref) and upstream.nearest_tag ("<tag>+<distance>"). Never fetches, never
#   fails: a non-git directory yields no fields.
# Python since 2026-12-13: tuned_common.shell_commands (build-info-full, on CheckoutProvenance.fields and BuildInfo), one
# Python start where bash made one for the JSON alone; errors still name gpu_tuned_build_info_json.
gpu_tuned__build_info_full() {
    _gpu_tuned_py build-info-full "${GPU_TUNED_UPSTREAM_REF:-}" "$@"
}

# gpu_tuned_embed_build_info_json <elf> [name[:type]=value]... -- stamps <elf> with the JSON object built from
# the arguments plus the checkout's git fields and a UTC "built" time (arguments win over the automatic
# fields). Replaces any earlier .tuned_build_info section, so it is idempotent. A caller-given field
# `fork.url=` overrides the origin URL. Run it from inside the repo, like the older stamp.
# Python since 2026-12-13: tuned_common.shell_commands (embed-build-info-json, on BuildInfo.embed, which still runs
# objcopy); the text above is its specification.
gpu_tuned_embed_build_info_json() {
    _gpu_tuned_py embed-build-info-json "${GPU_TUNED_UPSTREAM_REF:-}" "$@"
}

# gpu_tuned_write_build_info_json <out-file> [name[:type]=value]... -- the same JSON object as
# gpu_tuned_embed_build_info_json, written to <out-file> (one line) for an artifact that is not an ELF and so cannot carry a
# section: a static archive, a tree of files. Ship the file in the artifact as BUILD_INFO.json (docs/ARCHITECTURE.md H7).
gpu_tuned_write_build_info_json() {
    local out="${1:-}" json
    shift || true
    [ -n "${out}" ] || { echo "ERROR: gpu_tuned_write_build_info_json: need an output file." >&2; return 1; }
    json="$(gpu_tuned__build_info_full "$@")" || return 1
    printf '%s\n' "${json}" > "${out}"
}

# gpu_tuned_read_build_info <elf> -- prints the build info as one line of JSON. Reads .tuned_build_info when
# present; otherwise a legacy free-text <name>_build_info section is wrapped as {"schema":"text","section":
# "...","text":"..."} so old artifacts stay readable by the same tooling. Returns 1 with a message if the file
# carries neither. Reads the ELF section table itself (little-endian ELF64, which every target here is),
# never rewrites the file, and needs only python3.
# Python since 2026-12-12: tuned_common.shell_commands (read-build-info, on BuildInfo); the text above is its specification.
gpu_tuned_read_build_info() {
    local file="${1:-}"
    [ -f "${file}" ] || { echo "ERROR: gpu_tuned_read_build_info: ${file:-<none>} is not a file." >&2; return 1; }
    _gpu_tuned_py read-build-info "${file}"
}

# gpu_tuned_verify_build_info_json <elf> [name[:type]=expected]... -- reads the stamp and requires each given
# field to equal the expected value (dotted names reach into objects; :int and :bool compare as JSON types).
# Fails loudly naming the field, the expected and the actual value; with no fields it only requires valid JSON.
gpu_tuned_verify_build_info_json() {
    local file="${1:-}" json
    shift || true
    json="$(gpu_tuned_read_build_info "${file}")" || return 1
    gpu_tuned__verify_json_fields "${json}" "$@"
}

# gpu_tuned_verify_build_info_json_file <json-file> [name[:type]=expected]... -- the same field check for a
# BUILD_INFO.json written by gpu_tuned_write_build_info_json (an artifact that is not an ELF). Fails loudly naming the
# field, the expected and the actual value; with no fields it only requires valid JSON.
gpu_tuned_verify_build_info_json_file() {
    local file="${1:-}" json
    shift || true
    [ -s "${file}" ] || { echo "ERROR: gpu_tuned_verify_build_info_json_file: ${file:-<none>} is missing or empty." >&2; return 1; }
    json="$(cat "${file}")"
    gpu_tuned__verify_json_fields "${json}" "$@"
}

# gpu_tuned__verify_json_fields <json-text> [name[:type]=expected]... -- (internal) shared by the two verifiers above.
# Python since 2026-12-12: tuned_common.shell_commands (verify-json-fields, on BuildInfo); the text above is its specification.
gpu_tuned__verify_json_fields() {
    _gpu_tuned_py verify-json-fields "$@"
}

# gpu_tuned_fetch_nccl_release <release-tag> <dest-dir> -- download a zbrad/nccl release, check the tarball
# against its published sha256, check its BUILD_INFO names the tag, and extract it into <dest-dir> (the
# tarball's top directory is stripped, so <dest-dir>/lib/libnccl_static.a and <dest-dir>/include/nccl.h
# exist). Idempotent: a <dest-dir> already holding that tag is left alone. Needs `gh` logged in. Never
# extracts a tag whose files do not match their checksum, never leaves a half-extracted <dest-dir>, and
# refuses to replace a destination whose path has no /nccl/ component. pytorch's tuned/fetch_nccl.sh is the
# same logic as a script; new callers use this.
gpu_tuned_fetch_nccl_release() {
    local tag="${1:-}" dest="${2:-}" work tarball top
    [[ -n "${tag}" && -n "${dest}" ]] || { echo "ERROR: gpu_tuned_fetch_nccl_release: need <release-tag> <dest-dir>." >&2; return 1; }
    [[ "${dest}" == */nccl/* ]] || { echo "ERROR: gpu_tuned_fetch_nccl_release: refusing destination ${dest} (no /nccl/ component)." >&2; return 1; }
    if [[ -f "${dest}/.tag" && "$(cat "${dest}/.tag")" == "${tag}" && -f "${dest}/lib/libnccl_static.a" ]]; then
        return 0
    fi
    command -v gh >/dev/null || { echo "ERROR: gpu_tuned_fetch_nccl_release: needs the gh CLI to download zbrad/nccl ${tag}." >&2; return 1; }
    work="$(mktemp -d)"
    echo "[nccl] downloading zbrad/nccl ${tag}" >&2
    if ! gh release download "${tag}" --repo zbrad/nccl --pattern '*.tar.gz' --pattern '*.tar.gz.sha256' --dir "${work}" >&2; then
        rm -rf "${work}"; echo "ERROR: gpu_tuned_fetch_nccl_release: could not download zbrad/nccl ${tag}." >&2; return 1
    fi
    tarball="$(find "${work}" -maxdepth 1 -name '*.tar.gz' | head -1)"
    if [[ ! -f "${tarball}" || ! -f "${tarball}.sha256" ]]; then
        rm -rf "${work}"; echo "ERROR: gpu_tuned_fetch_nccl_release: zbrad/nccl ${tag} has no tarball and .sha256 asset pair." >&2; return 1
    fi
    if ! (cd "${work}" && sha256sum -c "$(basename "${tarball}").sha256" >/dev/null 2>&1); then
        rm -rf "${work}"; echo "ERROR: gpu_tuned_fetch_nccl_release: the tarball does not match its published sha256." >&2; return 1
    fi
    tar -xzf "${tarball}" -C "${work}" || { rm -rf "${work}"; return 1; }
    top="$(find "${work}" -mindepth 1 -maxdepth 1 -type d | head -1)"
    if ! grep -q "^tag=${tag}$" "${top}/BUILD_INFO" 2>/dev/null; then
        rm -rf "${work}"; echo "ERROR: gpu_tuned_fetch_nccl_release: BUILD_INFO in the tarball does not say tag=${tag}." >&2; return 1
    fi
    if [[ ! -f "${top}/lib/libnccl_static.a" || ! -f "${top}/include/nccl.h" ]]; then
        rm -rf "${work}"; echo "ERROR: gpu_tuned_fetch_nccl_release: the tarball lacks lib/libnccl_static.a or include/nccl.h." >&2; return 1
    fi
    echo "${tag}" > "${top}/.tag"
    mkdir -p "$(dirname "${dest}")"
    rm -rf -- "${dest}"
    mv "${top}" "${dest}"
    rm -rf "${work}"
    echo "[nccl] ${tag} verified and extracted to ${dest}" >&2
}

# gpu_tuned_verify_bundled_cuda_flavor <cuda-version> <file>... -- for each system file a package is about to
# bundle, find the Debian package that owns it (dpkg -S) and refuse if that package carries a CUDA flavour
# (+cuda<X.Y> in its version) other than <cuda-version>. A NCCL built for CUDA 13.3 shipped in a 13.4 package
# is exactly this. A file no package owns, or a package with no +cuda flavour, is not judged here (the
# toolkit file's pinned versions and the package gate cover those). Fails loudly naming file, package and both
# flavours. Never installs or changes anything.
# Python since 2026-12-12: tuned_common.shell_commands (verify-bundled-cuda-flavor, on CudaCheck); the text above is its specification.
gpu_tuned_verify_bundled_cuda_flavor() {
    _gpu_tuned_py verify-bundled-cuda-flavor "${1:-}" "${@:2}"
}

# gpu_tuned_check_wheel_label <wheel-path> -- refuses (returns 1) unless the wheel's file name
# carries a date-form local version: <public>+[<scm>.]<variant>.cu<cuda>.<YYYYMMDD>[.<seq>] with a
# real calendar date and no ".0" sequence (docs/VERSIONING.md). Reads the file NAME only, so it
# runs before anything is uploaded. The same rule as tools/wheel_version_audit.py's DATED class
# (tests/test_wheel_version_audit.py cross-checks the two). Anything else (no label, platform-only
# +cu133, the retired tuning.N counter, legacy tuning.vN) is refused.
# Python since 2026-12-12: tuned_common.shell_commands (check-wheel-label, on WheelLabel); the text above is its specification.
gpu_tuned_check_wheel_label() {
    _gpu_tuned_py check-wheel-label "${1:-}"
}

# gpu_tuned_check_release_tag <tag> -- refuses (returns 1) unless the release tag carries the
# date label (docs/ARCHITECTURE.md E2/E3): a native tag v<upstream-version>-<YYYYMMDD>.<seq>-<variant>-cu<cuda>
# (or the older v0.<YYYYMMDD>.<seq>-<variant>-cu<cuda>), or a
# wheel tag whose version ends .cu<cuda>.<YYYYMMDD>[.<seq>]. It is gpu_tuned_date_label's own
# grammar, so what is accepted here is what the sequence allocator sees as taken. A commit count,
# an upstream version or a sha never names a release. Reads the tag text only, so it runs before
# anything reaches gh.
# Python since 2026-12-12: tuned_common.shell_commands (check-release-tag, on NativeTag); the text above is its specification.
gpu_tuned_check_release_tag() {
    _gpu_tuned_py check-release-tag "${1:-}"
}

# gpu_tuned_verify_resolves_in <dir> <elf> <lib-regex>... -- the smoke-test proof that an extracted
# package is what runs: with <dir>/lib (and <dir>/lib64) first on LD_LIBRARY_PATH, every
# <lib-regex> (matched against the library's file name) must resolve, by ldd, to a file inside
# <dir>, never to a build tree or a stock install. LD_LIBRARY_PATH outranks a binary's RUNPATH, so
# a test binary built against the build tree still shows whether the package's copy is picked.
# Fails loudly naming the library and where it resolved. Extra LD_LIBRARY_PATH entries (the
# toolkit's) may be passed in GPU_TUNED_SMOKE_LD_EXTRA.
# Python since 2026-12-12: tuned_common.shell_commands (verify-resolves-in, on LoaderCheck.resolves_in); the text above is its specification.
gpu_tuned_verify_resolves_in() {
    _gpu_tuned_py verify-resolves-in "${GPU_TUNED_SMOKE_LD_EXTRA:-}" "$@"
}

# gpu_tuned_newest_release_tag <variant> <cuda-tag> -- reads release tags on stdin (one per line, in any order) and
# prints the newest native tag for that variant and toolkit (gpu_tuned_native_tag_fields: both dated forms). Ranked by
# upstream version, each part compared as a number (1.10.0 above 1.9.0; the older v0. form is version 0), then by
# date, then sequence (.10 above .2), never by list order. A tag in a pre-date form (v<ver>-<variant>-<cuda>[-g<sha>])
# is never preferred over a dated one; with no dated tag it falls back to the first such tag, with a NOTE on stderr,
# so a consumer keeps working until a dated release exists (ARCHITECTURE.md E7). Prints nothing and returns 1 if no
# tag matches at all.
# Python since 2026-12-12: tuned_common.shell_commands (newest-release-tag, on NativeTag); the text above is its specification.
gpu_tuned_newest_release_tag() {
    _gpu_tuned_py newest-release-tag "${1:-}" "${2:-}"
}

# gpu_tuned_smoke_wheel <wheel> <dist-name> <import-name> [<stamp-section> <stamp-library>]
# -- install a built wheel into a CLEAN throwaway venv and load it once, before anything is
# published. Nothing from the build tree, the build venv or the repo is on the path: the probe
# runs with `python -I` from an empty directory, so it sees only what a user of the wheel would.
# Checks, in order, each failing loudly:
#   1. the file name carries a date-form label (gpu_tuned_check_wheel_label);
#   2. the wheel's python tag fits the interpreter that will load it;
#   3. it installs, and the venv holds exactly ONE <dist-name> distribution at exactly the
#      wheel's version (a stock wheel pulled in as a dependency would show up here);
#   4. `import <import-name>` works, its __version__ is the wheel's version, and it is loaded from
#      inside the venv;
#   5. if <stamp-section> and <stamp-library> are given, the build-info stamp in the installed
#      <stamp-library> names that version (gpu_tuned_verify_build_info);
#   6. for import-name torch: CUDA is usable, torch.version.cuda is the release the label's cu<NNN>
#      names, a small GPU matmul is correct, and (when GPU_TUNED_SMOKE_EXPECT_CAP=<major.minor> is
#      set) the device capability is that one.
# Needs network for the wheel's pure-python dependencies unless GPU_TUNED_SMOKE_FIND_LINKS=<dir>
# is set (then `--no-index --find-links`). GPU_TUNED_SMOKE_SKIP_LABEL=1 skips step 1 and says so,
# for a wheel built before the date form; the skip is printed, never counted as a pass.
# GPU_TUNED_SMOKE_KEEP=1 keeps the venv and prints its path.
gpu_tuned_smoke_wheel() {
    local wheel="${1:-}" dist="${2:-}" imp="${3:-}" section="${4:-}" stamp_lib="${5:-}"
    local fn="gpu_tuned_smoke_wheel"
    if [[ -z "${wheel}" || -z "${dist}" || -z "${imp}" ]]; then
        echo "ERROR: ${fn}: usage: ${fn} <wheel> <dist-name> <import-name> [<stamp-section> <stamp-library>]" >&2
        return 1
    fi
    [[ -f "${wheel}" ]] || { echo "ERROR: ${fn}: ${wheel} is not a file." >&2; return 1; }
    local base version local_part
    base="$(basename "${wheel}")"
    version="$(gpu_tuned_wheel_version "${wheel}" "${dist//-/_}")" || return 1

    if [[ "${GPU_TUNED_SMOKE_SKIP_LABEL:-}" == 1 ]]; then
        echo "SKIP: ${fn}: version label check (GPU_TUNED_SMOKE_SKIP_LABEL=1)"
    else
        gpu_tuned_check_wheel_label "${wheel}" || return 1
    fi

    local py pytag interp_tag
    py="$(_gpu_tuned_py_bin "${fn}")" || return 1
    pytag="$(printf '%s' "${base}" | sed -E 's/^[^-]+-[^-]+-([^-]+)-.*/\1/')"
    interp_tag="$("${py}" -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')" || return 1
    if [[ "${pytag}" == cp* && "${pytag}" != "${interp_tag}" ]]; then
        echo "ERROR: ${fn}: ${base} is built for ${pytag} but ${py} is ${interp_tag}; the smoke test would load nothing." >&2
        return 1
    fi

    local venv work rc=0
    work="$(mktemp -d)"
    venv="${work}/venv"
    "${py}" -m venv "${venv}" || { rm -rf "${work}"; return 1; }
    local pip_args=(install --quiet)
    if [[ -n "${GPU_TUNED_SMOKE_FIND_LINKS:-}" ]]; then
        pip_args+=(--no-index --find-links "${GPU_TUNED_SMOKE_FIND_LINKS}" --find-links "$(dirname "${wheel}")")
    fi
    # GPU_TUNED_SMOKE_PIN="torch==2.15.0+gb10.cu134.20261012" (space-separated requirements) pins
    # dependencies the wheel only names loosely (torch>=...), and GPU_TUNED_SMOKE_EXTRA_LINKS=<dir>
    # adds a directory holding those exact wheels while the index stays available for everything
    # else. Without them a loose torch requirement resolves to stock torch from PyPI and the smoke
    # test would exercise a pairing nobody ships.
    local pins=()
    if [[ -n "${GPU_TUNED_SMOKE_PIN:-}" ]]; then
        read -r -a pins <<< "${GPU_TUNED_SMOKE_PIN}"
    fi
    [[ -z "${GPU_TUNED_SMOKE_EXTRA_LINKS:-}" ]] || pip_args+=(--find-links "${GPU_TUNED_SMOKE_EXTRA_LINKS}")
    echo "smoke: installing ${base} into a clean venv${pins[*]:+ (pinned: ${pins[*]})}"
    if ! env -u PYTHONPATH -u PYTHONHOME "${venv}/bin/python" -m pip "${pip_args[@]}" "${wheel}" "${pins[@]}" >"${work}/pip.log" 2>&1; then
        echo "ERROR: ${fn}: pip could not install ${base}:" >&2
        tail -15 "${work}/pip.log" >&2
        rm -rf "${work}"
        return 1
    fi

    mkdir "${work}/empty"
    local probe="${work}/probe.out" probe_py
    probe_py="$(_gpu_tuned_py_script smoke_probe)" || { rm -rf "${work}"; return 1; }
    # Python since 2026-12-12: tuned_common/smoke_probe.py (stdlib only), fed on stdin to the clean venv's python
    # exactly as the heredoc was, so its sys.path is unchanged and the package is never on it.
    ( cd "${work}/empty" && env -u PYTHONPATH -u PYTHONHOME "${venv}/bin/python" -I - "${dist}" "${imp}" <"${probe_py}" >"${probe}" 2>"${work}/probe.err"
    ) || rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "ERROR: ${fn}: loading ${imp} from the clean venv failed (exit ${rc}):" >&2
        tail -15 "${work}/probe.err" >&2
        [[ "${GPU_TUNED_SMOKE_KEEP:-}" == 1 ]] && echo "venv kept: ${venv}" >&2 || rm -rf "${work}"
        return 1
    fi

    local key val dists="" modver="" modfile="" cuda_avail="" cuda_ver="" cap="" mm=""
    while IFS== read -r key val; do
        case "${key}" in
            dists) dists="${val}" ;; module_version) modver="${val}" ;; module_file) modfile="${val}" ;;
            cuda_available) cuda_avail="${val}" ;; cuda_version) cuda_ver="${val}" ;;
            capability) cap="${val}" ;; matmul_ok) mm="${val}" ;;
        esac
    done <"${probe}"

    local problems=()
    [[ "${dists}" == "${version}" ]] || problems+=("installed ${dist} versions are '${dists}', expected exactly '${version}'")
    # A package whose __version__ is a static string (no local label) is checked against the base
    # version only, with GPU_TUNED_SMOKE_MODULE_VERSION=base; the installed distribution's version
    # (checked above) still has to match the full label exactly.
    local want_modver="${version}"
    [[ "${GPU_TUNED_SMOKE_MODULE_VERSION:-}" == base ]] && want_modver="${version%%+*}"
    [[ "${modver}" == "${want_modver}" ]] || problems+=("${imp}.__version__ is '${modver}', expected '${want_modver}'")
    [[ "${modfile}" == "${venv}"/* ]] || problems+=("${imp} loaded from '${modfile}', not from inside the clean venv")
    if [[ -n "${section}" && -n "${stamp_lib}" ]]; then
        local lib
        lib="$(find "${venv}" -name "${stamp_lib}" -not -type l 2>/dev/null | head -1)"
        if [[ -z "${lib}" ]]; then
            problems+=("stamp library ${stamp_lib} not found in the installed wheel")
        elif ! gpu_tuned_verify_build_info "${lib}" "${dist}" "${version}" "${section}" >/dev/null 2>"${work}/stamp.err"; then
            problems+=("build-info stamp in ${stamp_lib}: $(tr '\n' ' ' <"${work}/stamp.err")")
        fi
    fi
    if [[ "${imp}" == torch ]]; then
        local label_cuda
        label_cuda="$(printf '%s' "${version}" | sed -nE 's/.*\.cu([0-9]+)\..*/\1/p')"
        [[ "${cuda_avail}" == True ]] || problems+=("torch.cuda.is_available() is '${cuda_avail}'")
        if [[ -n "${label_cuda}" ]]; then
            [[ "${cuda_ver/./}" == "${label_cuda}" ]] || problems+=("torch.version.cuda is '${cuda_ver}' but the label says cu${label_cuda}")
        fi
        [[ "${mm}" == True ]] || problems+=("GPU matmul check returned '${mm}'")
        if [[ -n "${GPU_TUNED_SMOKE_EXPECT_CAP:-}" && "${cap}" != "${GPU_TUNED_SMOKE_EXPECT_CAP}" ]]; then
            problems+=("device capability is '${cap}', expected ${GPU_TUNED_SMOKE_EXPECT_CAP}")
        fi
    fi

    if [[ "${GPU_TUNED_SMOKE_KEEP:-}" == 1 ]]; then echo "venv kept: ${venv}"; else rm -rf "${work}"; fi
    if [[ ${#problems[@]} -gt 0 ]]; then
        local p
        for p in "${problems[@]}"; do echo "ERROR: ${fn}: ${p}" >&2; done
        return 1
    fi
    echo "OK: ${fn}: ${base} installs and loads cleanly (${imp} ${modver}${cap:+, device ${cap}, cuda ${cuda_ver}})"
}

# gpu_tuned_check_mapped_libs <python> <strict|allow-identical> <venv-only-prefixes> <setup-code>
# -- prove that a process using the installed packages maps each shared library from one file, and the tuned ones
# from the venv. In a fresh `<python> -I -W ignore` process, run from an empty directory with PYTHONPATH unset, it
# runs <setup-code> (the caller's imports and a CUDA call, e.g. "import torch; torch.zeros(1, device=\"cuda\")"),
# then reads the process's memory maps and refuses:
#   1. a library name mapped from two different files. strict: any two files fail. allow-identical: byte-identical
#      copies pass (the pip nvidia-cuda-runtime wheel and the toolkit can ship the same libcudart), and Python
#      extension modules (names with ".cpython-") are not compared, since packages may share a file name. In both
#      modes one WSL2 driver pair counts as one library: the /usr/lib/wsl/lib/ loader stub plus the
#      /usr/lib/wsl/drivers/<inf dir>/ library it loads, with exactly one libdxcore mapped, from /usr/lib/wsl/lib/.
#      (On WSL2, LD_DEBUG=files shows /usr/lib/wsl/lib/libcuda.so.1 loading libdxcore.so and then the driver-store
#      libcuda.so.1.1 by full path.)
#   2. a library whose name starts with one of <venv-only-prefixes> (comma-separated, e.g. "libtorch,libc10")
#      mapped from outside the interpreter's sys.prefix.
# Prints one verdict line, "clean", "clean (byte-identical copies of: a, b)" or the problems, and returns 0 only
# for a clean verdict (2 for a usage error). If the probe itself fails, its last lines are printed instead.
# GPU_TUNED_MAPS_FILE=<file> reads that file instead of the process's /proc/self/maps (for the tests).
# Python since 2026-12-14: tuned_common.shell_commands (check-mapped-libs, on MappedLibs; the probe the target python
# runs is python/tuned_common/mapped_libs_probe.py, moved there unchanged). The text above is its specification.
gpu_tuned_check_mapped_libs() {
    _gpu_tuned_py check-mapped-libs "${1:-}" "${2:-}" "${3:-}" "${4:-}"
}

# gpu_tuned_require_pushed [repo-dir] -- fail unless HEAD is contained in a branch on origin (fetched first). A GitHub
# release tags a commit on the remote: with an unpushed HEAD, `gh release create --target <branch>` silently tags the
# remote branch's OLD tip, so the tag and the uploaded artifact name different sources (found 2026-10-18: a cu133
# package built from an unpushed merge was published against the previous tip). rc 1 names the cause.
# Python since 2026-12-12: tuned_common.shell_commands (require-pushed, on ReleaseRepo); the text above is its specification.
gpu_tuned_require_pushed() {
    _gpu_tuned_py require-pushed "${1:-.}"
}

# gpu_tuned_publish_release <owner/repo> <tag> <title> <notes-or-@notes-file>
# [asset-spec ...] — publish a GitHub release via `gh release create`,
# always targeting the "tuned-builds" branch (every consumer in this fleet
# always does; call `gh release create` directly for the rare exception).
# <notes-or-@notes-file>: pass literal notes text, or "@<path>"
# (curl-style) to use --notes-file <path> instead -- covers raft's own
# release.sh/wheel.sh/raft_wheel_librmm_shared.sh, which choose between a
# generated notes file and an inline fallback string. Each <asset-spec> is
# passed through as-is to `gh release create` (its own "<path>#<label>"
# attachment syntax) -- pass as many as needed, including via an expanded
# array (`"${ASSETS[@]}"`). Requires at least one asset: a release with
# nothing attached is always a caller mistake in this fleet (forgot to
# build/package first), not a legitimate case.
#
# GPU_TUNED_PRERELEASE=1 publishes it as a GitHub pre-release (`--prerelease`),
# which GitHub never marks Latest (e.g. a dev build of upstream's main, not of an
# upstream release tag). Unset or anything else: a normal release.
#
# Refuses to publish from a dirty tree (gpu_tuned_require_clean_tree), run
# against the current directory's checkout, before anything reaches `gh`.
#
# Consolidates a call independently hand-written 12 times across 10 repos
# (raft alone 3x) -- see
# ~/.claude/design/tuned-common-consolidation-candidates.md finding #1.
# Python since 2026-12-12: tuned_common.shell_commands (publish-release, on ReleasePublish); the text above is its specification.
gpu_tuned_publish_release() {
    local repo="$1" tag="$2" title="$3" notes="$4"
    shift 4
    _gpu_tuned_py publish-release "$(pwd)" "${GPU_TUNED_PRERELEASE:-}" \
        "${GPU_TUNED_RELEASE_TARGET:-}" "${repo}" "${tag}" "${title}" "${notes}" "$@"
}

# --- release vs publish (docs/ARCHITECTURE.md B3, I3, I5) -------------------------------------------
# release.sh runs the gates and, only if all pass, writes a ready-marker (gpu_tuned_release_ready). It never
# publishes. publish.sh reads the marker and publishes exactly what the gates saw (gpu_tuned_publish_ready); with no
# marker, or with HEAD or an asset changed since, it refuses. So nothing is published by running release.sh.

# gpu_tuned_release_gates key=value ... -- the gates every native release.sh repeated. Run it from the repo root.
# Keys: tag variant cuda info (package-info.txt) built (the build-tree library the tests linked; optional)
# test_log test_pass (ERE that must match the test log) tarball smoke_log notes packaged (the packaged commit).
# Prints "  ok:" / "  FAIL:" lines; rc 1 if any failed. A repo adds its own gates around the call with the same format.
# Python since 2026-12-12: tuned_common.shell_commands (release-gates, on ReleaseGates); the text above is its specification.
gpu_tuned_release_gates() {
    _gpu_tuned_py release-gates "$@"
}

# gpu_tuned_release_marker_clear <marker> -- release.sh calls this first, so a failing run leaves no marker.
gpu_tuned_release_marker_clear() {
    rm -f -- "${1:?gpu_tuned_release_marker_clear: marker path required}" "${1}.published"
}

# gpu_tuned_release_ready <marker> <owner/repo> <tag> <title> <notes-file> <asset-spec ...> -- after every gate passed,
# record what publish.sh may publish: the repo, tag, title, HEAD, the notes file and each asset (path#label) with the
# sha256 of each. Does not publish. Asset paths and the notes file are stored absolute. GPU_TUNED_PRERELEASE=1 records
# prerelease=1, so publish.sh publishes a pre-release (gpu_tuned_publish_release) whatever its own environment says.
# Python since 2026-12-12: tuned_common.shell_commands (release-ready, on ReleaseGates); the text above is its specification.
gpu_tuned_release_ready() {
    local marker="${1:?marker}" repo="${2:?repo}" tag="${3:?tag}" title="${4:?title}" notes="${5:?notes}"
    shift 5
    _gpu_tuned_py release-ready "${GPU_TUNED_PRERELEASE:-}" "${marker}" "${repo}" "${tag}" "${title}" "${notes}" "$@"
}

# gpu_tuned_publish_ready <marker> -- publish.sh's whole job. Refuses unless the marker exists and HEAD, the notes and
# every asset are exactly what release.sh's gates saw; then gpu_tuned_publish_release (clean tree, pushed, tag shape);
# then the marker is renamed <marker>.published so the same gates cannot publish twice. Run it from the repo root.
# Python since 2026-12-12: tuned_common.shell_commands (publish-ready, on ReleasePublish); the text above is its specification.
gpu_tuned_publish_ready() {
    local marker="${1:?marker}"
    _gpu_tuned_py publish-ready "$(pwd)" "${GPU_TUNED_RELEASE_TARGET:-}" "${marker}"
}

# gpu_tuned_verify_venv <venv-dir> <repo-root> — sanity-checks an existing
# venv before build.sh/wheel.sh reuse it, instead of silently building on
# top of corruption. Catches two concrete failure modes hit in practice: a
# venv effectively copied from another repo (bin/pip's shebang -- an
# absolute path baked in at creation by both `python3 -m venv` and `uv
# venv` alike -- resolves outside this venv entirely), and a stray
# <repo-root>/*.egg-info or build/**/CMakeCache.txt left pointing at a
# different repo, either of which silently shadows/misdirects a real
# build. Does not check pyvenv.cfg's `command=` key -- `uv venv` doesn't
# write one, only `python3 -m venv` does.
# Python since 2026-12-12: tuned_common.shell_commands (verify-venv, on VenvCheck); the text above is its specification.
gpu_tuned_verify_venv() {
    _gpu_tuned_py verify-venv "$1" "$2"
}

# gpu_tuned_audit_pinned <pip-cmd> <pkg>=<expected-local-tag> [...] —
# prints each package's installed version, and WARNs (not fatal -- callers
# decide whether to treat it as an error) if a tuned build's local-version
# tag isn't present in what's actually installed, e.g. an untuned
# torch/flashinfer wheel silently shadowing the tuned one via a later,
# unrelated pip install. <pip-cmd> is the pip to inspect -- a venv's
# bin/pip, or `python3 -m pip --user` for flashinfer's shared ~/.local.
#
# `|| true` on the `pip show` pipeline: pip show exits 1 for a package
# that isn't installed -- a normal, expected outcome here (the
# "not installed" branch below), not a real error -- but every caller in
# this fleet runs under `set -o pipefail`, which would otherwise propagate
# that exit 1 out of the pipe-to-sed and abort the whole calling script.
# Confirmed the hard way: flashinfer's build.sh died silently, mid-audit,
# on exactly this the first time it ran flashinfer-cubin (correctly, not
# installed) through gpu_tuned_audit_stray below.
# Python since 2026-12-12: tuned_common.shell_commands (audit-pinned, on VenvCheck); the text above is its specification.
gpu_tuned_audit_pinned() {
    _gpu_tuned_py audit-pinned "$1" "${@:2}"
}

# gpu_tuned_audit_stray <pip-cmd> <pkg> [...] — WARNs (not fatal) if any of
# the named packages are installed at all. For packages known to cause
# trouble just by being present, not because of a version conflict, but
# because they aren't part of this fleet's actual dependency chain and can
# trip an unrelated runtime version check (see: flashinfer-cubin).
# Python since 2026-12-12: tuned_common.shell_commands (audit-stray, on VenvCheck); the text above is its specification.
gpu_tuned_audit_stray() {
    _gpu_tuned_py audit-stray "$1" "${@:2}"
}

# gpu_tuned_valid_variant <variant> -- succeeds for a well-formed variant name:
# lowercase alphanumeric segments joined by "-" (gb10, rtx50, rtx50-win, n1x-win).
# The hyphen is where the host OS goes (see devices/gb10.conf). It cannot lead,
# trail or double, so "-" stays usable as the field separator around a variant in a
# release tag (v0.<date>.<seq>-<variant>-cu<cuda>) and in a SONAME mark
# ("-<variant>-<toolkit>"): both anchor on the "-cu<digits>" that follows, so the
# variant between them is whatever is left, however many segments it has.
gpu_tuned_valid_variant() {
    [[ "${1:-}" =~ ^[a-z][a-z0-9]*(-[a-z0-9]+)*$ ]]
}

# gpu_tuned_variant_label <variant> -- prints the variant as a PEP 440 local version
# spells it: hyphens become dots (rtx50-win -> rtx50.win). The ONE place that
# conversion happens, and it is not cosmetic. PEP 440 normalizes "-" to "." inside a
# local label, so a hyphen written into a wheel version comes back out of the
# installed metadata as a dot and the filename no longer matches the string we built
# -- the same failure the rules below exist to prevent. A release tag and a device
# name keep the hyphen; only the wheel label is dotted, so a release titled
# "rtx50-win" ships a wheel labelled "rtx50.win". Fails on a malformed variant
# rather than emitting a bad label.
gpu_tuned_variant_label() {
    if ! gpu_tuned_valid_variant "${1:-}"; then
        echo "ERROR: gpu_tuned_variant_label: variant '${1:-}' must be lowercase alphanumeric, optionally joined by '-' (e.g. gb10, rtx50-win)." >&2
        return 1
    fi
    printf '%s\n' "${1//-/.}"
}

# gpu_tuned_valid_date <YYYYMMDD> -- succeeds only for an 8-digit date that is a
# real calendar day and does not start with 0 (a leading zero is stripped by
# PEP 440 normalization, so it would not match its own wheel filename). The date
# is round-tripped through `date -u -d` and compared, not trusted on exit code.
gpu_tuned_valid_date() {
    local d="${1:-}"
    [[ "${d}" =~ ^[1-9][0-9]{7}$ ]] || return 1
    [ "$(date -u -d "${d:0:4}-${d:4:2}-${d:6:2}" +%Y%m%d 2>/dev/null || true)" = "${d}" ]
}

# gpu_tuned_valid_stamp <YYYYMMDDhhmm> -- succeeds for a release-label stamp (2026-12-15,
# docs/VERSIONING.md): a real calendar date (gpu_tuned_valid_date) and a 24-hour UTC time,
# hh 00-23 and mm 00-59. DateLabel.valid_stamp is the Python twin.
gpu_tuned_valid_stamp() {
    local s="${1:-}"
    [[ "${s}" =~ ^[1-9][0-9]{11}$ ]] || return 1
    [[ "${s:8:4}" =~ ^([01][0-9]|2[0-3])[0-5][0-9]$ ]] || return 1
    gpu_tuned_valid_date "${s:0:8}"
}

# gpu_tuned_local_version_dated <variant> <cuda-compact> <YYYYMMDDhhmm | YYYYMMDD> [<seq>] --
# prints the date-form PEP 440 local label: <variant>.cu<cuda>.<YYYYMMDDhhmm> for a UTC stamp
# (2026-12-15, docs/VERSIONING.md: one segment, because PEP 440 drops the leading zeros of a
# separate .hhmm), which takes no <seq> (0 or empty only), or the older
# <variant>.cu<cuda>.<YYYYMMDD>.<seq> for an 8-digit date.
# A hyphenated variant is written with dots here and only here, through
# gpu_tuned_variant_label: pass rtx50-win, get rtx50.win.cu134.<date>.<seq>, because
# PEP 440 would make that substitution itself and leave the filename disagreeing
# with the string. The release tag keeps the hyphen (gpu_tuned_native_tag).
# e.g. "0.7.0+gb10.cu134.20261010.0" and, for a second build the same day,
# "0.7.0+gb10.cu134.20261010.1". Replaced "<variant>.cu<cuda>.tuning.<N>" (user
# decision 2026-10-11, docs/VERSIONING.md); the counter form's code was removed 2026-12-12.
#
# <seq> is the build's sequence within its date: 0 (the default) is the first
# build; it is always written, as in the native release tag (v0.<date>.<seq>), so
# one integer renders both. It must be a canonical integer (no leading zeros).
# Since 2026-10-16 (user decision) the first build is written ".0"; wheels labelled
# with the bare date before that stay valid, are read as sequence 0 and are never
# renamed. PEP 440 sorts "<date>.0" above "<date>" (checked with packaging), so a
# new ".0" build ranks above an old bare one of the same date, as it should.
gpu_tuned_local_version_dated() {
    local variant="${1:-}" cuda="${2:-}" date="${3:-}" seq="${4:-0}" vlabel
    if ! vlabel="$(gpu_tuned_variant_label "${variant}")"; then
        echo "ERROR: gpu_tuned_local_version_dated: variant '${variant}' must be lowercase alphanumeric, optionally joined by '-' (e.g. gb10, rtx50-win)." >&2
        return 1
    fi
    if [[ ! "${cuda}" =~ ^[0-9]+$ ]]; then
        echo "ERROR: gpu_tuned_local_version_dated: cuda-compact '${cuda}' must be digits only (e.g. 134 for CUDA 13.4)." >&2
        return 1
    fi
    if [[ ${#date} -eq 12 ]]; then
        if ! gpu_tuned_valid_stamp "${date}"; then
            echo "ERROR: gpu_tuned_local_version_dated: stamp '${date}' must be a real UTC date and 24-hour time as YYYYMMDDhhmm." >&2
            return 1
        fi
        if [[ "${seq}" != "0" ]]; then
            echo "ERROR: gpu_tuned_local_version_dated: a YYYYMMDDhhmm stamp takes no sequence (got '${seq}')." >&2
            return 1
        fi
        echo "${vlabel}.cu${cuda}.${date}"
        return 0
    fi
    if ! gpu_tuned_valid_date "${date}"; then
        echo "ERROR: gpu_tuned_local_version_dated: date '${date}' must be a real calendar date as YYYYMMDD (or a YYYYMMDDhhmm stamp), not starting with 0." >&2
        return 1
    fi
    if [[ ! "${seq}" =~ ^(0|[1-9][0-9]*)$ ]]; then
        echo "ERROR: gpu_tuned_local_version_dated: sequence '${seq}' must be a canonical integer (0 = first build of the day, no leading zeros)." >&2
        return 1
    fi
    echo "${vlabel}.cu${cuda}.${date}.${seq}"
}

# --- Python delegates (moving tuned-common.sh onto python/tuned_common, 2026-12-11) ------------------------------
# A ported gpu_tuned_* function keeps its name, arguments, stdout and exit code; its body is one _gpu_tuned_py call,
# which runs tuned_common.shell_commands from the package beside this file: tuned/common-py/ in a consumer (vendored
# by tuned-common's tools/vendor.py) or python/ in a tuned-common checkout. A missing package, or no Python at least
# _GPU_TUNED_PY_MIN, is a loud failure, never a fallback. The directory is resolved once, when this file is sourced.
_GPU_TUNED_LIB_DIR="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null && pwd)"

# _gpu_tuned_py_pkg <caller> -- prints the directory holding the tuned_common package, or fails loudly.
_gpu_tuned_py_pkg() {
    local dir
    for dir in "${_GPU_TUNED_LIB_DIR}/common-py" "${_GPU_TUNED_LIB_DIR}/python"; do
        if [[ -f "${dir}/tuned_common/shell_commands.py" ]]; then printf '%s\n' "${dir}"; return 0; fi
    done
    echo "ERROR: ${1}: the tuned_common package is not beside ${_GPU_TUNED_LIB_DIR} (common-py/ or python/); vendor it with tuned-common's tools/vendor.py sync." >&2
    return 1
}

# _gpu_tuned_py_script <name> -- prints the path of tuned_common/<name>.py, a standalone script that another
# interpreter (a clean venv, a caller's python) reads on stdin, so the package itself is never on its sys.path.
_gpu_tuned_py_script() {
    local pkg
    pkg="$(_gpu_tuned_py_pkg "${FUNCNAME[1]:-_gpu_tuned_py_script}")" || return 1
    printf '%s\n' "${pkg}/tuned_common/${1}.py"
}

# The oldest Python tuned_common runs on: 3.14.10, what the fleet runs (user, 2026-12-12: leave the nodes on 3.14.10
# for now). Older Pythons get no fallback.
_GPU_TUNED_PY_MIN="3.14.10"

# _gpu_tuned_py_ok <python> -- true when <python> runs and is at least _GPU_TUNED_PY_MIN. It must print the token
# "tuned-py-ok", not just exit 0: a stub python3 that exits 0 without running anything (a fake in a test venv, a broken
# shim) would otherwise be taken as the bridge, and every delegated gate would pass silently through it.
_gpu_tuned_py_ok() {
    [[ "$("${1}" -I -c 'import sys; print("tuned-py-ok" if sys.version_info[:3] >= tuple(map(int, sys.argv[1].split("."))) else "old")' \
        "${_GPU_TUNED_PY_MIN}" 2>/dev/null)" == "tuned-py-ok" ]]
}

# _gpu_tuned_py_bin <caller> -- prints the first of python3, python3.15, python3.14 on PATH that is at least
# _GPU_TUNED_PY_MIN, or fails loudly naming each one it found. Ubuntu 24.04's /usr/bin/python3 is 3.12, so python3
# alone is not enough. _gpu_tuned_py keeps the answer in _GPU_TUNED_PY_BIN for the rest of the shell; the functions
# that make a venv (smoke, audit, build venv) ask it again each time, so a removed venv is never reused.
_gpu_tuned_py_bin() {
    local cand path ver found=""
    for cand in python3 python3.15 python3.14; do
        path="$(command -v "${cand}")" || continue
        if _gpu_tuned_py_ok "${path}"; then
            printf '%s\n' "${path}"; return 0
        fi
        ver="$("${path}" -I -c 'import platform; print(platform.python_version())' 2>/dev/null)" || ver=""
        found+=" ${path} ${ver:-(does not run)}"
    done
    echo "ERROR: ${1}: Python ${_GPU_TUNED_PY_MIN} or newer is required as python3, python3.15 or python3.14 on PATH;" \
        "found:${found:- none}." >&2
    return 1
}

_gpu_tuned_py() {
    local caller="${FUNCNAME[1]:-_gpu_tuned_py}" pkg
    pkg="$(_gpu_tuned_py_pkg "${caller}")" || return 1
    [[ -n "${_GPU_TUNED_PY_BIN:-}" ]] || _GPU_TUNED_PY_BIN="$(_gpu_tuned_py_bin "${caller}")" || return 1
    "${_GPU_TUNED_PY_BIN}" -I -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from tuned_common.shell_commands import ShellCommands; sys.exit(ShellCommands.main(sys.argv[1:]))' "${pkg}" "$@"
}

# gpu_tuned_date_label <version-string> -- prints the "<YYYYMMDD>[.<seq>]" label
# at the END of a date-form tuned version (e.g. "0.7.0+gb10.cu134.20261010.1" ->
# "20261010.1"; ".0" and the older bare spelling both read as "20261010"), or nothing (still
# exit 0) if the version does not end that way.
# Anchored on the "<variant>.cu<cuda>." that precedes it, because without the old
# "tuning" marker a bare digit match would also hit a CUDA segment or setuptools_scm's
# g<sha>. An impossible calendar date or a zero-padded sequence is not a label. Never
# fails (callers run under pipefail).
# Python since 2026-12-11: tuned_common.shell_commands (date-label); the text above is its specification.
gpu_tuned_date_label() {
    _gpu_tuned_py date-label "${1:-}"
}

# gpu_tuned_native_tag_version <tag> -- the upstream version a native release tag names:
# "1.0.0" for v1.0.0-<date>.<seq>-<variant>-cu<cuda>, "0" for the older v0.<date>.<seq>-... form (which named no
# upstream version). Prints nothing (exit 0) for anything else.
gpu_tuned_native_tag_version() {
    local t="${1:-}"
    [[ -n "$(gpu_tuned_date_label "${t}")" ]] || return 0
    if [[ "${t}" =~ ^v0\.[1-9][0-9]{7}\. ]]; then printf '0\n'; return 0; fi
    if [[ "${t}" =~ ^v([0-9.]+)-[1-9][0-9]{7}\. ]]; then printf '%s\n' "${BASH_REMATCH[1]}"; fi
    return 0
}

# gpu_tuned_native_tag <variant> <cuda-tag> <label> [<upstream-version>] -- the release tag of a native
# (non-wheel) build. With <upstream-version> (user decision 2026-11-13, docs/VERSIONING.md):
# v<upstream-version>-<YYYYMMDD>.<seq>-<variant>-<cuda-tag>, e.g. v1.0.0-20261114.0-gb10-cu134, where the
# version is the upstream release the source is based on (1-4 dot-separated canonical integers). Without
# it, the older form v0.<YYYYMMDD>.<seq>-<variant>-<cuda-tag>, e.g. v0.20261011.0-gb10-cu134, for repos not
# yet migrated; the 0 there names no version and ranks below any real one. <label> is
# "<YYYYMMDD>[.<seq>]" from gpu_tuned_allocate_date_label; the sequence is always written here
# (0 for a bare date), as a wheel version does too (user decision 2026-10-16). gpu_tuned_date_label reads the tag back.
# A hyphenated variant stays hyphenated here -- v0.20261105.0-rtx50-win-cu134 -- because "-" is only a field
# separator in a tag and the reader anchors on the trailing "-cu<digits>". Unlike a wheel label, which is dotted.
# Python since 2026-12-11: tuned_common.shell_commands (native-tag); the text above is its specification.
gpu_tuned_native_tag() {
    _gpu_tuned_py native-tag "${1:-}" "${2:-}" "${3:-}" "${4:-}"
}

# gpu_tuned_native_tag_fields <tag> -- one parser for every dated native tag form. Prints one line,
# "<version> <date> <seq> <variant> <cuda-tag>", and exit 0; prints nothing and returns 1 for anything else.
#   v1.0.0-20261115.1-gb10-cu134            -> 1.0.0 20261115 1 gb10 cu134    (2026-11-13 form)
#   v0.20261011.0-gb10-cu134                -> 0 20261011 0 gb10 cu134        (older form, version 0)
# An impossible date reads as no tag. Until 2026-12-12 it also read the SemVer form and printed a channel and a
# dev-build column (7 fields); both went with that form (user decision, docs/VERSIONING.md).
# Python since 2026-12-12: tuned_common.shell_commands (native-tag-fields, on NativeTag); the text above is its specification.
gpu_tuned_native_tag_fields() {
    _gpu_tuned_py native-tag-fields "${1:-}"
}

# gpu_tuned_nvcc_compact [cuda-home] -- the CUDA release that <cuda-home>/bin/nvcc reports,
# without the dot ("134" for 13.4, "1310" for 13.10), for the <cuda> part of a wheel label.
# <cuda-home> defaults to $CUDA_HOME. Reads the nvcc that will really compile, not a directory
# name, so the label cannot disagree with the build; a wheel script that also lets setup.py
# read nvcc (vllm) gets the same answer in both places. Not truncated: vllm's old setup.py cut
# it to three characters, which would turn 13.10 into "131". Fails loudly if nvcc is absent
# or its output cannot be read.
gpu_tuned_nvcc_compact() {
    local home="${1:-${CUDA_HOME:-}}" out rel
    if [ -z "${home}" ]; then
        echo "ERROR: gpu_tuned_nvcc_compact: no CUDA home given and CUDA_HOME is not set." >&2
        return 1
    fi
    if [ ! -x "${home}/bin/nvcc" ]; then
        echo "ERROR: gpu_tuned_nvcc_compact: ${home}/bin/nvcc is not an executable." >&2
        return 1
    fi
    out="$("${home}/bin/nvcc" --version 2>/dev/null || true)"
    rel="$(printf '%s\n' "${out}" | grep -oE 'release [0-9]+\.[0-9]+' | head -1 | awk '{print $2}' || true)"
    if [[ ! "${rel}" =~ ^[0-9]+\.[0-9]+$ ]]; then
        echo "ERROR: gpu_tuned_nvcc_compact: cannot read a 'release X.Y' from ${home}/bin/nvcc --version." >&2
        return 1
    fi
    printf '%s\n' "${rel/./}"
}

# gpu_tuned_taken_date_labels [dir] [remote] -- one "<YYYYMMDD>[.<seq>]" per line for every
# date label already carried by a release tag in <remote> (default origin) or locally.
# Tags are read with `git ls-remote`, not `gh release list` (which pages at 30 and needs auth);
# a GitHub release is a git tag, so it is listed. Fails if the remote cannot be read: a silent
# fallback to local tags could hand out a sequence that is already published.
# Python since 2026-12-11: tuned_common.shell_commands (taken-date-labels); the text above is its specification.
gpu_tuned_taken_date_labels() {
    _gpu_tuned_py taken-date-labels "${1:-.}" "${2:-origin}"
}

# gpu_tuned_next_seq <YYYYMMDD> -- reads the taken labels on stdin and prints the LOWEST
# sequence (0, 1, 2, ...) whose label is not taken: 0 is the bare date, n is "<date>.<n>".
# Lowest-unused, not highest-plus-one, so a gap is filled and the answer does not depend on
# order. The sequence is per date across the repo (a second build that day gets .1 even for a
# different CUDA tag), which keeps one integer per build date.
# Python since 2026-12-11: tuned_common.shell_commands (next-seq); the text above is its specification.
gpu_tuned_next_seq() {
    _gpu_tuned_py next-seq "${1:-}"
}

# gpu_tuned_label_seq <label> -- the sequence integer of a "<YYYYMMDD>[.<seq>]" label
# (0 for a bare date). One integer renders as the wheel label (0 omitted) and, later, as the
# native tag v0.<date>.<seq> (0 written).
gpu_tuned_label_seq() {
    local label="${1:-}"
    if [[ "${label}" == *.* ]]; then printf '%s\n' "${label#*.}"; else printf '0\n'; fi
}

# gpu_tuned_label_text <label> -- the label as a tag or file name writes it: a <YYYYMMDDhhmm>
# stamp as it is, an older "<YYYYMMDD>[.<seq>]" label as <YYYYMMDD>.<seq> with the sequence
# always written. Use it instead of splicing "${label%%.*}.$(gpu_tuned_label_seq ...)", which
# turns a stamp into "<stamp>.0". Refuses (returns 1) anything else.
gpu_tuned_label_text() {
    local label="${1:-}"
    if [[ ${#label} -eq 12 ]] && gpu_tuned_valid_stamp "${label}"; then
        printf '%s\n' "${label}"
    elif gpu_tuned_valid_date "${label%%.*}" && [[ "${label}" != *.* || "${label#*.}" =~ ^[1-9][0-9]*$ ]]; then
        printf '%s.%s\n' "${label%%.*}" "$(gpu_tuned_label_seq "${label}")"
    else
        echo "ERROR: gpu_tuned_label_text: '${label}' is not a <YYYYMMDDhhmm> or <YYYYMMDD>[.<seq>] label." >&2
        return 1
    fi
}

# gpu_tuned_allocate_date_label [dir] [remote] -- prints the label for a build: the UTC clock now as one
# 12-digit <YYYYMMDDhhmm> (24-hour clock), e.g. 202612152045. The label says when the binaries were built or
# packaged (user decision 2026-12-15); it reads neither HEAD's date nor any tags, so it needs no network, and
# [dir] and [remote] are accepted and not used. Allocate once per chain and record it: two calls a minute apart
# give two labels. GPU_TUNED_LABEL=<YYYYMMDDhhmm> gives the label instead (a relabel passing one label through a
# rebuild); the older <YYYYMMDD>[.<seq>] form is only read, never written. GPU_TUNED_LABEL_SEQ is retired and
# fails loudly if set.
# Python since 2026-12-11: tuned_common.shell_commands (allocate-date-label); the text above is its specification.
gpu_tuned_allocate_date_label() {
    # Passed on the call so unexported overrides still count, as they did in bash.
    GPU_TUNED_LABEL="${GPU_TUNED_LABEL:-}" GPU_TUNED_LABEL_SEQ="${GPU_TUNED_LABEL_SEQ:-}" \
        _gpu_tuned_py allocate-date-label "${1:-.}" "${2:-origin}"
}

# gpu_tuned_build_local_version <variant> [dir] [remote] -- the complete tuned local-version
# suffix for a build: <variant>.cu<cuda>.<YYYYMMDDhhmm>, e.g. gb10.cu134.202612152045.
# The one place a wheel script gets its label: <cuda> from the nvcc that will compile
# (gpu_tuned_nvcc_compact, needs CUDA_HOME), the UTC stamp from gpu_tuned_allocate_date_label
# (GPU_TUNED_LABEL=<stamp> gives it), assembled by gpu_tuned_local_version_dated. [dir] and
# [remote] are passed on and not used. Fails loudly at any step.
gpu_tuned_build_local_version() {
    local variant="${1:-}" dir="${2:-.}" remote="${3:-origin}" cuda label
    cuda="$(gpu_tuned_nvcc_compact)" || return 1
    label="$(gpu_tuned_allocate_date_label "${dir}" "${remote}")" || return 1
    gpu_tuned_local_version_dated "${variant}" "${cuda}" "${label%%.*}" "$(gpu_tuned_label_seq "${label}")"
}

# gpu_tuned_jobs -- the default parallel job count for a build: the largest prime not above
# nproc-2, so the desktop session and other builds keep a couple of cores and a memory-heavy nvcc
# fan-out is not at the very maximum (20 cores -> 17, 12 -> 7, 8 -> 5, 4 -> 2, 3 or fewer -> 1).
# The prime is a house preference, not a technical requirement. Callers keep their own override:
#   JOBS="${MAX_JOBS:-$(gpu_tuned_jobs)}". GPU_TUNED_NPROC replaces nproc (for tests).
# Python since 2026-12-12: tuned_common.shell_commands (jobs; nproc counted as GNU nproc does); the text above is its specification.
gpu_tuned_jobs() {
    # Passed on the call so an unexported GPU_TUNED_NPROC still counts, as it did in bash. OMP_* stay as the
    # environment gives them: nproc(1) read only exported values, so that is parity.
    GPU_TUNED_NPROC="${GPU_TUNED_NPROC:-}" _gpu_tuned_py jobs
}

# gpu_tuned_ninja_timing <ninja-log> <offset-bytes> <out-tsv> [<strip-prefix>] -- per-target build
# timings from ninja's own log, for builds that run CMake+Ninja (pytorch, vllm, flash-attention...).
# Take the log's size (wc -c) BEFORE the build and pass it as <offset-bytes>: ninja appends to the
# log across runs, so only the lines after the offset belong to this build. Writes one line per
# target built in this run to <out-tsv>, in the same shape tuned/build.sh in zbrad/nccl writes:
#   <seconds>\t<kind>\t<target>\t0       kind = nvcc (.cu.o), cxx (.cc/.cpp/.c .o), link (.so/.a), other
# and prints "Timing: <n> units, wall <s>s, summed unit time <s>s" plus the 10 slowest. Ninja records
# a target once per run, so a target rebuilt twice in one run cannot occur; "wall" is the span from
# the first start to the last end in the log. Fails (and writes nothing) if the log is missing, is
# shorter than the offset, or holds no new targets (a no-op build): say so, never report zeros.
gpu_tuned_ninja_timing() {
    local log="${1:-}" offset="${2:-}" out="${3:-}" strip="${4:-}" size
    if [[ -z "${log}" || -z "${out}" || ! "${offset}" =~ ^[0-9]+$ ]]; then
        echo "ERROR: gpu_tuned_ninja_timing: usage: <ninja-log> <offset-bytes> <out-tsv> [<strip-prefix>]" >&2
        return 1
    fi
    [[ -f "${log}" ]] || { echo "ERROR: gpu_tuned_ninja_timing: no ninja log at ${log}" >&2; return 1; }
    size="$(wc -c < "${log}")"
    if [[ "${size}" -lt "${offset}" ]]; then
        echo "ERROR: gpu_tuned_ninja_timing: ${log} is smaller (${size}) than the recorded offset (${offset}); it was replaced during the build." >&2
        return 1
    fi
    tail -c +"$((offset + 1))" "${log}" | awk -F'\t' -v strip="${strip}" '
        /^#/ || NF < 4 { next }
        {
            s = $1 + 0; e = $2 + 0; name = $4
            if (strip != "" && index(name, strip) == 1) name = substr(name, length(strip) + 1)
            kind = "other"
            if (name ~ /\.cu\.o$/) kind = "nvcc"
            else if (name ~ /\.(cc|cpp|cxx|c)\.o$/) kind = "cxx"
            else if (name ~ /\.(so|a)(\.[0-9.]+)?$/) kind = "link"
            printf "%.1f\t%s\t%s\t0\n", (e - s) / 1000, kind, name
        }' > "${out}.tmp"
    if [[ ! -s "${out}.tmp" ]]; then
        rm -f "${out}.tmp"
        echo "ERROR: gpu_tuned_ninja_timing: no targets were built after offset ${offset} in ${log} (a no-op build, or the wrong log)." >&2
        return 1
    fi
    mv "${out}.tmp" "${out}"
    tail -c +"$((offset + 1))" "${log}" | awk -F'\t' '
        /^#/ || NF < 4 { next }
        { n++; sum += ($2 - $1) / 1000; if (min == "" || $1 < min) min = $1; if ($2 > max) max = $2 }
        END { printf "Timing: %d units, wall %.0fs, summed unit time %.0fs\n", n, (max - min) / 1000, sum }'
    echo "Slowest units:"
    sort -t$'\t' -k1,1 -rn "${out}" | head -10 | awk -F'\t' '{ printf "  %7.1fs  %-6s %s\n", $1, $2, $3 }'
}

# ---- unique shared-object identities -------------------------------------------------
#
# Why: the dynamic linker matches a needed library by its SONAME. A tuned package that ships
# libggml.so.0 shares that identity with a stock llama.cpp, so (verified with toy libraries in
# tests/test_common.sh) a stock binary can silently bind OUR library depending on directory
# order, our binary can bind THEIRS when LD_LIBRARY_PATH points there (RUNPATH loses to it), and
# installing both into one directory makes the second overwrite the first. A renamed file with a
# renamed SONAME and rewritten DT_NEEDED is immune to all three. patchelf does it at package time;
# no upstream-tracked build file changes.

# The mark inserted before ".so". One constant, so changing the convention is one edit.
GPU_TUNED_SO_MARK="-tuned"

# gpu_tuned_tuned_so_name <so-file-name> [mark] -- prints the tuned form of a shared-object file name:
# libggml.so.0.23.0 -> libggml-tuned.so.0.23.0, libllama-server-impl.so -> libllama-server-impl-tuned.so.
# [mark] is the text inserted before ".so" and defaults to GPU_TUNED_SO_MARK ("-tuned", the generic form of
# decisions/2026-10-15, superseded for shared objects by decisions/2026-10-17: pass the mark from
# gpu_tuned_so_mark_for, "-<variant>-<toolkit>" with device code, "-<toolkit>" without). Idempotent (a name that
# already ends in the mark is unchanged); a name carrying the legacy generic mark has it REPLACED, never stacked
# (librmm-tuned.so + -cu133 -> librmm-cu133.so). Fails on a name that is not lib*.so[.N...].
gpu_tuned_tuned_so_name() {
    local n="${1:-}" mark="${2:-${GPU_TUNED_SO_MARK}}" base ver
    if [[ ! "${n}" =~ ^(lib.+)\.so((\.[0-9]+)*)$ ]]; then
        echo "ERROR: gpu_tuned_tuned_so_name: '${n}' is not a lib*.so[.N...] name." >&2
        return 1
    fi
    base="${BASH_REMATCH[1]}"; ver="${BASH_REMATCH[2]}"
    if [[ "${base}" == *"${mark}" ]]; then
        printf '%s\n' "${n}"
        return 0
    fi
    if [[ "${mark}" != "${GPU_TUNED_SO_MARK}" && "${base}" == *"${GPU_TUNED_SO_MARK}" ]]; then
        base="${base%"${GPU_TUNED_SO_MARK}"}"
    fi
    printf '%s\n' "${base}${mark}.so${ver}"
}

# gpu_tuned_so_has_device_code <elf> -- classify a shared object by what it CONTAINS, never by its NEEDED list or
# its name: rc 0 if cuobjdump lists device code (a cubin or PTX), rc 1 if it reports "does not contain device
# code", rc 2 (with a message) if it cannot tell (no such file, no cuobjdump, not an ELF). cuobjdump is
# ${CUDA_HOME}/bin/cuobjdump when CUDA_HOME is set, else the one on PATH. A check that cannot run is a failure
# for the callers, not a "no".
# Python since 2026-12-12: tuned_common.shell_commands (so-has-device-code, on SonameGate); the text above is its specification.
gpu_tuned_so_has_device_code() {
    _gpu_tuned_py so-has-device-code "${CUDA_HOME:-}" "${1:-}"
}

# gpu_tuned_verify_jit_cache <arch> <display-prefix> <dir>... -- the jit-cache gate of flashinfer's tuned/full_test.sh
# (2026-12-13, phase 3 E4): every shared object found under the <dir>s ("find -name '*.so'", in sort's order; a
# missing <dir> is skipped) that has device code is single-arch <arch> (gpu_tuned_verify_arch, its OK line dropped)
# and embeds no PTX (cuobjdump --list-ptx; a cuobjdump that fails is a failure, H4); a module with no device code is
# counted as host-only. Then the toolkit libraries of the last module with device code resolve under CUDA_HOME
# (gpu_tuned_verify_toolkit_libs). File names in the "  FAIL:" lines drop "<display-prefix>/". Prints one
# "  FAIL: ..." line per failure, the "  checked N jit-cache shared objects ..." summary and the toolkit line on
# stdout, the checks' own ERROR lines on stderr; rc 1 on any failure, or when no shared object is found.
# Python since 2026-12-13 (phase 3 E4): tuned_common.shell_commands (verify-jit-cache, on JitCacheGate); the text above
# is its specification. One Python start for the whole tree, where the bash loop made two bridge calls per file; a
# module cuobjdump cannot classify is now a "  FAIL: cannot tell whether <file> has device code" line (the loop
# counted it as host-only and passed).
gpu_tuned_verify_jit_cache() {
    _gpu_tuned_py verify-jit-cache "${CUDA_HOME:-}" "${GPU_TUNED_TOOLKIT_LIB_DIR:-}" "$@"
}

# gpu_tuned_so_mark_for <elf> <variant> <toolkit> -- prints the mark a shared object must carry (docs/ARCHITECTURE.md
# F1): "-<variant>-<toolkit>" if it has device code OR if it NEEDs a library already named "-<variant>-<toolkit>"
# (the variant is transitive: a wrapper bound to one variant's library is bound to that variant, decided
# 2026-10-17), else "-<toolkit>". <variant> is e.g. gb10, <toolkit> e.g. cu133. A NEEDED name is judged by its
# final form, so for a stage that is not renamed yet use gpu_tuned_axes_manifest, which resolves the dependencies
# within the manifest. rc 1 on a bad argument or when it cannot be classified.
# Python since 2026-12-12: tuned_common.shell_commands (so-mark-for, on SonameGate); the text above is its specification.
gpu_tuned_so_mark_for() {
    _gpu_tuned_py so-mark-for "${CUDA_HOME:-}" "${1:-}" "${2:-}" "${3:-}"
}

# gpu_tuned_axes_manifest <stage-dir> <variant> <toolkit> <out-manifest> <name>... -- write a rename manifest for
# gpu_tuned_rename_sonames / gpu_tuned_rename_package, one "<name> <mark>" line per <name>, the mark chosen from the
# file's contents by the F1 rule (device code, or a dependency on a variant library, takes the variant; see
# gpu_tuned_so_mark_for). Dependencies are resolved ACROSS the manifest: a library that still NEEDs an unrenamed
# manifest name whose own mark carries the variant takes the variant too, repeated until nothing changes. A name
# already renamed by an earlier run is classified from its renamed file, so running it again writes the same
# manifest. Fails if a name is in neither form or cannot be classified.
# Python since 2026-12-13 (phase 3 E2): tuned_common.shell_commands (axes-manifest, on SonameGate.axes_manifest); the
# text above is its specification. One Python start where bash made one so-mark-for call per name; an out-manifest
# that cannot be written is now an ERROR line naming it (bash's own redirection message before).
gpu_tuned_axes_manifest() {
    _gpu_tuned_py axes-manifest "${CUDA_HOME:-}" "${GPU_TUNED_SO_MARK}" "$@"
}

# gpu_tuned_verify_so_axes <stage-dir> <variant> <toolkit> <system-manifest|-> [keep-regex] -- the F1 gate: every
# shared object in <stage-dir> that is not a recorded system library or kept on purpose carries exactly the mark its
# CONTENTS require, in its file name and in its SONAME: "-<variant>-<toolkit>" with device code or when it NEEDs a
# library carrying the variant, "-<toolkit>" otherwise (and then it must not carry the variant). Prints every violation, returns 1 if any, and
# also when a library cannot be classified (a check that cannot run is a failure).
# Python since 2026-12-12: tuned_common.shell_commands (verify-so-axes, on SonameGate); the text above is its specification.
gpu_tuned_verify_so_axes() {
    # The stage's files are globbed here, so they come in the order bash sorts them (the locale's).
    _gpu_tuned_py verify-so-axes "${CUDA_HOME:-}" "${1:-}" "${2:-}" "${3:-}" "${4:--}" "${5:-}" "${1:-}"/*
}

# gpu_tuned_rename_sonames <stage-dir> <manifest> [keep-regex] -- give the shared objects that
# THIS build produced a unique identity. <manifest> lists, one per line, the file names in
# <stage-dir> that are our own build output (select by provenance, never by name pattern: a
# pattern misses whatever upstream adds next), each optionally followed by the mark it takes
# ("libraft.so -cu133"; gpu_tuned_axes_manifest writes such lines, chosen by the library's contents) and
# defaulting to GPU_TUNED_SO_MARK. Each is renamed to its tuned name and gets a tuned SONAME with the
# same mark; then the DT_NEEDED of every ELF in <stage-dir> that names a renamed file is
# rewritten, executables included. Names matching [keep-regex] are left alone (for builds that
# load backends by filename; none today). Files not in the manifest (bundled system libraries
# such as libnccl) are never touched. Idempotent. Run after RUNPATH is set; re-check any
# build-info stamp (gpu_tuned_verify_build_info) afterwards, patchelf rewrites the files.
# Prints "old -> new" per rename.
gpu_tuned_rename_sonames() {
    local stage="${1:-}" manifest="${2:-}" keep="${3:-}" name mark new f soname d
    declare -A map=() marks=()
    if [ ! -d "${stage}" ] || [ ! -f "${manifest}" ]; then
        echo "ERROR: gpu_tuned_rename_sonames: need a stage directory and a manifest file." >&2
        return 1
    fi
    command -v patchelf >/dev/null 2>&1 || { echo "ERROR: gpu_tuned_rename_sonames: patchelf is not installed." >&2; return 1; }
    while read -r name mark; do
        [ -n "${name}" ] || continue
        if [ -n "${keep}" ] && [[ "${name}" =~ ${keep} ]]; then continue; fi
        new="$(gpu_tuned_tuned_so_name "${name}" "${mark}")" || return 1
        if [ ! -f "${stage}/${name}" ] && [ ! -f "${stage}/${new}" ]; then
            echo "ERROR: gpu_tuned_rename_sonames: '${name}' is in the manifest but not in ${stage}." >&2
            return 1
        fi
        map["${name}"]="${new}"
        marks["${name}"]="${mark}"
    done < "${manifest}"
    # pass 1: rename the files and give each a tuned SONAME
    for name in "${!map[@]}"; do
        new="${map[${name}]}"
        if [ "${name}" != "${new}" ] && [ -e "${stage}/${name}" ]; then
            if [ -e "${stage}/${new}" ]; then
                echo "ERROR: gpu_tuned_rename_sonames: ${new} already exists in ${stage}, so ${name} cannot be renamed to it." >&2
                return 1
            fi
            mv "${stage}/${name}" "${stage}/${new}"
            echo "${name} -> ${new}"
        fi                                                  # else: already renamed by an earlier run
        soname="$(patchelf --print-soname "${stage}/${new}" 2>/dev/null || true)"
        if [ -n "${soname}" ]; then
            if [ -n "${keep}" ] && [[ "${soname}" =~ ${keep} ]]; then continue; fi
            patchelf --set-soname "$(gpu_tuned_tuned_so_name "${soname}" "${marks[${name}]}")" "${stage}/${new}"
        fi
    done
    # pass 2: rewrite DT_NEEDED in every ELF in the stage
    for f in "${stage}"/*; do
        [ -f "${f}" ] && [ ! -L "${f}" ] || continue
        patchelf --print-needed "${f}" >/dev/null 2>&1 || continue
        while IFS= read -r d; do
            [ -n "${d}" ] || continue
            if [ -n "${map[${d}]:-}" ] && [ "${map[${d}]}" != "${d}" ]; then
                patchelf --replace-needed "${d}" "${map[${d}]}" "${f}"
            fi
        done < <(patchelf --print-needed "${f}" 2>/dev/null)
    done
}

# gpu_tuned_so_names_cmake <out-file> -- write the CMake include that gives the shared libraries of
# a build unique identities AT BUILD TIME (OUTPUT_NAME <name><mark>, so the file name, the SONAME, every
# DT_NEEDED and the generated CMake export files all carry it), without editing any upstream source. Pass it
# to CMake as
#   -DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=<out-file> "-DTUNED_SO_TARGETS=<target;target...>"
# TUNED_SO_TARGETS names the CMake targets to mark with TUNED_SO_MARK (default GPU_TUNED_SO_MARK, the generic
# "-tuned"). For the axis names of docs/ARCHITECTURE.md F1 pass the targets WITHOUT device code there with
# "-DTUNED_SO_MARK=-<toolkit>" and the targets WITH device code in TUNED_SO_DEVICE_TARGETS with
# "-DTUNED_SO_DEVICE_MARK=-<variant>-<toolkit>" (which list a target belongs in is decided by the caller from what
# the library contains; gpu_tuned_verify_so_axes proves it afterwards). Targets that are absent, imported or not
# shared libraries are skipped; one already ending in its mark is left alone. The marking runs deferred at the end
# of the top-level directory, after fetched dependencies exist and before generation. Writes the same bytes every time.
gpu_tuned_so_names_cmake() {
    local out="${1:-}"
    [ -n "${out}" ] || { echo "ERROR: gpu_tuned_so_names_cmake: need an output file." >&2; return 1; }
    cat > "${out}" <<CMAKE
# Generated by gpu_tuned_so_names_cmake (tuned-common). Do not edit.
function(tuned_mark_targets targets mark)
  foreach(tgt IN LISTS targets)
    if(NOT TARGET \${tgt})
      continue()
    endif()
    get_target_property(_type \${tgt} TYPE)
    get_target_property(_imported \${tgt} IMPORTED)
    if(_imported OR NOT _type STREQUAL "SHARED_LIBRARY")
      continue()
    endif()
    get_target_property(_out \${tgt} OUTPUT_NAME)
    if(NOT _out)
      set(_out \${tgt})
    endif()
    if(NOT _out MATCHES "\${mark}\$")
      set_target_properties(\${tgt} PROPERTIES OUTPUT_NAME "\${_out}\${mark}")
    endif()
    message(STATUS "tuned: \${tgt} -> lib\${_out}\${mark}.so")
  endforeach()
endfunction()
function(tuned_mark_shared_libraries)
  if(NOT DEFINED TUNED_SO_MARK)
    set(TUNED_SO_MARK "${GPU_TUNED_SO_MARK}")
  endif()
  if(NOT DEFINED TUNED_SO_DEVICE_MARK)
    set(TUNED_SO_DEVICE_MARK "${GPU_TUNED_SO_MARK}")
  endif()
  tuned_mark_targets("\${TUNED_SO_TARGETS}" "\${TUNED_SO_MARK}")
  tuned_mark_targets("\${TUNED_SO_DEVICE_TARGETS}" "\${TUNED_SO_DEVICE_MARK}")
endfunction()
cmake_language(DEFER DIRECTORY "\${CMAKE_SOURCE_DIR}" CALL tuned_mark_shared_libraries)
CMAKE
}

# gpu_tuned_cmake_ignore_pip_prefixes -- print (no newline) the semicolon list of user-site pip prefixes
# a build must not search: ~/.local/lib/python*/site-packages (and the active build venv's) itself and every package directory
# under it that ships CMake config (lib*/cmake or share/cmake). Pass it as
#   -DCMAKE_IGNORE_PREFIX_PATH=<list>
# Why: pip wheels such as librmm install complete CMake packages (nvtx3, rmm, rapids_logger ...), and
# CMake finds them through the site-packages directories. A dependency found there is not fetched, so
# it is not installed with our package either: the tarball's rmm-dependencies.cmake then asks for
# nvtx3 that the package does not contain, and the build also silently depends on whatever stock
# wheel happens to be installed. Prints nothing when there is no user or venv site-packages.
# Python since 2026-12-12: tuned_common.shell_commands (cmake-ignore-pip-prefixes, on CMakeCache.ignored_pip_prefixes),
# globbing as bash did (locale collation order, hidden names skipped, a file or broken link named cmake counting); the
# text above is its specification.
gpu_tuned_cmake_ignore_pip_prefixes() {
    _gpu_tuned_py cmake-ignore-pip-prefixes "${HOME:-}" "${VIRTUAL_ENV:-}"
}

# gpu_tuned_warn_pip_cmake_packages -- warn loudly (stderr) when user-site pip wheels ship CMake
# packages (the ones gpu_tuned_cmake_ignore_pip_prefixes tells CMake to ignore), naming each wheel and
# printing the pip command that removes them. The build is safe either way (they are ignored); the
# warning is that a stock wheel is installed that could shadow our libraries at run time and that
# nothing built here is tested against. Only wheels whose names clash with what this fleet ships are
# named (GPU_TUNED_CONFLICT_WHEEL_RE, default librmm, rapids_logger, libkvikio, libraft, libcuvs);
# unrelated CMake-shipping wheels such as torch are never suggested for removal. Always returns 0; prints nothing when there are none.
# Python since 2026-12-13: tuned_common.shell_commands (warn-pip-cmake-packages, on CMakeCache.clashing_wheels and
# clash_warning); the text above is its specification. The package name is matched literally in RECORD (grep took it as
# a basic regular expression).
gpu_tuned_warn_pip_cmake_packages() {
    _gpu_tuned_py warn-pip-cmake-packages "${HOME:-}" "${VIRTUAL_ENV:-}" "${GPU_TUNED_CONFLICT_WHEEL_RE:-}"
}

# gpu_tuned_verify_no_pip_cmake_deps <CMakeCache.txt> -- fail (rc 1, names each entry) if any *_DIR or
# *_ROOT entry of a build's CMake cache points into a user-site pip prefix (see
# gpu_tuned_cmake_ignore_pip_prefixes). The ignore list should make that impossible, so this is the
# check that it did: a dependency (nvtx3, rmm ...) resolved from a stock wheel is not fetched, so it is
# missing from the package built from this tree. Run it after configure; a stale cache from before the
# ignore list is caught too (the entry must be unset with -U<var>).
# Python since 2026-12-12: tuned_common.shell_commands (verify-no-pip-cmake-deps, on CMakeCache.pip_entries, which also
# took over gpu_tuned__nvtx3_from_pip); the text above is its specification. It computes the prefixes itself
# (CMakeCache.ignored_pip_prefixes, as gpu_tuned_cmake_ignore_pip_prefixes prints them), in the same process. SWIG_DIR is the data directory of the
# code generator (the build venv's swig wheel): nothing from it is linked or shipped, so it is not a dependency.
gpu_tuned_verify_no_pip_cmake_deps() {
    _gpu_tuned_py verify-no-pip-cmake-deps "${1:-}" "${HOME:-}" "${VIRTUAL_ENV:-}"
}

# gpu_tuned_verify_consumer_configure <package-dir> <cmake-package>... -- prove the package is usable by a
# consumer: configure a minimal CMake project that does find_package(<name> REQUIRED CONFIG) for each
# name against ONLY <package-dir> (CMAKE_PREFIX_PATH), with the user-site pip prefixes ignored, then
# require that nvtx3_DIR, rmm_DIR and rapids_logger_DIR (those the consumer resolved) point inside
# <package-dir> and that nvtx3_DIR is set. This is the failure a consumer such as zbrad/faiss hits when
# a package leaves a dependency out: its CMake files ask for it and nothing in the package answers.
# Needs cmake; the CUDA toolkit must be findable (find_dependency(CUDAToolkit)). rc 1 and the CMake
# output on failure.
# Python since 2026-12-14: tuned_common.shell_commands (verify-consumer-configure, on CMakeCache.consumer_configure);
# the text above is its specification.
gpu_tuned_verify_consumer_configure() {
    _gpu_tuned_py verify-consumer-configure "${HOME:-}" "${VIRTUAL_ENV:-}" "$@"
}

# gpu_tuned_rename_package <stage-dir> <ours-manifest> <system-manifest|-> <keep-regex> <assume-present-regex> [<ref-dir>...]
# -- the whole package-time rename in one call: gpu_tuned_rename_sonames, then every file under
# each <ref-dir> (CMake import files, pkg-config; typically <stage>/lib/cmake and <stage>/lib/pkgconfig,
# directories that do not exist are skipped) is rewritten so that each renamed manifest name is
# replaced by its tuned name, then it fails if any ref file still names a stock (renamed) name, then
# gpu_tuned_verify_unique_sonames. Idempotent. Prints "old -> new" per rename, indented. The caller
# keeps what is specific to it: building the manifests, and re-checking its build-info stamp
# afterwards (patchelf rewrote the files). A manifest name matching <keep-regex> is left alone.
# Limit: only file names are rewritten (libfoo.so, -l:libfoo.so); a bare pkg-config `-lfoo` names no
# file and is NOT repointed, so a package that ships such a reference needs it fixed by hand.
gpu_tuned_rename_package() {
    local stage="${1:-}" ours="${2:-}" sysman="${3:--}" keep="${4:-}" assume="${5:-}" name mark new d f bad=0
    shift $(( $# < 5 ? $# : 5 ))
    gpu_tuned_rename_sonames "${stage}" "${ours}" "${keep}" | sed 's/^/  /'
    [ "${PIPESTATUS[0]}" -eq 0 ] || return 1
    declare -A seen_marks=()
    while read -r name mark; do
        [ -n "${name}" ] || continue
        if [ -n "${keep}" ] && [[ "${name}" =~ ${keep} ]]; then continue; fi
        seen_marks["${mark:-${GPU_TUNED_SO_MARK}}"]=1
        new="$(gpu_tuned_tuned_so_name "${name}" "${mark}")" || return 1
        [ "${name}" != "${new}" ] || continue
        for d in "$@"; do
            [ -d "${d}" ] || continue
            # the old name as a whole word: not preceded or followed by a name character
            grep -rlE "(^|[^A-Za-z0-9_-])${name//./\\.}([^A-Za-z0-9._-]|\$)" "${d}" 2>/dev/null | while IFS= read -r f; do
                sed -i -E "s#(^|[^A-Za-z0-9_-])${name//./\\.}([^A-Za-z0-9._-]|\$)#\\1${new}\\2#g" "${f}"
            done || true
            if grep -rqE "(^|[^A-Za-z0-9_-])${name//./\\.}([^A-Za-z0-9._-]|\$)" "${d}" 2>/dev/null; then
                echo "VIOLATION: files under ${d} still name the stock ${name}." >&2; bad=1
            fi
        done
    done < "${ours}"
    [ "${bad}" -eq 0 ] || return 1
    # the gate accepts exactly the marks this manifest used (an empty manifest falls back to the generic mark)
    local markre="" m
    for m in "${!seen_marks[@]}"; do
        markre+="${markre:+|}$(printf '%s' "${m}" | sed 's/[][\\.*^$+?(){}|]/\\&/g')"
    done
    gpu_tuned_verify_unique_sonames "${stage}" "${sysman}" "${keep}" "${assume}" "${markre}"
}

# gpu_tuned_verify_unique_sonames <stage-dir> <system-manifest|-> [keep-regex] [assume-present-regex]
# -- the gate; it FAILS CLOSED. Every shared object in <stage-dir> must be exactly one of:
# tuned (file name and SONAME carry the mark), kept (matches [keep-regex]), or a bundled system
# library recorded in <system-manifest> (one name per line; "-" for none). Anything else would
# ship under a shared identity, so a library upstream adds later breaks the package build instead
# of slipping through. It also checks closure: every DT_NEEDED of every ELF must be a file in the
# stage or match [assume-present-regex] (glibc, the driver, the CUDA toolkit...), and a needed name
# carrying the mark must exist in the stage. Prints every violation, returns 1 if any.
# Python since 2026-12-12: tuned_common.shell_commands (verify-unique-sonames, on SonameGate); the text above is its specification.
gpu_tuned_verify_unique_sonames() {
    # The stage's files are globbed here, so they come in the order bash sorts them (the locale's).
    _gpu_tuned_py verify-unique-sonames "${1:-}" "${2:--}" "${3:-}" "${4:-}" "${5:-${GPU_TUNED_SO_MARK_RE:-}}" \
        "${GPU_TUNED_SO_MARK}" "${1:-}"/*
}

# --- Loud failures ---------------------------------------------------------
# Every consumer script runs under `set -euo pipefail`, where a failing
# command -- notably a no-match grep inside a $(...) assignment -- aborts the
# script with NO output at all. That has bitten this fleet repeatedly
# (release.sh's tuning-label grep, audit_pinned/audit_stray, venv checks).
# Sourcing this file installs an ERR trap so an abort always says which
# command failed, where, and from what call stack. Quiet by design when
# errexit is not active (a `set +e` region, or a command whose failure the
# caller handles with `||`/`if`, never fires an ERR trap in the first
# place). Opt out with GPU_TUNED_NO_ERR_TRAP=1; an ERR trap the script
# already installed itself is left alone.
gpu_tuned_on_err() {
    local rc="$1" cmd="$2" i
    [[ $- == *e* ]] || return 0
    {
        echo "[tuned] ERROR: command failed (exit ${rc}): ${cmd}"
        for (( i = 1; i < ${#BASH_SOURCE[@]}; i++ )); do
            echo "[tuned]   at ${BASH_SOURCE[i]}:${BASH_LINENO[i-1]} (${FUNCNAME[i]:-main})"
        done
    } >&2
}

# --- Helpers moved here from the consumers' env.sh files (docs/ARCHITECTURE.md A7: no gpu_tuned_* function is
# defined outside this file). Bodies are unchanged from the copies that were in raft/cuvs (cache) and faiss (pin, cccl).
# gpu_tuned_assert_cmake_cache_consistent reads CUDA_HOME and GPU_TUNED_REPO_ROOT (set by the consumer's env.sh);
# the source tree it expects is "${GPU_TUNED_REPO_ROOT}/cpp" unless GPU_TUNED_CMAKE_SOURCE_DIR names another.

# gpu_tuned_assert_cmake_cache_consistent <cmake-build-dir>: fail if an existing CMake cache was
# configured for another toolkit or another source tree (it would silently keep them).
# Python since 2026-12-12: tuned_common.shell_commands (assert-cmake-cache-consistent, on CMakeCache.inconsistency); the
# text above is its specification. CUDA_HOME and the source tree go as arguments (they may not be exported).
gpu_tuned_assert_cmake_cache_consistent() {
    _gpu_tuned_py assert-cmake-cache-consistent "${1:-}" "${CUDA_HOME:-}" \
        "${GPU_TUNED_CMAKE_SOURCE_DIR:-${GPU_TUNED_REPO_ROOT:-}/cpp}"
}

# gpu_tuned_verify_pin_honored <package-name> <pinned-dir> <actual-dir>
# Confirms CMake actually used the exact directory we explicitly pinned
# via -D<Package>_DIR=..., rather than silently overriding it and falling
# back to its own broader search. This is a STRONGER, more direct check
# than gpu_tuned_verify_cccl_toolkit_match below: CMake's find_package
# silently discards an explicit _DIR hint that fails a version constraint
# (e.g. PACKAGE_FIND_VERSION) and searches elsewhere instead, with no
# error of its own -- confirmed empirically: an explicit CUB_DIR pin at
# CUDA_HOME=13.2 (bundled CCCL 3.2.0, below the 3.3.3 minimum this build
# needed) was silently ignored, and the ONLY visible symptom was the
# final resolved path being different -- no CMake warning or error
# flagged the override itself. Waiting to see whether the resulting
# version happens to still satisfy a loose min-major/warn-on-minor check
# (gpu_tuned_verify_cccl_toolkit_match) is not good enough: a rejected
# pin means our intent was silently discarded, which is exactly the class
# of surprising, silent drift this whole tuned-builds convention exists
# to eliminate -- so this is unconditionally fatal, not a warning,
# regardless of what the fallback happened to land on.
# Python since 2026-12-12: tuned_common.shell_commands (verify-pin-honored, on CMakeCache.pin_override); the text above is its
# specification, with one change (user, 2026-12-12): a pinned path that does not exist fails, where bash's readlink -f
# comparison let two paths under missing directories compare equal.
gpu_tuned_verify_pin_honored() {
    _gpu_tuned_py verify-pin-honored "${1:-}" "${2:-}" "${3:-}"
}

# gpu_tuned_verify_cccl_toolkit_match <resolved-dir> <package-name>
#                                     <expected-cuda-ver>
# Extracts a CUDA major.minor embedded in a resolved CMake package
# directory's path (e.g. .../cuda-13.2/... or .../CUDA/v13.3/...) and
# compares it against the toolkit this build is actually using
# (CUDA_HOME's own version). Real gap this closes: CMake's
# find_package(CUB/Thrust/libcudacxx/CCCL CONFIG) -- triggered by
# cuvs-dependencies.cmake's find_dependency(CCCL) chain -- searches
# broadly and can resolve to a DIFFERENT installed CUDA toolkit than the
# one nvcc itself is using. Confirmed empirically: WSL's default
# Windows-PATH interop exposes side-by-side Windows CUDA installs
# (multiple versions), and one of them won this search ahead of the
# Linux toolkit's own bundled copy, even though CUDA_HOME/PATH correctly
# steered nvcc itself to the intended toolkit.
#
# MAJOR mismatch is always fatal (real ABI break risk, same philosophy
# as gpu_tuned_verify_cuda_compat). MINOR mismatch warns by default
# (CCCL is largely header-only and version-tolerant within a major
# series) -- set GPU_TUNED_STRICT_TOOLKIT_MATCH=1 to make ANY
# difference (including minor) fatal.
# Python since 2026-12-12: tuned_common.shell_commands (verify-cccl-toolkit-match, on CudaCheck); the text above is its specification.
gpu_tuned_verify_cccl_toolkit_match() {
    local dep_dir="$1" pkg_name="$2" expected_cuda_ver="$3"
    _gpu_tuned_py verify-cccl-toolkit-match "${CUDA_HOME:-}" "${GPU_TUNED_STRICT_TOOLKIT_MATCH:-0}" \
        "${dep_dir}" "${pkg_name}" "${expected_cuda_ver}"
}

# --- helpers that three or four consumers had copied (docs/ARCHITECTURE.md A7) -------------------------------

# gpu_tuned_write_sha256_sidecar <tarball> -- write <tarball>.sha256 in sha256sum format (digest, two spaces, the
# file's base name, so `sha256sum -c` works from the tarball's directory) and check it straight away. H1/I3: the
# release attaches it. Prints the sidecar's base name. rc 1 on any failure.
# Python since 2026-12-13: tuned_common.shell_commands (write-sha256-sidecar, on Sha256Sidecar.write); the text above is its specification.
gpu_tuned_write_sha256_sidecar() {
    _gpu_tuned_py write-sha256-sidecar "${1:-}"
}

# gpu_tuned_verify_sha256_sidecar <tarball> -- rc 0 if <tarball>.sha256 exists and matches the tarball; rc 1 with a
# message naming the cause (missing sidecar, mismatch) otherwise. Quiet on success.
# Python since 2026-12-13: tuned_common.shell_commands (verify-sha256-sidecar, on Sha256Sidecar.verify); the text above is its specification.
gpu_tuned_verify_sha256_sidecar() {
    _gpu_tuned_py verify-sha256-sidecar "${1:-}"
}

# gpu_tuned_select_toolkit <data-dir> <variant> -- the toolkit-selection block every tuned env.sh had: the toolkit
# is named (never defaulted or guessed) by CUDA_TAG (cu133) or CUDA_VER (13.3), loaded from <data-dir>/toolkits,
# checked for a tag/version conflict, and verified (gpu_tuned_load_toolkit, gpu_tuned_verify_toolkit). A repo with
# its own variable names sets GPU_TUNED_TOOLKIT_ENV_PREFIX (faiss: FAISS_), which is consulted first
# (FAISS_CUDA_TAG, FAISS_CUDA_VER), then CUDA_TAG / CUDA_VER. Exports what gpu_tuned_load_toolkit does. rc 1 loudly.
gpu_tuned_select_toolkit() {
    local data="${1:-}" variant="${2:-}" pre="${GPU_TUNED_TOOLKIT_ENV_PREFIX:-}" tk="" ver="" tag_var ver_var
    tag_var="${pre}CUDA_TAG"; ver_var="${pre}CUDA_VER"
    tk="${!tag_var:-${CUDA_TAG:-}}"
    ver="${!ver_var:-${CUDA_VER:-}}"
    if [ -z "${tk}" ] && [ -n "${ver}" ]; then tk="cu${ver//./}"; fi          # 13.3 -> cu133
    gpu_tuned_load_toolkit "${data}" "${variant}" "${tk}" || return 1
    if [ -n "${ver}" ] && [ "${ver}" != "${TOOLKIT_CUDA_VER}" ]; then
        echo "[tuned/env] ERROR: CUDA version ${ver} conflicts with toolkit ${CUDA_TAG} (CUDA ${TOOLKIT_CUDA_VER})." >&2
        return 1
    fi
    gpu_tuned_verify_toolkit || return 1
}

# gpu_tuned_stamp_lib_json <elf> <package> <release-tag> [legacy-section] [name=value...] -- stamp a staged shared
# object with the JSON build info the way every native packager does (H7): remove the build-time free-text section
# [legacy-section] (e.g. .faiss_build_info) if one is given, embed .tuned_build_info with the standard fields from the
# environment (GPU_TUNED_VARIANT/HW_LABEL/CUDA_ARCH, CUDA_TAG/CUDA_VER, the toolkit's nvcc version) plus any extra
# name=value fields (deps.*), then verify release, variant and cuda.tag read back. Run after the last rewrite of the
# file (patchelf drops nothing, but re-verify with gpu_tuned_verify_build_info_json after a rename). rc 1 loudly.
# Since 2026-12-13 (phase 3 E1) the embed and the read-back are one Python call (stamp-lib-json), where they were
# three; the argument check, the legacy removal and nvcc stay in bash, so a set -e caller still stops at a missing nvcc.
gpu_tuned_stamp_lib_json() {
    local elf="${1:-}" package="${2:-}" release="${3:-}" legacy="${4:-}" nvcc_full
    shift $(( $# < 4 ? $# : 4 ))
    [ -f "${elf}" ] && [ -n "${package}" ] && [ -n "${release}" ] || { echo "ERROR: gpu_tuned_stamp_lib_json: need <elf> <package> <release-tag> [legacy-section] [name=value...]" >&2; return 1; }
    [ -z "${legacy}" ] || objcopy --remove-section "${legacy}" "${elf}" || return 1
    nvcc_full="$("${CUDA_HOME}/bin/nvcc" --version 2>/dev/null | sed -n 's/.*release [0-9.]*, V\([0-9.]*\).*/\1/p' | head -1)"
    # The field list is LibStamp.lib_fields (python/tuned_common/lib_stamp.py), shared with Python drivers.
    _gpu_tuned_py stamp-lib-json "${GPU_TUNED_UPSTREAM_REF:-}" "${elf}" "${package}" "${release}" "${GPU_TUNED_VARIANT}" \
        "${GPU_TUNED_HW_LABEL}" "${GPU_TUNED_CUDA_ARCH}" "${CUDA_TAG}" "${CUDA_VER}" "${nvcc_full}" "$@"
}

# gpu_tuned_audit_deps <wheel> <log-file> -- the dependency audit of a wheel (H9). Audits the Python packages that
# `pip install <wheel>` pulls in; it does not look at upstream CI, test or UI manifests.
#   1. pip resolves the wheel's Requires-Dist into the exact versions it would install today
#      (`pip install --dry-run --report`, nothing installed) in a throwaway venv.
#   2. pip-audit checks those versions (not the wheel itself, whose local version is not on PyPI)
#      against the PyPI advisory data.
# A vulnerable package that has a fixed version fails: the resolver chose the vulnerable one, so a pin or bound in the
# wheel metadata is keeping it there. A vulnerable package with no fixed version is a warning and does not fail.
# An advisory can be accepted in tuned/audit_allow.txt ("<advisory id>  <reason>", spaces or tabs between, reason required); each accepted id is
# printed. A check that cannot run (no network, resolver or pip-audit failure) is a failure (H4), not a skip. The report
# goes to stdout and <log-file>; rc 0 only when the log ends with the verdict "no vulnerable package has a fix available".
# GPU_TUNED_AUDIT_ALLOW_FILE overrides the allow-file path (the tests use it); GPU_TUNED_PIP_AUDIT_VERSION the pin.
# Extra arguments after <log-file> go to the resolving `pip install` (e.g. `--find-links <dist-dir> --extra-index-url <url>`
# for a wheel whose dependencies are sibling wheels in a local directory or on another index). A dependency resolved from a
# local file, or one pip-audit cannot find on PyPI (a nightly-index version), cannot be audited: it is listed in the log as
# "not audited (<reason>): name==version", never silently dropped.
GPU_TUNED_PIP_AUDIT_VERSION="${GPU_TUNED_PIP_AUDIT_VERSION:-2.10.1}"

# Python since 2026-12-13: tuned_common.shell_commands (audit-deps, on DependencyAudit); the text above is its
# specification. The usage checks and the allow file's default (beside this file) stay here.
gpu_tuned_audit_deps() {
    local wheel="${1:?usage: gpu_tuned_audit_deps <wheel> <log-file> [pip-args...]}" log="${2:?usage: gpu_tuned_audit_deps <wheel> <log-file> [pip-args...]}"
    local here
    shift 2
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"  # tuned/, where the vendored common.sh sits
    _gpu_tuned_py audit-deps "${GPU_TUNED_PIP_AUDIT_VERSION}" "${GPU_TUNED_AUDIT_ALLOW_FILE:-${here}/audit_allow.txt}" "${wheel}" "${log}" "$@"
}

# gpu_tuned_audit_venv <venv-dir> <log-file> -- audit the Python packages installed in a build or test venv (H14): the
# venv's `pip freeze --all` (pip and setuptools included), checked by pip-audit with the same pin, allow-file and verdict
# as gpu_tuned_audit_deps (H9). H9 covers what a shipped wheel pulls in; this covers what a build ran with. A package with
# a local version (torch==2.11.0+cpu, our own +gb10 wheels) is audited as its public base version, with a note: the
# advisories for that release apply to it, and pip-audit would otherwise skip it. A direct-URL or editable install cannot
# be audited and is listed as "not audited", never dropped. A check that cannot run is a failure (H4). Same rc and log
# contract as H9: rc 0 only when the log ends with "RESULT: no vulnerable package has a fix available".
gpu_tuned_audit_venv() {
    local venv="${1:?usage: gpu_tuned_audit_venv <venv-dir> <log-file>}" log="${2:?usage: gpu_tuned_audit_venv <venv-dir> <log-file>}"
    local here work rc=0
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"  # tuned/, where the vendored common.sh sits
    work="$(mktemp -d)"
    {
        echo "=== dependency audit: packages installed in ${venv} ==="
        echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ); pip-audit ${GPU_TUNED_PIP_AUDIT_VERSION}"
        [[ -x "${venv}/bin/python" ]] || { echo "ERROR: ${venv}/bin/python not found: not a venv." >&2; rc=1; }
        if [[ ${rc} -eq 0 ]]; then
            "${venv}/bin/python" -m pip freeze --all --disable-pip-version-check > "${work}/freeze.txt" 2> "${work}/freeze.err" \
                || { sed 's/^/  /' "${work}/freeze.err" >&2; echo "ERROR: pip freeze failed in ${venv}." >&2; rc=1; }
        fi
        if [[ ${rc} -eq 0 ]]; then
            # Python since 2026-12-12: tuned_common.shell_commands (audit-freeze-reqs, on PipAuditReport); the heredoc it replaced is in git history.
            _gpu_tuned_py audit-freeze-reqs "${work}/freeze.txt" > "${work}/reqs.txt" || rc=1
        fi
        local py
        [[ ${rc} -ne 0 ]] || py="$(_gpu_tuned_py_bin gpu_tuned_audit_venv)" || rc=1
        if [[ ${rc} -eq 0 ]]; then
            "${py}" -m venv "${work}/venv" \
                && "${work}/venv/bin/python" -m pip install --quiet --disable-pip-version-check "pip-audit==${GPU_TUNED_PIP_AUDIT_VERSION}" \
                || { echo "ERROR: could not set up the audit venv (network?)." >&2; rc=1; }
        fi
        if [[ ${rc} -eq 0 ]]; then
            _gpu_tuned_pip_audit_verdict "${work}" "${GPU_TUNED_AUDIT_ALLOW_FILE:-${here}/audit_allow.txt}" || rc=1
        fi
    } 2>&1 | tee "${log}"
    # The block above runs in the pipeline's subshell, so its rc is lost; the RESULT line is the verdict.
    grep -q '^RESULT: no vulnerable package has a fix available$' "${log}" || rc=1
    rm -rf "${work}"
    return "${rc}"
}

# _gpu_tuned_pip_audit_verdict <work-dir> <allow-file> -- run pip-audit (from <work-dir>/venv) on <work-dir>/reqs.txt
# (name==version lines) and print the H9 report: "not audited" lines, "audited N packages", one ACCEPTED/VIOLATION/WARNING
# line per advisory, and the RESULT verdict line. rc 0 only on "RESULT: no vulnerable package has a fix available".
# Shared by gpu_tuned_audit_deps (H9) and gpu_tuned_audit_venv (H14).
_gpu_tuned_pip_audit_verdict() {
    local work="${1:?}" allow="${2:?}"
    "${work}/venv/bin/pip-audit" --no-deps --disable-pip -r "${work}/reqs.txt" --format json \
        > "${work}/audit.json" 2> "${work}/audit.err" || true
    [[ -s "${work}/audit.json" ]] || { sed 's/^/  /' "${work}/audit.err" >&2; echo "ERROR: pip-audit produced no result." >&2; return 1; }
    # Python since 2026-12-12: tuned_common.shell_commands (audit-verdict, on PipAuditReport); the heredoc it replaced is in git history.
    _gpu_tuned_py audit-verdict "${work}/audit.json" "${allow}"
}

# gpu_tuned_install_setuptools -- put the current setuptools release in the active build venv, last (C8). setuptools is a
# critical build component and upstream's requirement files cap it (vllm: <81, torch: <82), so a later `pip install -r`
# can pull it back down; call this after the last other pip install in build.sh. It upgrades to the newest release and
# fails if the result is older than GPU_TUNED_SETUPTOOLS_MIN (84.2, the user's floor of 2026-10-26; it is above the
# releases that fixed the advisories the dependency audit found: GHSA-xmj3-9gf7-h52w in 84.1.0, PYSEC-2026-3447 in 83.0.0).
# Prints the version so the build log records it.
GPU_TUNED_SETUPTOOLS_MIN="${GPU_TUNED_SETUPTOOLS_MIN:-84.2}"

# GPU_TUNED_PYTEST_SPEC -- the one pytest limit for every tuned repo: pytest>=9.2.0 (user, 2026-12-14; it replaced the
# 2026-11-08 cap pytest<9.2). pytest 9.2 (pytest-dev/pytest#14758) broke two pieces of PyTorch's test tooling; the
# pytorch tuned branch carries both fixes (upstream 15e37255f66, and pytorch/pytorch#202406, still open upstream).
# gpu_tuned_pip_install_requirements applies it as a constraint and gpu_tuned_check_pytest verifies the installed pytest.
GPU_TUNED_PYTEST_SPEC="${GPU_TUNED_PYTEST_SPEC:-pytest>=9.2.0}"

gpu_tuned_install_setuptools() {
    local have
    python3 -m pip install --quiet --disable-pip-version-check --upgrade "setuptools>=${GPU_TUNED_SETUPTOOLS_MIN}" \
        || { echo "ERROR: could not install setuptools>=${GPU_TUNED_SETUPTOOLS_MIN} (network? an index without it?)." >&2; return 1; }
    have="$(python3 -c 'import setuptools; print(setuptools.__version__)')" || return 1
    printf '%s\n%s\n' "${GPU_TUNED_SETUPTOOLS_MIN}" "${have}" | sort -V -C \
        || { echo "ERROR: setuptools ${have} is older than the minimum ${GPU_TUNED_SETUPTOOLS_MIN}." >&2; return 1; }
    echo "setuptools ${have} (current release; minimum ${GPU_TUNED_SETUPTOOLS_MIN})"
    gpu_tuned_check_venv_resolution
}

# gpu_tuned_check_venv_resolution -- with a build venv active ($VIRTUAL_ENV set), every tool the venv provides
# (python3, pip, and cmake, ninja, swig when installed in it) must be the one the shell resolves, i.e. the venv's bin comes
# first. A host or another project's venv ahead of it (an inherited PATH, a stale hash) would build with the wrong cmake or
# python while the log looks right. Names each offender and fails (rc 1); with no venv active it does nothing (H11).
# Python since 2026-12-14: tuned_common.shell_commands (check-venv-resolution, on VenvCheck.resolution); the text above
# is its specification. What the shell resolves stays here: `hash -r` (it clears this shell's table) and each tool's
# `command -v`, passed in as <tool>=<path>; with no venv active nothing runs, as before.
gpu_tuned_check_venv_resolution() {
    local tool resolved=()
    [[ -n "${VIRTUAL_ENV:-}" ]] || return 0
    hash -r 2>/dev/null || true
    for tool in python3 pip cmake ninja swig; do
        resolved+=("${tool}=$(command -v "${tool}" || true)")
    done
    _gpu_tuned_py check-venv-resolution "${VIRTUAL_ENV}" "${resolved[@]}"
}

# gpu_tuned_freeze_requirements <requirements-file> -- write <requirements-file minus .txt>.lock from the ACTIVE build venv:
# every installed package as name==version (pip and setuptools left out: pip is the venv's bootstrap and setuptools is set by
# gpu_tuned_install_setuptools to the current release, C8). The lock is what a build that passed was run with; commit it, and
# builds install under it (gpu_tuned_pip_install_requirements), so a dependency does not move between releases unnoticed. It
# is specific to the interpreter and platform that made it, and the header says which (H12).
# Python since 2026-12-14: tuned_common.shell_commands (freeze-requirements, on PipRequirements) writes the lock's text;
# the text above is its specification. The venv check, the redirect into the lock (so it is not opened when no venv is
# active) and the count stay here; the python3 this shell resolves and its pipefail go in as arguments.
gpu_tuned_freeze_requirements() {
    local req="${1:?usage: gpu_tuned_freeze_requirements <requirements-file>}" lock
    lock="${req%.txt}.lock"
    [[ -n "${VIRTUAL_ENV:-}" ]] || { echo "ERROR: gpu_tuned_freeze_requirements: no build venv is active." >&2; return 1; }
    _gpu_tuned_py freeze-requirements "$(command -v python3 2>/dev/null || echo python3)" "${req}" \
        "$( [[ -o pipefail ]] && echo 1 || true)" > "${lock}" || return 1
    echo "locked $(grep -c '==' "${lock}") packages in ${lock}"
}

# gpu_tuned_pip_install_requirements <requirements-file> [pip-args...] -- `pip install -r` the file under its lock
# (<file minus .txt>.lock, as a constraints file) when there is one, so the versions are the locked ones. No lock, or
# GPU_TUNED_UNLOCKED=1 (to regenerate it), installs unconstrained and says so (H12).
#
# Either way it also passes GPU_TUNED_PYTEST_SPEC as a constraint: it caps pytest when the file asks for pytest and installs
# nothing when it does not, so a requirements file may say a bare `pytest` and its lock records the version that resolved.
# A lock whose pytest pin is outside the spec is refused before pip runs, with the way to regenerate it.
# Python since 2026-12-14: tuned_common.shell_commands (pip-install-requirements, on PipRequirements); the text above is
# its specification. pip runs on this shell's streams with its rc returned; the python3 this shell resolves and the
# values go in as arguments. `|| return`, as bash's `|| rc=$?` did, keeps the ERR trap from firing inside the function:
# under `| head` its message would hit the closed pipe and turn pip's rc into 141.
gpu_tuned_pip_install_requirements() {
    local req="${1:?usage: gpu_tuned_pip_install_requirements <requirements-file> [pip-args...]}"
    shift
    _gpu_tuned_py pip-install-requirements "$(command -v python3 2>/dev/null || echo python3)" \
        "${GPU_TUNED_PYTEST_SPEC}" "${GPU_TUNED_UNLOCKED:-}" "${TMPDIR:-/tmp}" "${req}" "$@" || return
}

# gpu_tuned_spec_allows <python> <requirement-spec> <version> -- rc 0 when <version> satisfies <requirement-spec> (e.g.
# "pytest<9.2" and 9.1.0), rc 1 when it does not, rc 2 when the spec cannot be read. Uses the packaging copy that pip
# vendors, so it works in any venv that has pip and supports every specifier pip does; pre-releases count as versions.
gpu_tuned_spec_allows() {
    local py="${1:?usage: gpu_tuned_spec_allows <python> <requirement-spec> <version>}" spec="${2:?usage: gpu_tuned_spec_allows <python> <requirement-spec> <version>}" ver="${3:?usage: gpu_tuned_spec_allows <python> <requirement-spec> <version>}"
    local script
    script="$(_gpu_tuned_py_script spec_check)" || return 2
    # Python since 2026-12-12: tuned_common/spec_check.py, fed on stdin to <python> exactly as the heredoc was.
    "${py}" -W ignore - "${spec}" "${ver}" <"${script}"
}

# gpu_tuned_check_pytest <python> -- the pytest that <python> imports satisfies GPU_TUNED_PYTEST_SPEC. Call it after the
# test dependencies are installed and before any test runs; prints the version so the log records it. No pytest is an error.
# Python since 2026-12-14: tuned_common.shell_commands (check-pytest, on PipRequirements); the text above is its
# specification, and the spec check is still spec_check.py run by <python>.
gpu_tuned_check_pytest() {
    local py="${1:?usage: gpu_tuned_check_pytest <python>}"
    _gpu_tuned_py check-pytest "${py}" "${GPU_TUNED_PYTEST_SPEC}"
}

# gpu_tuned_setup_build_venv <venv-dir> <repo-root> -- the one way a build.sh gets its Python build venv (C9). It honours
# GPU_TUNED_CLEAN_VENV=1 (remove first), creates the venv or, if it exists, refuses one copied from another checkout
# (gpu_tuned_verify_venv), activates it in the calling shell, upgrades pip, and puts the current setuptools in
# (gpu_tuned_install_setuptools), so setuptools is never missing or old for anything the build installs afterwards. A
# build still ends its own pip section with gpu_tuned_install_setuptools (C8): a later `pip install -r` can pull it back down.
# The venv is made by the resolver's Python (_gpu_tuned_py_bin, at least _GPU_TUNED_PY_MIN), and a reused venv whose
# python is older than that is refused before activation.
gpu_tuned_setup_build_venv() {
    local venv_dir="${1:?usage: gpu_tuned_setup_build_venv <venv-dir> <repo-root>}" repo_root="${2:?usage: gpu_tuned_setup_build_venv <venv-dir> <repo-root>}"
    local py
    if [[ "${GPU_TUNED_CLEAN_VENV:-}" == "1" && -d "${venv_dir}" ]]; then
        echo "GPU_TUNED_CLEAN_VENV=1: removing ${venv_dir} for a clean rebuild"
        rm -rf "${venv_dir}"
    fi
    # Resolved after the clean: with the venv on PATH, the python3 before it was the one just removed.
    py="$(_gpu_tuned_py_bin gpu_tuned_setup_build_venv)" || return 1
    if [[ -d "${venv_dir}" ]]; then
        # Reusing the venv is the default: the install is slow. Verify it was not copied from another checkout.
        gpu_tuned_verify_venv "${venv_dir}" "${repo_root}" || return 1
    else
        "${py}" -m venv "${venv_dir}" || return 1
    fi
    # A reused venv made by an older Python is refused, not built on: every python3 below is the venv's.
    _gpu_tuned_py_ok "${venv_dir}/bin/python" || {
        echo "ERROR: gpu_tuned_setup_build_venv: ${venv_dir} runs Python $("${venv_dir}/bin/python" -I -c 'import platform; print(platform.python_version())' 2>/dev/null || echo "(does not run)"), older than ${_GPU_TUNED_PY_MIN}; rerun with GPU_TUNED_CLEAN_VENV=1." >&2
        return 1
    }
    # shellcheck source=/dev/null
    source "${venv_dir}/bin/activate" || return 1
    python3 -m pip install --quiet --disable-pip-version-check --upgrade pip || { echo "ERROR: could not upgrade pip in ${venv_dir}." >&2; return 1; }
    gpu_tuned_install_setuptools
}

# gpu_tuned_check_venv_setuptools <venv-dir> -- the package-time gate (H10): the build venv's setuptools is at least
# GPU_TUNED_SETUPTOOLS_MIN. Reads the venv's own python, not PATH. A reused venv that predates the minimum, or one that
# was never set up by gpu_tuned_setup_build_venv, fails here instead of shipping a wheel built on it.
# Python since 2026-12-14: tuned_common.shell_commands (check-venv-setuptools, on VenvCheck.setuptools_minimum); the
# text above is its specification, and the order is still `sort -V -C`.
gpu_tuned_check_venv_setuptools() {
    local venv_dir="${1:?usage: gpu_tuned_check_venv_setuptools <venv-dir>}"
    _gpu_tuned_py check-venv-setuptools "${venv_dir}" "${GPU_TUNED_SETUPTOOLS_MIN}"
}

if [[ -z "${GPU_TUNED_NO_ERR_TRAP:-}" && -z "$(trap -p ERR)" ]]; then
    set -o errtrace
    trap 'gpu_tuned_on_err "$?" "${BASH_COMMAND}"' ERR
fi
