"""The upstream release a build of HEAD follows, for its native release tag.

User decision 2026-12-12: the version in the tag is the newest upstream vX.Y.Z tag whose
release branch left <upstream-ref> at or before HEAD's upstream base (git merge-base HEAD
<upstream-ref>). A tag made on the mainline counts when it is an ancestor of the base; a tag
made on a release branch that never merges back (RAPIDS: release/X.Y) counts by the point
where that branch left the mainline. A release whose branch left later does not count, so a
build is never named after a release that did not exist when its source was taken.

The version is printed with canonical integers (v26.10.00 -> 26.10.0), as
gpu_tuned_native_tag requires. It is a readable name only: the exact commits are in the
build-info stamp (fork.commit, upstream.base).

Usage: python3 -I tuned/upstream_release.py <repo-dir> <upstream-ref> [<remote>]

Fails closed (exit 1, a message on stderr, nothing on stdout): a shallow clone, an unreadable
ref, no qualifying tag, or upstream's newest release tag not fetched here, which would
silently name an older release (fix: git fetch <remote> --tags).
"""

from logging import basicConfig, getLogger
from re import fullmatch
from subprocess import run
from sys import argv
from sys import stdout
from typing import Optional

logger = getLogger(__name__)

_RELEASE = r"v([0-9]+)\.([0-9]+)\.([0-9]+)"


class UpstreamRelease:
    """Which upstream release a checkout's HEAD follows."""

    def __init__(self, repo: str, ref: str, remote: str = "upstream") -> None:
        """<repo> is the checkout, <ref> the upstream mainline, <remote> its remote."""
        self.repo = repo
        self.ref = ref
        self.remote = remote

    def version(self) -> tuple[Optional[str], str]:
        """(X.Y.Z, "") for the release HEAD follows, or (None, the reason)."""
        if self._git("rev-parse", "--is-shallow-repository") != "false":
            return None, f"{self.repo} is not a full git clone (shallow or not a repo)"
        base = self._git("merge-base", "HEAD", self.ref)
        if base is None:
            return None, f"cannot find HEAD's base on '{self.ref}' in {self.repo}"
        local = self._releases(self._git("tag", "--list", "v*") or "")
        remote = self._git("ls-remote", "--tags", "--refs", self.remote, "v*")
        if remote is None:
            return None, f"cannot list the tags of remote '{self.remote}'"
        names = [line.rsplit("refs/tags/", 1)[-1] for line in remote.splitlines()]
        upstream = self._releases("\n".join(names))
        if upstream and upstream[0] not in local:
            return None, (
                f"upstream's newest release tag {upstream[0]} is not fetched here; "
                f"run: git -C {self.repo} fetch {self.remote} --tags"
            )
        for tag in local:
            fork = self._git("merge-base", tag, self.ref)
            if fork is not None and self._is_ancestor(fork, base):
                return self.canonical(tag), ""
        return None, f"no upstream release tag v<X>.<Y>.<Z> precedes {base[:10]}"

    @staticmethod
    def canonical(tag: str) -> str:
        """v26.10.00 -> 26.10.0: each part as a canonical integer."""
        found = fullmatch(_RELEASE, tag)
        if found is None:
            raise ValueError(f"not a release tag: {tag}")
        return ".".join(str(int(part)) for part in found.groups())

    @staticmethod
    def _releases(text: str) -> list[str]:
        """The vX.Y.Z names in <text>, newest first (each part compared as a number)."""
        tags = [t for t in text.split() if fullmatch(_RELEASE, t) is not None]
        return sorted(
            tags,
            key=lambda t: tuple(
                int(p) for p in UpstreamRelease.canonical(t).split(".")
            ),
            reverse=True,
        )

    def _git(self, *args: str) -> Optional[str]:
        """git's stdout, stripped, or None when git fails."""
        done = run(
            ["git", "-C", self.repo, *args], capture_output=True, text=True, check=False
        )
        return done.stdout.strip() if done.returncode == 0 else None

    def _is_ancestor(self, older: str, newer: str) -> bool:
        """Whether <older> is an ancestor of (or equal to) <newer>."""
        done = run(
            ["git", "-C", self.repo, "merge-base", "--is-ancestor", older, newer],
            capture_output=True,
            check=False,
        )
        return done.returncode == 0

    @staticmethod
    def main(args: list[str]) -> int:
        """Print the version on stdout; exit 1 with the reason on stderr."""
        basicConfig(format="ERROR: upstream_release.py: %(message)s")
        if len(args) not in (2, 3):
            logger.error(
                "usage: upstream_release.py <repo-dir> <upstream-ref> [<remote>]"
            )
            return 1
        version, reason = UpstreamRelease(*args).version()
        if version is None:
            logger.error(reason)
            return 1
        stdout.write(version + "\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(UpstreamRelease.main(argv[1:]))
