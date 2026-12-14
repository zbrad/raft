"""Which fork and upstream commits a checkout is, for the build-info stamps.

Port of gpu_tuned_git_provenance (the one-line text form in the plain-text stamp) and
gpu_tuned__git_info_fields (the name=value fields of the JSON stamp), phase 3 slice 8,
2026-12-13; the comments above those functions in tuned-common.sh are the specification.
Both run in the current directory, never fetch, and never fail: a git call that fails
gives the marker or the missing field bash gave.
"""

from pathlib import Path
from typing import Optional

from tuned_common.git_repo import GitRepo
from tuned_common.github_remote import GitHubRemote


class CheckoutProvenance:
    """The fork and upstream commits of the checkout at <path>."""

    def __init__(self, path: Path) -> None:
        """Remember the checkout; nothing is run until a query is made."""
        self._repo = GitRepo(path)

    def line(self, fork_url: str, build_tag: str, upstream_ref: str) -> str:
        """gpu_tuned_git_provenance's line, without a trailing newline.

        Args:
            fork_url: the fork's URL; "" reads origin's.
            build_tag: GPU_TUNED_BUILD_INFO_TAG; "" looks for a tuning-* tag on HEAD.
            upstream_ref: GPU_TUNED_UPSTREAM_REF; "" falls back to upstream/HEAD.
        """
        sha = self._git("rev-parse", "HEAD")
        if sha is None:
            return "fork sha unknown, upstream unknown"
        url = self._fork_url(fork_url)
        dirty = " dirty" if self._dirty() else ""
        tag = build_tag or self._git(
            "describe", "--exact-match", "--tags", "--match", "tuning-*", "HEAD"
        )
        text = f"fork {url or 'unknown'} sha {sha}{dirty}"
        if tag:
            text += f" tag {tag}"
        up_url = self._git("remote", "get-url", "upstream")
        if up_url is None:
            return f"{text}, upstream none"
        up_url = GitHubRemote.public_url(up_url)
        ref = self._upstream_ref(upstream_ref)
        if not ref:
            return f"{text}, upstream {up_url} ref undeclared"
        base = self._git("merge-base", "HEAD", ref)
        if base is None:
            return f"{text}, upstream {up_url} ref {ref} base unknown"
        nearest = self._nearest(base, missing_distance="?") or "none"
        return f"{text}, upstream {up_url} ref {ref} base {base} nearest {nearest}"

    def fields(self, fork_url: str, upstream_ref: str) -> list[str]:
        """gpu_tuned__git_info_fields' name[:type]=value lines, in its order.

        Nothing outside a git checkout. fork.commit_count is information only.
        """
        sha = self._git("rev-parse", "HEAD")
        if sha is None:
            return []
        count = self._git("rev-list", "--count", "HEAD")
        lines = [
            f"fork.url={self._fork_url(fork_url) or 'unknown'}",
            f"fork.commit={sha}",
            f"fork.dirty:bool={'true' if self._dirty() else 'false'}",
        ]
        if count:
            lines.append(f"fork.commit_count:int={count}")
        up_url = self._git("remote", "get-url", "upstream")
        if up_url is None:
            return lines
        lines.append(f"upstream.url={GitHubRemote.public_url(up_url)}")
        ref = self._upstream_ref(upstream_ref)
        if not ref:
            return lines + ["upstream.ref:null="]
        lines.append(f"upstream.ref={ref}")
        base = self._git("merge-base", "HEAD", ref)
        if base is None:
            return lines
        lines.append(f"upstream.base={base}")
        nearest = self._nearest(base, missing_distance="0")
        if nearest:
            lines.append(f"upstream.nearest_tag={nearest}")
        return lines

    def _fork_url(self, given: str) -> str:
        """The public form of <given>, or of origin's URL when <given> is empty."""
        url = given or self._git("remote", "get-url", "origin") or ""
        return GitHubRemote.public_url(url)

    def _dirty(self) -> bool:
        """A tracked file differs from HEAD (untracked files do not count)."""
        return bool(self._git("status", "--porcelain", "--untracked-files=no"))

    def _upstream_ref(self, declared: str) -> str:
        """<declared>, else what refs/remotes/upstream/HEAD points at, else ""."""
        if declared:
            return declared
        found = self._git("symbolic-ref", "-q", "--short", "refs/remotes/upstream/HEAD")
        return found or ""

    def _nearest(self, base: str, missing_distance: str) -> Optional[str]:
        """ "<tag>+<distance>" for the closest non-tuning tag at or before <base>.

        None when there is none; <missing_distance> stands in for a distance git could
        not count (the text form wrote "?", the JSON fields "0").
        """
        tag = self._git(
            "describe", "--tags", "--abbrev=0", "--exclude", "tuning-*", base
        )
        if not tag:
            return None
        dist = self._git("rev-list", "--count", f"refs/tags/{tag}..{base}")
        return f"{tag}+{dist or missing_distance}"

    def _git(self, *args: str) -> Optional[str]:
        """git's stripped stdout, or None when it fails or cannot run."""
        try:
            return self._repo.output(*args)
        except OSError:
            return None
