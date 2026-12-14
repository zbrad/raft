"""Checks that a built library loads its CUDA libraries from the toolkit it targets.

Port of gpu_tuned_assert_versioned_runpath and gpu_tuned_verify_toolkit_libs from
tuned-common.sh (2026-12-12), with their messages, and gpu_tuned_verify_resolves_in
(resolves_in, slice 7). The same tools run, found on PATH as
bash found them: `readelf -d` (its own errors still reach stderr) and `ldd` under
LD_LIBRARY_PATH=<toolkit lib dir> (its errors are dropped, as bash's 2>/dev/null did).
"""

from logging import getLogger
from os import environ
from os.path import dirname, isdir, realpath
from re import DOTALL, match, search, split
from subprocess import DEVNULL, PIPE, STDOUT
from subprocess import run as run_process
from typing import Optional

logger = getLogger(__name__)

_UNVERSIONED = rb"/usr/local/cuda(-[0-9]+)?(/|$)"


class LoaderCheck:
    """Where a library's dependencies come from, judged before it ships."""

    @staticmethod
    def unversioned_runpath(path: str) -> Optional[str]:
        """The ERROR line if <path>'s RUNPATH/RPATH names /usr/local/cuda[-<major>].

        An unreadable or non-ELF file gives no ERROR (readelf's own message is shown),
        as in bash.
        """
        listing = run_process(["readelf", "-d", path], stdout=PIPE, check=False).stdout
        hits: list[bytes] = []
        for line in LoaderCheck._lines(listing, keep_unterminated=True):
            found = match(rb".*(RUNPATH|RPATH).*\[(.*)\]", line, DOTALL)
            if found is None:
                continue
            # sed's s///p prints the line with the match replaced by \2.
            value = found.group(2) + line[found.end() :]
            hits += [part for part in value.split(b":") if match(_UNVERSIONED, part)]
        if not hits:
            return None
        shown = b"\n".join(hits).decode("utf-8", "surrogateescape").rstrip("\n")
        return f"ERROR: {path} has an unversioned CUDA path in its RUNPATH: {shown}"

    @staticmethod
    def toolkit_libs(path: str, cuda_home: str, lib_dir: str) -> list[str]:
        """ERROR lines for libraries of <path> that ldd resolves outside <cuda_home>.

        libcudart, libcublas and libcublasLt must resolve under <cuda_home>; no library
        may resolve into another /usr/local/cuda* tree.
        """
        try:
            listing = run_process(
                ["ldd", path],
                stdout=PIPE,
                stderr=DEVNULL,
                env={**environ, "LD_LIBRARY_PATH": lib_dir},
                check=False,
            ).stdout
        except OSError:
            return []
        name_of = LoaderCheck._basename(path)
        errors = []
        for raw in LoaderCheck._lines(listing, keep_unterminated=False):
            line = raw.decode("utf-8", "surrogateescape")
            fields = [part for part in split(r"[ \t\n]+", line) if part]
            name = fields[0] if fields else ""
            arrow = fields.index("=>") if "=>" in fields else -1
            lib = fields[arrow + 1] if 0 <= arrow < len(fields) - 1 else ""
            if not lib.startswith("/"):
                continue
            real = LoaderCheck.readlink_f(lib)
            outside = not real.startswith(f"{cuda_home}/")
            if search(r"^lib(cudart|cublas|cublasLt)\.so", name) and outside:
                errors.append(
                    f"ERROR: {name_of}: {name} resolves to {real}, not under "
                    f"{cuda_home}."
                )
            elif real.startswith("/usr/local/cuda") and outside:
                errors.append(
                    f"ERROR: {name_of}: {name} resolves to {real}, a different CUDA "
                    f"tree than {cuda_home}."
                )
        return errors

    @staticmethod
    def resolves_in(
        directory: str, elf: str, patterns: list[str], extra: str
    ) -> list[str]:
        """gpu_tuned_verify_resolves_in: each library <patterns> names resolves in <directory>.

        ldd runs with <directory>/lib and <directory>/lib64 (then <extra>, when set)
        first on LD_LIBRARY_PATH, its stderr merged as bash's 2>&1 did. Each pattern
        (a regular expression) is matched against the first field of each ldd line
        (the library name), and the first matching line must hold "=> <directory>/".
        A failing or missing ldd lists nothing.

        Returns:
            One ERROR line per pattern that fails; [] when all resolve inside.
        """
        path = f"{directory}/lib:{directory}/lib64" + (f":{extra}" if extra else "")
        try:
            listing = run_process(
                ["ldd", elf],
                stdout=PIPE,
                stderr=STDOUT,
                env={**environ, "LD_LIBRARY_PATH": path},
                check=False,
            ).stdout
        except OSError:
            listing = b""
        text = listing.decode("utf-8", "replace").rstrip("\n")
        lines = text.split("\n") if text else []
        name_of = elf.rsplit("/", 1)[-1]
        fn = "ERROR: gpu_tuned_verify_resolves_in"
        errors = []
        for pattern in patterns:
            line = next(
                (
                    line
                    for line in lines
                    if search(pattern, LoaderCheck._first_field(line)) is not None
                ),
                None,
            )
            if line is None:
                errors.append(
                    f"{fn}: {name_of} does not list a library matching '{pattern}'."
                )
            elif f"=> {directory}/" not in line:
                errors.append(
                    f"{fn}: {name_of}: '{pattern}' resolves outside {directory}: {line}"
                )
        return errors

    @staticmethod
    def _first_field(line: str) -> str:
        """awk's $1: the first run of characters between spaces and tabs."""
        fields = [part for part in split(r"[ \t]+", line) if part]
        return fields[0] if fields else ""

    @staticmethod
    def _lines(output: bytes, keep_unterminated: bool) -> list[bytes]:
        """<output>'s lines. sed reads an unterminated last line (keep it); bash's
        `while IFS= read -r` does not (drop it)."""
        lines = output.split(b"\n")
        if lines[-1] == b"" or not keep_unterminated:
            lines.pop()
        return lines

    @staticmethod
    def readlink_f(path: str) -> str:
        """What `readlink -f` prints: "" when a directory on the way does not exist."""
        real = realpath(path)
        return real if isdir(dirname(real)) else ""

    @staticmethod
    def _basename(path: str) -> str:
        """What the basename command prints: trailing slashes dropped first."""
        stripped = path.rstrip("/")
        if not stripped:
            return "/" if path else ""
        return stripped.rsplit("/", 1)[-1]
