"""The git preconditions of a release: a clean tracked tree, HEAD on origin, a free tag.

Port of gpu_tuned_require_clean_tree and gpu_tuned_require_pushed from tuned-common.sh
(2026-12-12), with their messages. A published build must match the commit its stamp
names (so no tracked change), and a GitHub release tags a commit on the remote (so HEAD
must be on an origin branch: with an unpushed HEAD, `gh release create --target` tags
the remote branch's old tip). The same git commands run as in bash, the fetch included.
tag_free (2026-12-15) has no bash original: with clock labels nothing reserves a tag.

Each check returns (passed, lines); a line is (on_stdout, text).
"""

from logging import getLogger
from pathlib import Path

from tuned_common.git_repo import GitRepo

logger = getLogger(__name__)

Lines = list[tuple[bool, str]]


class ReleaseRepo:
    """Checks a checkout before anything of it is released."""

    @staticmethod
    def clean_tree(cwd: str) -> tuple[bool, Lines]:
        """No uncommitted change to a tracked file (untracked files are ignored).

        Args:
            cwd: the directory as the shell names it ($PWD), for the message.
        """
        git = GitRepo(Path("."))
        top = git.raw("rev-parse", "--show-toplevel")
        if top.returncode != 0:
            return False, [
                (
                    False,
                    f"ERROR: gpu_tuned_require_clean_tree: {cwd} is not inside a git "
                    "checkout, so a clean tree cannot be shown. Run from the repo "
                    "root.",
                )
            ]
        root = ReleaseRepo._text(top.stdout)
        status = git.raw("status", "--porcelain", "--untracked-files=no")
        changes = ReleaseRepo._text(status.stdout)
        short = ReleaseRepo._short_head(git)
        if not changes:
            return True, [(True, f"OK: clean tracked tree at {root} ({short})")]
        listed = changes.split("\n")
        lines: Lines = [
            (False, f"ERROR: refusing to publish from a dirty tree: {root}"),
            (
                False,
                f"  tracked files differ from HEAD ({short}), so the build would not "
                "match its stamped commit:",
            ),
        ]
        lines += [(False, f"    {line}") for line in listed[:10]]
        if len(listed) > 10:
            lines.append((False, "    ..."))
        lines.append((False, "  Commit or stash these, rebuild, then publish."))
        return False, lines

    @staticmethod
    def pushed(directory: str = ".") -> tuple[bool, Lines]:
        """HEAD is contained in a branch on origin, after fetching origin."""
        git = GitRepo(Path(directory))
        fail = "ERROR: gpu_tuned_require_pushed: "
        head = git.raw("rev-parse", "HEAD")
        if head.returncode != 0:
            return False, [(False, f"{fail}{directory} is not a git checkout.")]
        sha = ReleaseRepo._text(head.stdout)
        if git.raw("remote", "get-url", "origin").returncode != 0:
            return False, [(False, f"{fail}{directory} has no 'origin' remote.")]
        if git.raw("fetch", "-q", "origin").returncode != 0:
            return False, [
                (
                    False,
                    f"{fail}could not fetch origin to check that HEAD is pushed.",
                )
            ]
        branches = ReleaseRepo._text(git.raw("branch", "-r", "--contains", sha).stdout)
        contained = [line for line in branches.split("\n") if " -> " not in line]
        contained = [line for line in contained if line]
        if not contained:
            return False, [
                (
                    False,
                    f"{fail}HEAD {sha[:9]} is not on any origin branch; push it first "
                    "(a release tags the commit it names).",
                )
            ]
        first = contained[0].replace(" ", "")
        return True, [(True, f"OK: HEAD {sha[:9]} is on origin ({first})")]

    @staticmethod
    def tag_free(tag: str, directory: str = ".") -> tuple[bool, Lines]:
        """No tag of exactly this name is on origin yet; unreadable origin fails.

        The label is the UTC clock (2026-12-15), so nothing reserves it: two builds of
        one toolkit and variant packaged in the same minute would name the same tag,
        and `gh release create` on an existing tag attaches to whatever commit it
        names. Fails closed: an origin that cannot be read is not shown to be free.
        """
        git = GitRepo(Path(directory))
        fail = "ERROR: gpu_tuned_require_tag_free: "
        listed = git.raw("ls-remote", "--tags", "origin", f"refs/tags/{tag}")
        if listed.returncode != 0:
            return False, [
                (
                    False,
                    f"{fail}cannot read origin's tags, so {tag} is not shown to be "
                    "free. Check the network.",
                )
            ]
        if ReleaseRepo._text(listed.stdout):
            return False, [
                (
                    False,
                    f"{fail}tag {tag} is already on origin; package again for a new "
                    "label (it is the UTC minute) rather than reuse it.",
                )
            ]
        return True, [(True, f"OK: tag {tag} is not on origin yet")]

    @staticmethod
    def _short_head(git: GitRepo) -> str:
        """git rev-parse --short HEAD, or "?" as bash printed it."""
        short = git.raw("rev-parse", "--short", "HEAD")
        return ReleaseRepo._text(short.stdout) if short.returncode == 0 else "?"

    @staticmethod
    def _text(output: bytes) -> str:
        """Command output as $(...) gives it: decoded, trailing newlines dropped."""
        return output.decode("utf-8", "replace").rstrip("\n")
