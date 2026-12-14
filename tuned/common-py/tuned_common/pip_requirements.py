"""A venv's requirements, its lock (H12) and its pytest (H13), for tuned-common.sh.

Port of gpu_tuned_check_pytest, gpu_tuned_pip_install_requirements and the content of
gpu_tuned_freeze_requirements (2026-12-14), with their lines and order. The interpreter
is the one the caller names, never this process's: for the pip drivers it is the
python3 the calling shell resolves (the active venv's), for check_pytest the one given.
pip runs on the caller's streams, so its progress and errors appear as it prints them,
and its exit code is returned as it is. The spec check is spec_check.py fed on stdin to
that interpreter, as gpu_tuned_spec_allows feeds it, so the answer is that venv's pip's.
The lock's lines are sorted by `sort -f`, so in the caller's locale, as before.
"""

from collections.abc import Callable
from logging import getLogger
from os import remove
from pathlib import Path
from platform import machine
from re import IGNORECASE, compile as compile_re
from subprocess import DEVNULL, PIPE
from subprocess import run as run_process
from typing import Optional, TextIO

logger = getLogger(__name__)

Say = Callable[[bool, str], None]

_VERSION_OF = "from importlib.metadata import version; print(version({!r}))"
_SPEC_CHECK = Path(__file__).with_name("spec_check.py")
_PYTHON_VERSION = 'import sys; print("Python", sys.version.split()[0])'
_PINNED = compile_re(rb"^[Pp]ytest==([^ \t\n\r\f\v]*)")
_FROZEN = compile_re(rb"^[A-Za-z0-9_.-]+==")
_BOOTSTRAP = compile_re(rb"^(pip|setuptools)==", IGNORECASE)
_HOW = (
    "build once with GPU_TUNED_UNLOCKED=1, run gpu_tuned_freeze_requirements, review "
    "the diff."
)


class PipRequirements:
    """What a build does with its venv's requirements, through that venv's python."""

    def __init__(self, python: str, pytest_spec: str, say: Say) -> None:
        """Check through <python>, against <pytest_spec>; lines go to say(on_stdout, text)."""
        self.python = python
        self.pytest_spec = pytest_spec
        self.say = say

    def check_pytest(self) -> bool:
        """The pytest that python imports satisfies the spec; prints the version.

        No pytest (or a python that does not run) is a failure, as is a version the
        spec does not allow or a spec that cannot be read (spec_check rc 2).
        """
        have = self.installed_version("pytest")
        if have is None:
            self.say(
                False,
                f"ERROR: {self.python} has no pytest installed (wanted "
                f"{self.pytest_spec}).",
            )
            return False
        if self.allows(have) != 0:
            self.say(
                False,
                f"ERROR: {self.python} has pytest {have}, outside {self.pytest_spec} "
                "(GPU_TUNED_PYTEST_SPEC).",
            )
            return False
        self.say(True, f"pytest {have} ({self.pytest_spec})")
        return True

    def installed_version(self, dist: str) -> Optional[str]:
        """The version of <dist> that python's importlib.metadata reads; None if it fails.

        Its stderr is dropped and trailing newlines stripped, as bash's
        `$(... 2>/dev/null)` did. An empty answer is None too: bash passed it on to
        gpu_tuned_spec_allows, whose `${3:?}` then ended the calling shell (rc 127).
        """
        argv = [self.python, "-c", _VERSION_OF.format(dist)]
        try:
            done = run_process(argv, stdout=PIPE, stderr=DEVNULL, check=False)
        except OSError as error:
            logger.debug("%s could not be started: %s", self.python, error)
            return None
        version = done.stdout.decode(errors="surrogateescape").rstrip("\n")
        return version if done.returncode == 0 and version else None

    def allows(self, version: str) -> int:
        """spec_check's rc for <version>: 0 allowed, 1 not, 2 unreadable spec.

        Run by python on the inherited streams; 127 when it cannot be started, as a
        shell gives for a missing command.
        """
        argv = [self.python, "-W", "ignore", "-", self.pytest_spec, version]
        try:
            with _SPEC_CHECK.open("rb") as script:
                return run_process(argv, stdin=script, check=False).returncode
        except OSError as error:
            logger.error("%s could not be started: %s", self.python, error)
            return 127

    def install(
        self, requirements: str, pip_args: list[str], unlocked: bool, tmpdir: str
    ) -> int:
        """`pip install -r` <requirements> under its lock and the pytest spec; pip's rc.

        The lock is <requirements minus .txt>.lock, used as a constraints file unless
        <unlocked> or it is not a file; the pytest spec is a second constraints file,
        a temporary one in <tmpdir>, removed afterwards. A lock pinning pytest outside
        the spec is refused (rc 1) before pip runs.
        """
        lock = f"{requirements.removesuffix('.txt')}.lock"
        req_name, lock_name = _Name.base(requirements), _Name.base(lock)
        constraints = self._mktemp(f"{tmpdir}/gpu-tuned-constraints.XXXXXX")
        if not constraints:
            return 1
        try:
            Path(constraints).write_text(f"{self.pytest_spec}\n")
            argv = [self.python, "-m", "pip", "install", "-r", requirements]
            if Path(lock).is_file() and not unlocked:
                pinned = self._pinned_pytest(lock)
                if pinned and self.allows(pinned) != 0:
                    self.say(
                        False,
                        f"ERROR: {lock_name} pins pytest=={pinned}, outside "
                        f"{self.pytest_spec} (GPU_TUNED_PYTEST_SPEC).",
                    )
                    self.say(False, f"  Regenerate the lock: {_HOW}")
                    return 1
                self.say(
                    True,
                    f"installing {req_name} under {lock_name} and {self.pytest_spec}",
                )
                argv += ["-c", lock]
            else:
                self.say(
                    True,
                    f"installing {req_name} UNLOCKED (no {lock_name}, or "
                    f"GPU_TUNED_UNLOCKED=1), under {self.pytest_spec}",
                )
            return self._attached([*argv, "-c", constraints, *pip_args])
        finally:
            remove(constraints)

    def freeze(self, requirements: str, pipefail: bool, out: TextIO) -> int:
        """The lock's text for <requirements> on <out>; the shell pipeline's status.

        A header (interpreter version, machine), then every name==version that pip
        freeze prints, pip and setuptools left out, sorted by `sort -f`. The status is
        the pipeline's as bash gives it: with <pipefail> a pip that fails or a filter
        that keeps nothing (grep's rc 1) counts; without it only sort's.
        """
        out.write(
            "# Locked by gpu_tuned_freeze_requirements from the build venv that "
            f"passed, for {_Name.base(requirements)}.\n"
        )
        out.write(f"# {self._python_version()}, {machine()}.\n")
        out.write(f"# Regenerate: {_HOW}\n")
        out.flush()
        try:
            frozen = run_process(
                [self.python, "-m", "pip", "freeze", "--disable-pip-version-check"],
                stdout=PIPE,
                stderr=DEVNULL,
                check=False,
            )
            statuses, data = [frozen.returncode], frozen.stdout
        except OSError:
            statuses, data = [127], b""
        kept = [line for line in _Name.lines(data) if _FROZEN.match(line)]
        statuses.append(0 if kept else 1)
        kept = [line for line in kept if not _BOOTSTRAP.match(line)]
        statuses.append(0 if kept else 1)
        text = b"".join(line + b"\n" for line in kept)
        out.flush()
        try:
            done = run_process(["sort", "-f"], input=text, stdout=out, check=False)
            statuses.append(done.returncode)
        except OSError:
            statuses.append(127)
        if not pipefail:
            return statuses[-1]
        return next((rc for rc in reversed(statuses) if rc), 0)

    def _python_version(self) -> str:
        """What `$(python3 -c ...)` gave: the version line, its stderr passed on."""
        try:
            done = run_process(
                [self.python, "-c", _PYTHON_VERSION], stdout=PIPE, check=False
            )
        except OSError as error:
            self.say(False, f"{self.python}: {error.strerror}")
            return ""
        return done.stdout.decode(errors="surrogateescape").rstrip("\n")

    def _pinned_pytest(self, lock: str) -> str:
        """The first `pytest==<v>` (or Pytest) pin in <lock>, as sed read it; "" for none."""
        try:
            data = Path(lock).read_bytes()
        except OSError as error:
            self.say(False, f"sed: can't read {lock}: {error.strerror}")
            return ""
        for line in _Name.lines(data):
            found = _PINNED.match(line)
            if found:
                return found.group(1).decode(errors="surrogateescape")
        return ""

    @staticmethod
    def _mktemp(template: str) -> str:
        """The file `mktemp <template>` made ("" when it fails), its errors passed on."""
        try:
            done = run_process(["mktemp", template], stdout=PIPE, check=False)
        except OSError as error:
            logger.error("mktemp could not be started: %s", error)
            return ""
        made = done.stdout.decode(errors="surrogateescape").rstrip("\n")
        return made if done.returncode == 0 else ""

    def _attached(self, argv: list[str]) -> int:
        """Run <argv> on the inherited streams; its rc, 127 when it cannot start."""
        try:
            return run_process(argv, check=False).returncode
        except OSError as error:
            self.say(False, f"{argv[0]}: {error.strerror}")
            return 127


class _Name:
    """Shell spellings of names and lines."""

    @staticmethod
    def base(path: str) -> str:
        """bash's ${path##*/}: everything after the last slash."""
        return path.rsplit("/", 1)[-1]

    @staticmethod
    def lines(data: bytes) -> list[bytes]:
        """<data>'s lines as grep and sed read them: an unterminated last one too."""
        lines = data.split(b"\n")
        return lines[:-1] if lines and lines[-1] == b"" else lines
