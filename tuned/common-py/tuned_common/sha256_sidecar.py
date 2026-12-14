"""The <file>.sha256 sidecar a release attaches beside each artifact (H1/I3).

Port of gpu_tuned_write_sha256_sidecar and gpu_tuned_verify_sha256_sidecar from
tuned-common.sh (2026-12-13), with their messages. The sidecar is sha256sum's format
(digest, two spaces, the file's base name), so `sha256sum -c` works from the file's
directory; verify runs that same sha256sum -c, so it checks what the sidecar names.
"""

from hashlib import sha256
from logging import getLogger
from os.path import basename, dirname, isfile
from subprocess import DEVNULL
from subprocess import run as run_process
from typing import Optional

logger = getLogger(__name__)

_CHUNK = 1 << 20


class Sha256Sidecar:
    """Writes and checks <file>.sha256."""

    @staticmethod
    def write(path: str) -> Optional[str]:
        """Write and check the sidecar; None, or the ERROR line."""
        if not isfile(path):
            shown = path or "<none>"
            return f"ERROR: gpu_tuned_write_sha256_sidecar: no such file: {shown}"
        digest = sha256()
        side = f"{path}.sha256"
        try:
            with open(path, "rb") as source:
                while chunk := source.read(_CHUNK):
                    digest.update(chunk)
            with open(side, "w", encoding="utf-8") as out:
                out.write(f"{digest.hexdigest()}  {basename(path)}\n")
        except OSError as error:
            return (
                f"ERROR: gpu_tuned_write_sha256_sidecar: cannot write {side} "
                f"({error.strerror})."
            )
        return Sha256Sidecar.verify(path)

    @staticmethod
    def verify(path: str) -> Optional[str]:
        """None if <path>.sha256 exists and sha256sum -c passes, else the ERROR line."""
        if not isfile(path):
            shown = path or "<none>"
            return f"ERROR: gpu_tuned_verify_sha256_sidecar: no such file: {shown}"
        side = f"{path}.sha256"
        if not isfile(side):
            return (
                f"ERROR: {side} not found -- package again (package.sh writes the "
                "sha256 sidecar)."
            )
        try:
            done = run_process(
                ["sha256sum", "-c", "--quiet", basename(side)],
                cwd=dirname(path) or ".",
                stdin=DEVNULL,
                stdout=DEVNULL,
                stderr=DEVNULL,
                check=False,
            )
            passed = done.returncode == 0
        except OSError:
            passed = False
        if not passed:
            return f"ERROR: {side} does not match {basename(path)}."
        return None
