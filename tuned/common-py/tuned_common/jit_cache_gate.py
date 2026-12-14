"""The jit-cache gate of flashinfer's tuned/full_test.sh: every installed shared
object with device code is single-arch and embeds no PTX.

Port of gpu_tuned_verify_jit_cache from tuned-common.sh (2026-12-13, phase 3 E4),
with its lines, streams and order. The bash loop made two bridge calls per file
(so_has_device_code, verify_arch); here the walk is one process. The same tools run
per file as bash ran them: find and sort (so files come in the locale's order),
cuobjdump through SonameGate.has_device_code and CudaCheck.arch, cuobjdump
--list-ptx from PATH, and ldd through LoaderCheck.toolkit_libs.

One deliberate difference: a file cuobjdump cannot classify fails the gate, where
the bash loop counted it as host-only and passed (fail-open).

Lines are (on_stdout, text).
"""

from logging import getLogger
from re import search
from shutil import which
from subprocess import DEVNULL, PIPE, STDOUT
from subprocess import run as run_process

from tuned_common.cuda_check import CudaCheck
from tuned_common.loader_check import LoaderCheck
from tuned_common.soname_gate import SonameGate

logger = getLogger(__name__)

Lines = list[tuple[bool, str]]


class JitCacheGate:
    """Arch, PTX and toolkit checks over an installed jit-cache, in one walk."""

    def __init__(self, cuda_home: str, lib_dir: str) -> None:
        """<cuda_home> is $CUDA_HOME, <lib_dir> $GPU_TUNED_TOOLKIT_LIB_DIR ("" unset)."""
        self.cuda_home = cuda_home
        self.lib_dir = lib_dir

    def check(self, arch: str, prefix: str, dirs: list[str]) -> tuple[int, Lines]:
        """rc 1 on any failure; FAIL lines name files without "<prefix>/"."""
        lines: Lines = []
        rc, count, host_only, last = 0, 0, 0, ""
        gate = SonameGate(self.cuda_home)
        for path in JitCacheGate._files(dirs):
            count += 1
            shown = JitCacheGate._shown(path, prefix)
            code, message = gate.has_device_code(path)
            if message is not None:
                lines.append((False, message))
            if code == 1:
                host_only += 1
                continue
            if code:
                lines.append(
                    (True, f"  FAIL: cannot tell whether {shown} has device code")
                )
                rc = 1
                continue
            last = path
            arch_rc, said = CudaCheck.arch(path, arch)
            lines.extend(line for line in said if not line[0])
            if arch_rc:
                lines.append((True, f"  FAIL: {shown} is not exactly {arch}"))
                rc = 1
            ptx_rc, ptx = JitCacheGate._list_ptx(path)
            if ptx_rc:
                lines.append(
                    (True, f"  FAIL: cuobjdump --list-ptx failed on {shown}: {ptx}")
                )
                rc = 1
                continue
            if search(r"(?m)^PTX file +[0-9]+:", ptx):
                lines.append((True, f"  FAIL: {shown} embeds PTX"))
                rc = 1
        if not count:
            lines.append((True, "  FAIL: no shared objects in the installed jit-cache"))
            rc = 1
        lines.append(
            (
                True,
                f"  checked {count} jit-cache shared objects ({host_only} host-only; "
                f"the rest single-arch {arch}, no PTX)",
            )
        )
        if last and self._toolkit_ok(last, lines):
            lines.append(
                (True, f"  ok:   toolkit libraries resolve under {self.cuda_home}")
            )
        else:
            lines.append(
                (
                    True,
                    "  FAIL: toolkit libraries do not resolve under "
                    f"{self.cuda_home}",
                )
            )
            rc = 1
        return rc, lines

    def _toolkit_ok(self, path: str, lines: Lines) -> bool:
        """gpu_tuned_verify_toolkit_libs on one file, its ERROR lines added."""
        if not self.lib_dir:
            lines.append(
                (
                    False,
                    "ERROR: gpu_tuned_verify_toolkit_libs: no toolkit loaded (call "
                    "gpu_tuned_load_toolkit first).",
                )
            )
            return False
        errors = LoaderCheck.toolkit_libs(path, self.cuda_home, self.lib_dir)
        lines.extend((False, error) for error in errors)
        return not errors

    @staticmethod
    def _files(dirs: list[str]) -> list[str]:
        """find <dirs> -name '*.so' | sort, find's errors and status ignored."""
        found = run_process(
            ["find", *dirs, "-name", "*.so"], stdout=PIPE, stderr=DEVNULL, check=False
        ).stdout
        ordered = run_process(["sort"], input=found, stdout=PIPE, check=False).stdout
        text = ordered.decode("utf-8", "surrogateescape")
        return text.removesuffix("\n").split("\n") if text else []

    @staticmethod
    def _shown(path: str, prefix: str) -> str:
        """${path#"<prefix>"/}."""
        head = f"{prefix}/"
        return path[len(head) :] if path.startswith(head) else path

    @staticmethod
    def _list_ptx(path: str) -> tuple[int, str]:
        """rc and merged output of cuobjdump --list-ptx, trailing newlines dropped."""
        if which("cuobjdump") is None:
            return 127, "cuobjdump: command not found"
        done = run_process(
            ["cuobjdump", "--list-ptx", path],
            stdin=DEVNULL,
            stdout=PIPE,
            stderr=STDOUT,
            check=False,
        )
        return done.returncode, done.stdout.decode("utf-8", "surrogateescape").rstrip(
            "\n"
        )
