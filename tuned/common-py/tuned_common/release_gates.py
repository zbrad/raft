"""The release gates every native release.sh runs, and the ready-marker they leave.

Port of gpu_tuned_release_gates and gpu_tuned_release_ready from tuned-common.sh
(2026-12-12, docs/ARCHITECTURE.md B3, I3, I5). release.sh runs the gates and, only if
all pass, writes the marker; it never publishes. publish.sh later publishes exactly what
the marker names.

Kept as bash did it: git, `sha256sum -c` (the sidecar check) and the fetch in the
pushed check (ReleaseRepo) run as the same commands; logs are matched per line as
bytes; "newer than" is a strict nanosecond mtime comparison, as bash's -nt; the marker
is the same text, byte for byte, so a marker written by either library is read by the
other. One
difference: test_pass is a Python regular expression, where bash's grep -E read POSIX
ERE. Every pattern the consumers pass (^, $, \\+, \\. and literal text) means the
same in both; a POSIX class such as [[:digit:]] would not.
"""

from hashlib import sha256
from logging import getLogger
from os import getcwd, getpid, replace
from os.path import basename, dirname, realpath
from pathlib import Path
from re import compile as re_compile
from re import error as RegexError
from subprocess import DEVNULL
from subprocess import run as run_process
from typing import Optional
from warnings import catch_warnings, simplefilter

from tuned_common.git_repo import GitRepo
from tuned_common.native_tag import NativeTag
from tuned_common.release_repo import ReleaseRepo

logger = getLogger(__name__)

KEYS = (
    "tag",
    "variant",
    "cuda",
    "info",
    "built",
    "test_log",
    "test_pass",
    "tarball",
    "smoke_log",
    "notes",
    "packaged",
)

Lines = list[tuple[bool, str]]


class ReleaseGates:
    """The gates of a release and the marker that records what passed them."""

    @staticmethod
    def parse(pairs: list[str]) -> dict[str, str]:
        """key=value arguments as the gates read them (every key defaults to "").

        Raises:
            KeyError: an unknown key (the bash function returned 2 for it).
        """
        values = dict.fromkeys(KEYS, "")
        for pair in pairs:
            key = pair.split("=", 1)[0]
            value = pair.split("=", 1)[1] if "=" in pair else pair
            if key not in values:
                raise KeyError(key)
            values[key] = value
        return values

    @staticmethod
    def run(values: dict[str, str]) -> Lines:
        """Every gate's line, (passed, text), in bash's order, from the current dir."""
        gates = _Gates(values)
        gates.check()
        return gates.lines

    @staticmethod
    def ready(
        marker: str,
        release: list[str],
        assets: list[str],
        prerelease: bool,
    ) -> Optional[str]:
        """Write <marker> for <release> = [repo, tag, title, notes]; None, or the error.

        The error is the message after "ERROR: gpu_tuned_release_ready: ".

        The marker is written to a temporary file and renamed, so a failure leaves no
        marker; an asset that is not a file stops it.
        """
        repo, tag, title, notes = release
        if not assets:
            return "no assets given."
        if not Path(notes).is_file():
            return f"{notes} not found."
        Path(dirname(marker) or ".").mkdir(parents=True, exist_ok=True)
        head = GitRepo(Path(".")).raw("rev-parse", "HEAD").stdout.decode().strip()
        lines = [
            f"repo={repo}",
            f"tag={tag}",
            f"title={title}",
            f"head={head}",
            f"notes={realpath(notes)}",
            f"notes_sha256={ReleaseGates.digest(notes)}",
        ]
        if prerelease:
            lines.append("prerelease=1")
        for spec in assets:
            path = spec.split("#", 1)[0]
            if not Path(path).is_file():
                return f"asset {path} not found."
            lines.append(f"asset={realpath(path)}{spec[len(path):]}")
            lines.append(f"asset_sha256={ReleaseGates.digest(path)}")
        tmp = f"{marker}.tmp.{getpid()}"
        try:
            Path(tmp).write_text("".join(f"{line}\n" for line in lines))
            replace(tmp, marker)
        except OSError as error:
            Path(tmp).unlink(missing_ok=True)
            return f"cannot write {marker}: {error}."
        return None

    @staticmethod
    def digest(path: str) -> str:
        """The sha256 of the file at <path>, as sha256sum prints it."""
        hasher = sha256()
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                hasher.update(block)
        return hasher.hexdigest()


class _Gates:
    """One run of the gates: collects (passed, text) lines in order."""

    def __init__(self, values: dict[str, str]) -> None:
        """The gate inputs, as parsed."""
        self.values = values
        self.lines: Lines = []
        self.git = GitRepo(Path("."))

    def check(self) -> None:
        """Run every gate, in the order and with the words of the bash function."""
        v = self.values
        tag_ok, _ = NativeTag.release_tag_problem(v["tag"])
        self._gate(
            tag_ok, "tag carries a date label", f"tag {v['tag']} carries no date label"
        )
        self._gate(
            ReleaseRepo.tag_free(v["tag"])[0],
            "tag is not on origin yet",
            f"tag {v['tag']} is already on origin, or origin cannot be read",
        )
        self._gate(
            ReleaseRepo.clean_tree(getcwd())[0],
            "clean tracked tree",
            "tracked files differ from HEAD (commit or stash)",
        )
        self._gate(
            ReleaseRepo.pushed()[0],
            "HEAD is on origin",
            "HEAD is not on origin (push it: a release tags the commit it names)",
        )
        self._test_log()
        self._tarball()
        info = _Text.lines(v["info"])
        if (
            f"cuda_tag={v['cuda']}".encode() in info
            and f"variant={v['variant']}".encode() in info
        ):
            self._ok(f"package-info.txt is for {v['variant']} {v['cuda']}")
        else:
            self._fail("package-info.txt is for another toolkit or variant")
        self._unchanged_since_packaged()
        self._notes()

    def _test_log(self) -> None:
        """The test log exists, is newer than the build, and shows the pass line."""
        v = self.values
        log, built = v["test_log"], v["built"]
        if not log or not Path(log).is_file():
            self._fail(
                f"test log not found: {log or '<unset>'} -- run tuned/full_test.sh"
            )
        elif built and not Path(built).exists():
            self._fail(
                f"{built} not found -- cannot tell whether the test results are "
                "fresh; run tuned/build.sh"
            )
        elif built and _Text.newer(built, log):
            self._fail(
                f"{built} is newer than {log}: the test results predate the build; "
                "re-run tuned/full_test.sh"
            )
        elif not _Text.search(log, v["test_pass"]):
            self._fail(
                f"{log} does not show a clean pass (looked for: {v['test_pass']})"
            )
        else:
            self._ok("full test suite passed, log newer than the build")

    def _tarball(self) -> None:
        """The tarball's checksums; made after the tests, smoke-tested after."""
        v = self.values
        tarball, log, smoke = v["tarball"], v["test_log"], v["smoke_log"]
        if not tarball or not Path(tarball).is_file():
            self._fail(f"tarball not found: {tarball or '<unset>'}")
            return
        recorded = _Text.fields(v["info"], b"sha256=")
        self._gate(
            ReleaseGates.digest(tarball) == recorded,
            "tarball sha256 matches package-info.txt",
            "tarball sha256 does not match package-info.txt",
        )
        self._gate(
            self._sidecar_ok(tarball),
            "sha256 sidecar matches the tarball",
            "sha256 sidecar missing or not matching the tarball",
        )
        if Path(log).is_file() and _Text.newer(log, tarball):
            self._fail(
                "the test log is newer than the tarball; package again after testing"
            )
        else:
            self._ok("tarball was made after the tests")
        if not Path(smoke).is_file():
            self._fail(
                f"smoke log not found: {smoke or '<unset>'} -- run tuned/smoke_test.sh"
            )
        elif _Text.newer(tarball, smoke):
            self._fail(
                "the tarball is newer than the smoke log; re-run tuned/smoke_test.sh"
            )
        elif not any(
            b"Smoke test summary: passed" in line for line in _Text.lines(smoke)
        ):
            self._fail(f"{smoke} does not show a pass")
        else:
            self._ok("smoke test of this tarball passed")

    def _unchanged_since_packaged(self) -> None:
        """Nothing but tuned/releases/ changed since the packaged commit."""
        packaged = self.values["packaged"]
        diff = self.git.raw(
            "diff", "--name-only", packaged, "HEAD", "--", ".", ":!tuned/releases"
        )
        changed = diff.stdout.decode("utf-8", "replace")
        if diff.returncode != 0:
            changed += "?\n"
        changed = changed.rstrip("\n")
        if not changed:
            self._ok(f"only release notes changed since the packaged commit {packaged}")
        else:
            first = "".join(f"{name} " for name in changed.split("\n")[:3])
            self._fail(
                "files other than tuned/releases/ changed since the packaged commit "
                f"{packaged}: {first}"
            )

    def _notes(self) -> None:
        """The release notes exist, are no draft, and are committed."""
        notes = self.values["notes"]
        if not Path(notes).is_file():
            self._fail(f"{notes} not found")
        elif any(
            "DRAFT — not yet published".encode() in line for line in _Text.lines(notes)
        ):
            self._fail(f"{notes} is still a draft (DRAFT banner present)")
        elif self.git.raw("ls-files", "--error-unmatch", notes).returncode != 0:
            self._fail(f"{notes} is not committed")
        else:
            self._ok(f"release notes {basename(notes)} committed")

    @staticmethod
    def _sidecar_ok(tarball: str) -> bool:
        """gpu_tuned_verify_sha256_sidecar's verdict: sha256sum -c, as bash ran it."""
        side = f"{tarball}.sha256"
        if not Path(side).is_file():
            return False
        checked = run_process(
            ["sha256sum", "-c", "--quiet", basename(side)],
            cwd=dirname(tarball) or ".",
            stdout=DEVNULL,
            stderr=DEVNULL,
            check=False,
        )
        return checked.returncode == 0

    def _gate(self, passed: bool, ok: str, fail: str) -> None:
        """One gate: its ok line or its FAIL line."""
        if passed:
            self._ok(ok)
        else:
            self._fail(fail)

    def _ok(self, text: str) -> None:
        """A passed gate, on stdout."""
        self.lines.append((True, f"  ok:   {text}"))

    def _fail(self, text: str) -> None:
        """A failed gate, on stderr."""
        self.lines.append((False, f"  FAIL: {text}"))


class _Text:
    """Reading files as grep and sed read them: lines of bytes, unreadable is empty."""

    @staticmethod
    def lines(path: str) -> list[bytes]:
        """<path>'s lines as bytes, without their newlines; [] if it cannot be read."""
        try:
            data = Path(path).read_bytes()
        except OSError:
            return []
        if not data:
            return []
        return data[:-1].split(b"\n") if data.endswith(b"\n") else data.split(b"\n")

    @staticmethod
    def search(path: str, pattern: str) -> bool:
        """Whether any line of <path> matches <pattern> (grep -qE); False if invalid."""
        try:
            with catch_warnings():
                simplefilter("ignore")
                regex = re_compile(pattern.encode())
        except RegexError:
            return False
        return any(regex.search(line) for line in _Text.lines(path))

    @staticmethod
    def fields(path: str, prefix: bytes) -> str:
        """sed -n 's/^<prefix>//p': every such line's rest, newline-joined."""
        rest = [
            line[len(prefix) :] for line in _Text.lines(path) if line.startswith(prefix)
        ]
        return b"\n".join(rest).decode("utf-8", "replace")

    @staticmethod
    def newer(first: str, second: str) -> bool:
        """bash's <first> -nt <second>: a later mtime, or <second> does not exist."""
        try:
            mine = Path(first).stat().st_mtime_ns
        except OSError:
            return False
        try:
            return mine > Path(second).stat().st_mtime_ns
        except OSError:
            return True
