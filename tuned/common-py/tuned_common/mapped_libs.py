"""Runs the memory-map probe in an interpreter under test (gpu_tuned_check_mapped_libs).

Port of the bash function (2026-12-14). The probe itself is mapped_libs_probe.py, whose
text goes to the target python with `-I -W ignore -c`, run through `env -u PYTHONPATH`
from an empty `mktemp -d` directory, its stdout and stderr captured together, as bash
ran it. A clean verdict prints that one line (rc 0); anything else prints the output's
last five lines (rc 1), on stdout as before.
"""

from logging import getLogger
from os import rmdir
from pathlib import Path
from subprocess import PIPE, STDOUT
from subprocess import run as run_process

logger = getLogger(__name__)

_PROBE = Path(__file__).with_name("mapped_libs_probe.py")


class MappedLibs:
    """Whether a process using the installed packages maps each library from one file."""

    @staticmethod
    def check(
        python: str, mode: str, prefixes: str, setup: str
    ) -> tuple[int, list[str]]:
        """rc and the stdout lines: the clean verdict, or the probe output's tail."""
        work = run_process(
            ["mktemp", "-d"], stdout=PIPE, check=False, text=True
        ).stdout.rstrip("\n")
        argv = ["env", "-u", "PYTHONPATH", python, "-I", "-W", "ignore", "-c"]
        done = run_process(
            [*argv, _PROBE.read_text(), mode, prefixes, setup],
            cwd=work or None,
            stdout=PIPE,
            stderr=STDOUT,
            check=False,
        )
        try:
            rmdir(work)
        except OSError:
            pass
        out = done.stdout.decode(errors="replace").rstrip("\n").split("\n")
        if done.returncode == 0 and out[-1].startswith("clean"):
            return 0, [out[-1]]
        return 1, out[-5:]
