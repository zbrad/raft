"""Git queries for one repository, shared by the tuned_common modules and tools.

Every git call in the package goes through GitRepo, so the tools ported from bash
(vendor, tuned_compliance, migrate_fork_to_current, upstream_sync) reuse one runner
instead of each growing its own subprocess wrapper.
"""

import logging
import os
from collections.abc import Mapping
from pathlib import Path
from subprocess import CompletedProcess, run
from typing import Optional, TypeVar

from tuned_common.cli_options import CliOption, CliOptions
from tuned_common.commit_info import CommitInfo
from tuned_common.git_fields import GitFields

logger = logging.getLogger(__name__)

T = TypeVar("T")


class GitRepo:
    """A git working tree (or worktree) addressed by path; every call is git -C <path>."""

    def __init__(self, path: Path) -> None:
        """Remember the repository path; nothing is run until a query is made."""
        self.path = Path(path)

    def output(
        self,
        command: str,
        *args: str,
        env: Optional[Mapping[str, str]] = None,
        **options: CliOption,
    ) -> Optional[str]:
        """Run git <command> <options> <args>; its stripped stdout, or None on failure.

        Args:
            command: the git subcommand (log, tag, ls-remote, ...).
            *args: positional arguments after the options (revisions, remotes, paths).
            env: extra environment variables for this call only.
            **options: long options, as CliOptions.to_args spells them.
        """
        argv = [command, *CliOptions.to_args(options), *args]
        full_env = dict(os.environ, **env) if env else None
        result = run(
            ["git", "-C", str(self.path), *argv],
            capture_output=True,
            text=True,
            env=full_env,
            check=False,
        )
        if result.returncode != 0:
            logger.debug(
                "git %s failed (%d): %s",
                " ".join(argv),
                result.returncode,
                result.stderr,
            )
            return None
        return result.stdout.strip()

    def raw(self, *args: str) -> CompletedProcess[bytes]:
        """Run git <args> and return the finished process, stdout and stderr as bytes.

        For callers that need git's exit code (git merge-file counts conflicts in it)
        or byte-exact output (file content, which text mode would re-encode).
        """
        return run(
            ["git", "-C", str(self.path), *args], capture_output=True, check=False
        )

    def log_record(
        self,
        rev: str,
        record_type: type[T],
        env: Optional[Mapping[str, str]] = None,
        **options: CliOption,
    ) -> Optional[T]:
        """One commit read into <record_type>, a dataclass of GitFields.field()s.

        Args:
            rev: the commit to read (HEAD, a sha, a tag).
            record_type: names the fields wanted, e.g. CommitInfo.
            env: extra environment variables for this call only.
            **options: further git log options (date="short", ...).

        Returns:
            The record, or None when git fails (an unknown rev, not a repository).
        """
        text = self.output(
            "log",
            rev,
            env=env,
            max_count=1,
            format=GitFields.format_of(record_type),
            **options,
        )
        return None if text is None else GitFields.parse(record_type, text)

    def head_date(self) -> Optional[str]:
        """The UTC committer date of HEAD as YYYYMMDD (not the wall clock), or None."""
        commit = self.log_record(
            "HEAD", CommitInfo, env={"TZ": "UTC"}, date="format-local:%Y%m%d"
        )
        return None if commit is None else commit.committer_date

    def tag_names(self, remote: str = "origin") -> Optional[set[str]]:
        """Every tag name in <remote> and locally, or None when the remote cannot be read.

        Peeled entries (<tag>^{}) are folded into their tag. None rather than local tags
        only, so a caller never mistakes an unreachable remote for one without tags.
        """
        remote_out = self.output("ls-remote", remote, tags=True)
        if remote_out is None:
            return None
        local_out = self.output("tag", list=True)
        if local_out is None:
            return None
        names = {
            fields[1].removeprefix("refs/tags/").removesuffix("^{}")
            for fields in (line.split() for line in remote_out.splitlines())
            if len(fields) == 2
        }
        names.update(local_out.split())
        return names

    def has_remote(self, name: str) -> bool:
        """Whether a remote of this name is configured."""
        return self.output("remote", "get-url", name) is not None

    def is_fork(self) -> bool:
        """A fork is a repo with an `upstream` remote (docs/UPSTREAM_SYNC.md)."""
        return self.has_remote("upstream")

    def current_branch(self) -> Optional[str]:
        """The checked-out branch's short name, or None when HEAD is detached."""
        return self.output("symbolic-ref", "HEAD", quiet=True, short=True) or None

    def remote_default_branch(self, remote: str) -> Optional[str]:
        """<remote>'s default branch: its local HEAD ref, else asked of the remote.

        The local refs/remotes/<remote>/HEAD needs no network; a clone made with
        `git remote add` lacks it, so the remote's own HEAD is read with ls-remote.
        None when neither answers.
        """
        local = self.output(
            "symbolic-ref", f"refs/remotes/{remote}/HEAD", quiet=True, short=True
        )
        if local:
            return local.removeprefix(f"{remote}/")
        listing = self.output("ls-remote", remote, "HEAD", symref=True) or ""
        for line in listing.splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0] == "ref:":
                return fields[1].removeprefix("refs/heads/")
        return None
