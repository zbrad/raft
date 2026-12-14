"""The dependency audit of a wheel (H9): pip resolves its runtime dependencies in a
throwaway venv, and pip-audit checks those versions against PyPI's advisory data.

Port of gpu_tuned_audit_deps and _gpu_tuned_pip_audit_verdict from tuned-common.sh
(2026-12-13), with their lines and order. The same programs run as bash ran them:
python3 from PATH makes the venv, its pip installs pip-audit and resolves the wheel
(`pip install --dry-run --report`), and its pip-audit checks the result. Everything the
audit prints, its own lines and the programs' output, goes to one stream and to the log,
as bash's `2>&1 | tee <log>` did; the verdict is the log's RESULT line, as there.

PipAuditReport turns pip's and pip-audit's JSON into requirements and report lines.
"""

from collections.abc import Callable
from datetime import datetime, timezone
from json import loads
from logging import getLogger
from os.path import basename
from pathlib import Path
from shutil import which
from subprocess import DEVNULL, PIPE, STDOUT, Popen
from subprocess import run as run_process
from tempfile import TemporaryDirectory
from typing import Optional, TextIO

from tuned_common.pip_audit_report import PASSED, PipAuditReport

logger = getLogger(__name__)

Lines = list[tuple[bool, str]]

_PIP_QUIET = ["--quiet", "--disable-pip-version-check"]
_RESULT = f"RESULT: {PASSED}"


class DependencyAudit:
    """Audits what `pip install <wheel>` would pull in, writing a report and a log."""

    def __init__(self, pip_audit_version: str, allow_path: str) -> None:
        """Pin pip-audit at <pip_audit_version>; accepted advisories in <allow_path>."""
        self.pip_audit_version = pip_audit_version
        self.allow_path = allow_path

    def run(
        self, wheel: str, log: str, pip_args: list[str], out: TextIO, err: TextIO
    ) -> int:
        """Audit <wheel>, the report on <out> and in <log>; 0 only on the pass line.

        <pip_args> go to the resolving pip install, before the wheel. Only the
        failures before the log is opened go to <err>.
        """
        python = which("python3")
        if python is None:
            err.write("ERROR: python3 is needed for the dependency audit.\n")
            return 1
        try:
            log_file = open(log, "w", encoding="utf-8", errors="surrogateescape")
        except OSError as error:
            err.write(f"ERROR: cannot write {log} ({error.strerror}).\n")
            return 1
        with log_file, TemporaryDirectory() as work:

            def say(text: str) -> None:
                for stream in (out, log_file):
                    stream.write(text)
                    stream.flush()

            self._audit(python, wheel, pip_args, Path(work), say)
        text = Path(log).read_text(encoding="utf-8", errors="surrogateescape")
        return 0 if _RESULT in text.split("\n") else 1

    def _audit(
        self,
        python: str,
        wheel: str,
        pip_args: list[str],
        work: Path,
        say: Callable[[str], None],
    ) -> None:
        """The steps; each failure says why and stops, leaving no RESULT line."""
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        say(f"=== dependency audit: runtime dependencies of {basename(wheel)} ===\n")
        say(f"date: {stamp}; pip-audit {self.pip_audit_version}\n")
        venv_python = str(work / "venv" / "bin" / "python")
        report = work / "report.json"
        steps = [
            [python, "-m", "venv", str(work / "venv")],
            [venv_python, "-m", "pip", "install", *_PIP_QUIET]
            + [f"pip-audit=={self.pip_audit_version}"],
            [venv_python, "-m", "pip", "install", *_PIP_QUIET, "--dry-run"]
            + ["--ignore-installed", "--report", str(report), *pip_args, wheel],
        ]
        if not all(DependencyAudit._streamed(step, say) == 0 for step in steps):
            say(
                "ERROR: could not set up the audit venv or resolve the wheel's "
                "dependencies (network?).\n"
            )
            return
        requirements, notes, problem = DependencyAudit.requirements(report, wheel)
        for note in notes:
            say(f"{note}\n")
        if problem is not None:
            say(f"{problem}\n")
            return
        if not requirements and not notes:
            say("the wheel has no runtime dependencies; nothing to audit.\n")
            say(f"{_RESULT}\n")
            return
        if not requirements:
            say(
                "ERROR: the wheel resolved to no dependencies; the audit has nothing "
                "to check.\n"
            )
            return
        reqs = work / "reqs.txt"
        reqs.write_text("".join(f"{line}\n" for line in requirements), "utf-8")
        _, lines = self.verdict(work, reqs)
        for _, text in lines:
            say(f"{text}\n")

    def verdict(self, work: Path, reqs: Path) -> tuple[bool, Lines]:
        """_gpu_tuned_pip_audit_verdict: pip-audit from <work>/venv on <reqs>."""
        tool = work / "venv" / "bin" / "pip-audit"
        audit, errors = work / "audit.json", work / "audit.err"
        with open(audit, "wb") as audit_out, open(errors, "wb") as audit_err:
            try:
                run_process(
                    [str(tool), "--no-deps", "--disable-pip", "-r", str(reqs)]
                    + ["--format", "json"],
                    stdin=DEVNULL,
                    stdout=audit_out,
                    stderr=audit_err,
                    check=False,
                )
            except OSError as error:
                audit_err.write(f"{tool}: {error.strerror}\n".encode())
        if not audit.stat().st_size:
            said = errors.read_bytes().decode("utf-8", "surrogateescape")
            lines = [(False, f"  {line}") for line in said.split("\n")[:-1]]
            if said and not said.endswith("\n"):
                lines.append((False, f"  {said.rsplit(chr(10), 1)[-1]}"))
            return False, lines + [(False, "ERROR: pip-audit produced no result.")]
        return DependencyAudit.report_lines(audit, self.allow_path)

    @staticmethod
    def requirements(
        report: Path, wheel: str
    ) -> tuple[list[str], list[str], Optional[str]]:
        """(requirements, notes, None) from pip's install report, or the ERROR line."""
        try:
            data = loads(report.read_text(encoding="utf-8"))
            requirements, notes = PipAuditReport.from_install_report(data, wheel)
        except (OSError, ValueError) as error:
            return [], [], f"ERROR: gpu_tuned_audit_deps: {error}."
        return requirements, notes, None

    @staticmethod
    def report_lines(audit: Path, allow_path: str) -> tuple[bool, Lines]:
        """(passed, lines) from pip-audit's JSON and the allow file.

        The report is on stdout; a check that cannot run says why on stderr, as the
        audit-verdict command did.
        """
        fn = "ERROR: _gpu_tuned_pip_audit_verdict: "
        try:
            data = loads(audit.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            return False, [(False, f"{fn}cannot read pip-audit's JSON: {error}.")]
        try:
            allow_text = Path(allow_path).read_text(encoding="utf-8")
        except FileNotFoundError:
            allow_text = ""
        except OSError as error:
            return False, [(False, f"{fn}{error}.")]
        try:
            allowed = PipAuditReport.parse_allow(allow_text, allow_path)
        except ValueError as error:
            return False, [(True, f"ERROR: {error}.")]
        try:
            lines, passed = PipAuditReport.verdict(data, allowed)
        except ValueError as error:
            return False, [(False, f"{fn}{error}.")]
        return passed, [(True, line) for line in lines]

    @staticmethod
    def _streamed(command: list[str], say: Callable[[str], None]) -> int:
        """Run <command>, its stdout and stderr merged into <say>; its exit status."""
        try:
            process = Popen(command, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT)
        except OSError as error:
            say(f"{command[0]}: {error.strerror}\n")
            return 127
        assert process.stdout is not None
        for raw in process.stdout:
            say(raw.decode("utf-8", "surrogateescape"))
        return process.wait()
