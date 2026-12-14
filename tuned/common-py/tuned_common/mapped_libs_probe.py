"""The memory-map probe of gpu_tuned_check_mapped_libs, run inside the interpreter under test.

Never imported from tuned_common: MappedLibs passes this file's text to the target
python with `-I -W ignore -c`, exactly as the bash function passed its inline script
(moved here unchanged in behaviour, 2026-12-14), so it may use only the standard
library and runs in that venv's own sys.prefix.

Usage: <python> -I -W ignore -c "<this file>" <strict|allow-identical> <prefixes> <setup>
It runs <setup> (exec, fresh globals, named <setup-code> in tracebacks), then reads the process's memory maps
(GPU_TUNED_MAPS_FILE instead of /proc/self/maps when set) and prints one verdict line:
the problems joined by "; ", or "clean" with any byte-identical copies it tolerated.
"""

from collections import defaultdict
from hashlib import sha256
from os import environ
from os.path import basename, realpath
from sys import argv
from sys import prefix as sys_prefix


class MappedLibsProbe:
    """Which files each shared library name is mapped from, and whether that is clean."""

    def __init__(self, mode: str, prefixes: str) -> None:
        """<mode> strict or allow-identical; <prefixes> comma-separated venv-only names."""
        self.mode = mode
        self.prefixes = tuple(p for p in prefixes.split(",") if p)
        self.by: defaultdict[str, set[str]] = defaultdict(set)

    def read_maps(self) -> None:
        """Group every mapped absolute .so path by its name before ".so", resolved."""
        for line in open(environ.get("GPU_TUNED_MAPS_FILE") or "/proc/self/maps"):
            fields = line.split()
            path = fields[-1] if fields else ""
            if ".so" in path and path.startswith("/"):
                self.by[basename(path).split(".so")[0]].add(realpath(path))

    @staticmethod
    def digest(path: str) -> str:
        """The file's sha256; an unreadable file's own path, so it never matches."""
        try:
            with open(path, "rb") as f:
                return sha256(f.read()).hexdigest()
        except OSError:
            return "unreadable:" + path

    def wsl_pair(self, paths: set[str]) -> bool:
        """The WSL2 loader stub plus its driver-store library, with one libdxcore."""
        dx = self.by.get("libdxcore", set())
        return (
            len(paths) == 2
            and sum(x.startswith("/usr/lib/wsl/lib/") for x in paths) == 1
            and sum(x.startswith("/usr/lib/wsl/drivers/") for x in paths) == 1
            and len(dx) == 1
            and next(iter(dx)).startswith("/usr/lib/wsl/lib/")
        )

    def tolerated(self, name: str, paths: set[str]) -> bool:
        """Two files for <name> that still count as one library in this mode."""
        if self.wsl_pair(paths):
            return True
        return self.mode == "allow-identical" and (
            ".cpython-" in name or len({self.digest(x) for x in paths}) == 1
        )

    def verdict(self) -> str:
        """The one line the bash function printed last."""
        by = self.by
        bad = [
            f"{k}: {sorted(v)}"
            for k, v in sorted(by.items())
            if len(v) > 1 and not self.tolerated(k, v)
        ]
        if self.prefixes:
            bad += [
                f"{k} from {sorted(v)}"
                for k, v in sorted(by.items())
                if k.startswith(self.prefixes)
                and not all(x.startswith(sys_prefix) for x in v)
            ]
        same = sorted(
            k
            for k, v in by.items()
            if self.mode == "allow-identical"
            and len(v) > 1
            and ".cpython-" not in k
            and not self.wsl_pair(v)
            and len({self.digest(x) for x in v}) == 1
        )
        if bad:
            return "; ".join(bad)
        if same:
            return "clean (byte-identical copies of: " + ", ".join(same) + ")"
        return "clean"


if __name__ == "__main__":
    probe = MappedLibsProbe(argv[1], argv[2])
    # Its own file name, so a traceback shows no line of this probe as the setup line.
    exec(compile(argv[3], "<setup-code>", "exec"), {})
    probe.read_maps()
    print(probe.verdict())
