"""GitHub CLI (gh) calls, shared by the tools ported from bash.

Every gh call in the package goes through GhCli, as every git call goes through
GitRepo: wheel_version_audit, tuned_compliance (E2), migrate_fork_to_current and
upstream_sync. Tests subclass it and override _run, so no test
needs gh or the network.
"""

import json
import logging
from collections.abc import Mapping
from subprocess import CompletedProcess, run
from typing import Optional

from tuned_common.cli_options import CliOption, CliOptions

logger = logging.getLogger(__name__)

JsonPayload = Mapping[str, object]


class GhCli:
    """Runs gh with the caller's own login; a failed call is None, not raised."""

    def output(self, *args: str, **options: CliOption) -> Optional[str]:
        """Run gh <args> <options>; its stripped stdout, or None on failure.

        Args:
            *args: the command and its positional arguments ("release", "list").
            **options: long options, as CliOptions.to_args spells them
                (repo="zbrad/vllm" -> --repo=zbrad/vllm, paginate=True -> --paginate).
        """
        return self._checked([*args, *CliOptions.to_args(options)])

    def api(
        self,
        path: str,
        method: Optional[str] = None,
        payload: Optional[JsonPayload] = None,
        **options: CliOption,
    ) -> Optional[str]:
        """gh api <path>; its stripped stdout, or None on failure.

        Args:
            path: the REST path (repos/zbrad/vllm).
            method: the HTTP method, when not GET (PATCH, PUT).
            payload: a JSON request body, sent on stdin (--input -).
            **options: further options (jq=".default_branch", paginate=True).
        """
        argv = ["api", path]
        if method is not None:
            argv += ["--method", method]
        argv += CliOptions.to_args(options)
        if payload is None:
            return self._checked(argv)
        return self._checked([*argv, "--input", "-"], json.dumps(payload))

    def reply(self, *args: str, **options: CliOption) -> tuple[int, str]:
        """Run gh <args> <options>; its exit code and stdout + stderr, stripped.

        For a command that reports on stderr (gh repo sync) and whose words the
        caller shows either way.
        """
        result = self._run([*args, *CliOptions.to_args(options)], None)
        return result.returncode, (result.stdout + result.stderr).strip()

    def attached(self, *args: str) -> int:
        """Run gh <args> on this process's stdin, stdout and stderr; its exit code.

        For a call whose progress and errors the user must see as gh prints them
        (gh release create). The argv is passed as given, with no option spelling, so
        it is the one a bash caller built. 127 when gh cannot be started, as a shell
        gives for a missing command.
        """
        try:
            return self._run_attached(list(args))
        except OSError as error:
            logger.error("gh could not be started: %s", error)
            return 127

    def authenticated(self) -> bool:
        """Whether gh is installed and logged in (gh auth status exits 0)."""
        try:
            return self._run(["auth", "status"], None).returncode == 0
        except FileNotFoundError:
            return False

    def lines(self, *args: str, **options: CliOption) -> list[str]:
        """output() split into lines; empty when the call fails or prints nothing."""
        text = self.output(*args, **options)
        return text.splitlines() if text else []

    def _checked(self, argv: list[str], stdin: Optional[str] = None) -> Optional[str]:
        """Run gh <argv>; stdout stripped, or None (logged) when gh exits non-zero."""
        result = self._run(argv, stdin)
        if result.returncode != 0:
            logger.debug(
                "gh %s failed (%d): %s",
                " ".join(argv[:3]),
                result.returncode,
                result.stderr[:200],
            )
            return None
        return result.stdout.strip()

    def _run_attached(self, argv: list[str]) -> int:
        """Start gh on the inherited streams; tests override it."""
        return run(["gh", *argv], check=False).returncode

    def _run(self, argv: list[str], stdin: Optional[str]) -> CompletedProcess[str]:
        """The one place gh is started; tests override it."""
        return run(
            ["gh", *argv], input=stdin, capture_output=True, text=True, check=False
        )
