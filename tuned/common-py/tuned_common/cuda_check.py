"""Checks that a build targets the CUDA architecture, runtime, CCCL and toolkit it
claims.

Port of gpu_tuned_verify_arch, gpu_tuned_verify_cuda_compat,
gpu_tuned_verify_cccl_version, gpu_tuned_verify_cccl_toolkit_match and
gpu_tuned_verify_bundled_cuda_flavor from tuned-common.sh (2026-12-12), with their
messages and streams. The same tools run, found on PATH as bash found them: cuobjdump,
objdump, sort -u (so a multi-arch listing is in the locale's order), readlink -f, dpkg
and dpkg-query.

Each check returns (rc, lines); a line is (on_stdout, text).
"""

from logging import getLogger
from os.path import isdir, isfile
from re import DOTALL, findall, fullmatch, match, search
from shutil import which
from subprocess import DEVNULL, PIPE
from subprocess import run as run_process

logger = getLogger(__name__)

Lines = list[tuple[bool, str]]

_SPACE = r"[ \t\v\f\r]*"  # [[:space:]] within one line, as grep sees it


class CudaCheck:
    """What CUDA a built library or dependency is for, checked before it ships."""

    @staticmethod
    def arch(path: str, expected_arch: str) -> tuple[int, Lines]:
        """The library's cubins are exactly sm_<expected_arch> (dots dropped)."""
        fn = "ERROR: gpu_tuned_verify_arch: "
        if not isfile(path):
            return 1, [(False, f"{fn}no such file: {path}")]
        if which("cuobjdump") is None:
            return 1, [
                (
                    False,
                    f"{fn}cuobjdump not found on PATH (expected under $CUDA_HOME/bin).",
                )
            ]
        # echo "<arch>" | tr -d '.': echo takes an argument of only -n/-e/-E as flags.
        expected = "" if fullmatch(r"-[neE]+", expected_arch) else expected_arch
        expected = expected.replace(".", "")
        listing = CudaCheck._output(["cuobjdump", "--list-elf", path])
        matches = findall(rb"sm_[0-9]+[a-z]?", listing)
        unique = run_process(
            ["sort", "-u"],
            input=b"".join(m + b"\n" for m in matches),
            stdout=PIPE,
            check=False,
        ).stdout
        found = unique.decode("utf-8", "surrogateescape").rstrip("\n")
        if not found:
            return 1, [
                (False, f"{fn}cuobjdump found no embedded cubins in {path} at all.")
            ]
        targets = found.split("\n")
        if len(targets) != 1:
            shown = "".join(f"{target} " for target in targets)
            return 1, [
                (
                    False,
                    f"ERROR: {path} embeds MULTIPLE arch targets ({shown}) -- this is "
                    "supposed to be a single-arch tuned build, not a fat multi-arch "
                    "one.",
                )
            ]
        if found != f"sm_{expected}":
            return 1, [
                (
                    False,
                    f"ERROR: {path} is not built for sm_{expected} (found: {found}).",
                )
            ]
        return 0, [
            (
                True,
                f"OK: {path} confirmed single-arch {found} (matches requested "
                f"sm_{expected})",
            )
        ]

    @staticmethod
    def cuda_compat(path: str, expected: str) -> tuple[int, Lines]:
        """The NEEDED libcudart.so.<major> has the expected CUDA major."""
        fn = "ERROR: gpu_tuned_verify_cuda_compat: "
        if not isfile(path):
            return 1, [(False, f"{fn}no such file: {path}")]
        if which("objdump") is None:
            return 1, [(False, f"{fn}objdump not found on PATH.")]
        listing = CudaCheck._output(["objdump", "-p", path])
        first = search(rb"libcudart\.so\.[0-9]+", listing)
        if first is None:
            return 0, [
                (
                    False,
                    f"WARNING: {path} has no direct libcudart.so.N NEEDED entry -- "
                    "skipping CUDA runtime compat check.",
                )
            ]
        needed = first.group(0).decode()
        found_major = needed.rsplit(".", 1)[1]
        expected_major = expected.split(".", 1)[0]
        if found_major != expected_major:
            return 1, [
                (
                    False,
                    f"ERROR: {path} was linked against CUDA runtime major "
                    f"{found_major} ({needed}), but this build expects CUDA "
                    f"{expected} (major {expected_major}). CUDA's runtime ABI is only "
                    "forward-compatible within the same major version.",
                )
            ]
        return 0, [
            (
                True,
                f"OK: {path} CUDA runtime compat confirmed ({needed}, matches expected "
                f"major {expected_major})",
            )
        ]

    @staticmethod
    def cccl_version(src_dir: str, minimum: str) -> tuple[int, Lines]:
        """The CCCL in <src_dir>/cccl-version.json is at least <minimum>."""
        fn = "gpu_tuned_verify_cccl_version: "
        version_file = f"{src_dir}/cccl-version.json"
        if not isfile(version_file):
            return 0, [
                (
                    False,
                    f"WARNING: {fn}no cccl-version.json found at {version_file} -- "
                    "skipping CCCL version check.",
                )
            ]
        with open(version_file, "rb") as handle:
            text = handle.read().decode("utf-8", "surrogateescape")
        found = [
            CudaCheck._json_number(text, key) for key in ("major", "minor", "patch")
        ]
        if not all(found):
            return 0, [
                (
                    False,
                    f"WARNING: {fn}could not parse major/minor/patch from "
                    f"{version_file} -- skipping CCCL version check.",
                )
            ]
        # IFS='.' read -r major minor patch <<< "<minimum>": the last takes the rest.
        wanted = (minimum.split("\n", 1)[0].split(".", 2) + ["", ""])[:3]
        found_key = "".join(f"{CudaCheck._printf_d(part):05d}" for part in found)
        min_key = "".join(f"{CudaCheck._printf_d(part or '0'):05d}" for part in wanted)
        shown = ".".join(found)
        if found_key < min_key:
            return 1, [
                (
                    False,
                    f"ERROR: CCCL {shown} (from {version_file}) is older than the "
                    f"required minimum {minimum}.",
                ),
                (
                    False,
                    "       CCCL < 3.4.0 lacks the warpspeed-scan fixes "
                    "(NVIDIA/cccl#9207, #9781) needed to avoid a real",
                ),
                (
                    False,
                    "       memory-corruption bug on Blackwell/SM_12x "
                    "(thrust::exclusive_scan with mismatched",
                ),
                (
                    False,
                    "       input/output types) -- see NVIDIA/raft#3141 (closed, not "
                    "needed) for the empirical verification",
                ),
                (False, "       this minimum is based on."),
            ]
        return 0, [
            (
                True,
                f"OK: CCCL {shown} meets the minimum required version ({minimum})",
            )
        ]

    @staticmethod
    def cccl_toolkit_match(
        dep: list[str], expected: str, cuda_home: str, strict: bool
    ) -> tuple[int, Lines]:
        """The CUDA version in a resolved CMake package directory matches the build's.

        Args:
            dep: [resolved directory, package name].
        """
        dep_dir, package = dep
        fn = "gpu_tuned_verify_cccl_toolkit_match: "
        if not dep_dir or not isdir(dep_dir):
            return 0, [
                (False, f"NOTE: {fn}no resolved directory for {package} -- skipping.")
            ]
        found_at = search(r"(cuda-|CUDA/v)([0-9]+\.[0-9]+)", dep_dir)
        if found_at is None:
            return 0, [
                (
                    False,
                    f"NOTE: {fn}could not extract a CUDA version from {package}'s "
                    f"resolved path ({dep_dir}) -- skipping version comparison.",
                )
            ]
        found = found_at.group(2)
        found_major, found_minor = found.split(".", 1)
        expected_major = expected.split(".", 1)[0]
        expected_minor = expected.split(".", 1)[-1]
        head = (
            f"{package} resolved to CUDA {found} ({dep_dir}), but this build is using"
        )
        if found_major != expected_major:
            return 1, [
                (
                    False,
                    f"ERROR: {head} CUDA {expected} (CUDA_HOME="
                    f"{cuda_home or '<unset>'}) -- MAJOR version mismatch, real ABI "
                    "break risk.",
                )
            ]
        if found_minor != expected_minor:
            if strict:
                return 1, [
                    (
                        False,
                        f"ERROR: {head} CUDA {expected} -- minor version mismatch, and "
                        "GPU_TUNED_STRICT_TOOLKIT_MATCH=1 requires an exact "
                        "major.minor match.",
                    )
                ]
            return 0, [
                (
                    False,
                    f"WARNING: {head} CUDA {expected} -- minor version differs. "
                    "Usually fine (CCCL is largely header-only and version-tolerant "
                    "within a major series), but set GPU_TUNED_STRICT_TOOLKIT_MATCH=1 "
                    "to make this fatal.",
                )
            ]
        return 0, [
            (
                True,
                f"OK: {package} resolved to CUDA {found}, matches this build's CUDA "
                f"{expected}",
            )
        ]

    @staticmethod
    def bundled_flavor(want: str, paths: list[str]) -> tuple[int, Lines]:
        """No file to be bundled belongs to a Debian package for another CUDA."""
        fn = "gpu_tuned_verify_bundled_cuda_flavor: "
        if not fullmatch(r"[0-9]+\.[0-9]+", want):
            return 1, [
                (
                    False,
                    f"ERROR: {fn}<cuda-version> must look like 13.4, got '{want}'.",
                )
            ]
        if which("dpkg") is None:
            return 0, [
                (
                    False,
                    f"WARNING: {fn}dpkg not found; bundled CUDA flavours not checked.",
                )
            ]
        rc, lines = 0, []
        for path in paths:
            real = CudaCheck._text(["readlink", "-f", path])
            owner = CudaCheck._text(["dpkg", "-S", real]).split("\n", 1)[0]
            package = owner.split(":", 1)[0]
            if not owner or not package:
                continue
            version = CudaCheck._text(["dpkg-query", "-W", "-f=${Version}", package])
            flavours = [
                found.group(1)
                for line in version.split("\n")
                if (
                    found := match(
                        r".*\+cuda([0-9][0-9]*\.[0-9][0-9]*).*", line, DOTALL
                    )
                )
            ]
            flavour = "\n".join(flavours)
            if flavour and flavour != want:
                lines.append(
                    (
                        False,
                        f"ERROR: {fn}{path} belongs to {package} {version}, built for "
                        f"CUDA {flavour}, but this package is for CUDA {want}. Do not "
                        f"bundle it: pin a build made for {want} "
                        "(docs/ARCHITECTURE.md).",
                    )
                )
                rc = 1
        return rc, lines

    @staticmethod
    def _json_number(text: str, key: str) -> str:
        """grep -oE '"<key>"[[:space:]]*:[[:space:]]*[0-9]+' | grep -oE '[0-9]+$':
        every match's number, one per line."""
        pattern = rf'"{key}"{_SPACE}:{_SPACE}([0-9]+)'
        numbers = [n for line in text.split("\n") for n in findall(pattern, line)]
        return "\n".join(numbers)

    @staticmethod
    def _printf_d(text: str) -> int:
        """The number bash's printf %d reads: decimal, 0-led octal, 0x hex; a value it
        calls invalid counts as its leading number (bash also prints a complaint)."""
        found = match(r"[ \t\n]*([+-]?)(0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)?", text)
        digits = found.group(2) if found is not None else None
        if not digits:
            return 0
        value = int(digits, 0) if not fullmatch(r"0[0-7]+", digits) else int(digits, 8)
        return -value if found is not None and found.group(1) == "-" else value

    @staticmethod
    def _output(argv: list[str]) -> bytes:
        """<argv>'s stdout, stderr dropped (2>/dev/null); b"" if it cannot start."""
        try:
            return run_process(argv, stdout=PIPE, stderr=DEVNULL, check=False).stdout
        except OSError:
            return b""

    @staticmethod
    def _text(argv: list[str]) -> str:
        """$(<argv> 2>/dev/null): decoded, trailing newlines dropped."""
        output = CudaCheck._output(argv)
        return output.decode("utf-8", "surrogateescape").rstrip("\n")
