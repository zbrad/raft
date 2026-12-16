"""Publishing a release: publish.sh's ready-marker check, then `gh release create`.

Port of gpu_tuned_publish_release and gpu_tuned_publish_ready from tuned-common.sh
(2026-12-12, docs/ARCHITECTURE.md B3, I3, I5), with their messages and order:

- publish_ready reads the marker release.sh wrote (ReleaseGates.ready, or the bash
  function before it: the format is the same), refuses unless HEAD, the notes and every
  asset are exactly what the gates saw, publishes, then renames the marker
  <marker>.published so the same gates cannot publish twice;
- publish_release refuses a dirty tree, an unpushed HEAD, an undated tag, a tag
  already on origin (2026-12-15), a wheel without the date label and an empty asset
  list, before anything reaches gh.

gh runs through GhCli.attached: its progress, errors and exit code reach the caller as
they did from bash, and the argv is the one bash built. Lines are (on_stdout, text),
handed to <say> as they happen, so they interleave with gh's own output in order.
"""

from collections.abc import Callable
from logging import getLogger
from os import replace
from pathlib import Path
from typing import Optional

from tuned_common.gh_cli import GhCli
from tuned_common.git_repo import GitRepo
from tuned_common.native_tag import NativeTag
from tuned_common.release_gates import ReleaseGates
from tuned_common.release_repo import ReleaseRepo
from tuned_common.wheel_label import WheelLabel

logger = getLogger(__name__)

Say = Callable[[bool, str], None]


class ReleasePublish:
    """Publishes a GitHub release of a checked build, and nothing unchecked."""

    def __init__(self, gh: GhCli, say: Say, cwd: str) -> None:
        """<cwd> is $PWD."""
        self.gh = gh
        self.say = say
        self.cwd = cwd

    def publish_release(
        self,
        release: list[str],
        assets: list[str],
        prerelease: bool,
        target: str,
    ) -> bool:
        """Create the GitHub release <release> = [repo, tag, title, notes-or-@file].

        Args:
            assets: gh asset specs, "<path>[#<label>]", passed through as given.
            prerelease: publish a pre-release (GPU_TUNED_PRERELEASE=1).
            target: the commit to tag (GPU_TUNED_RELEASE_TARGET), "" for HEAD.
        """
        repo, tag, title, notes = release
        for passed, lines in (
            ReleaseRepo.clean_tree(self.cwd),
            ReleaseRepo.pushed(),
        ):
            self._say_all(lines)
            if not passed:
                return False
        ok, message = NativeTag.release_tag_problem(tag)
        if message:
            self.say(False, message)
        if not ok:
            return False
        passed, lines = ReleaseRepo.tag_free(tag)
        self._say_all(lines)
        if not passed:
            return False
        for spec in assets:
            path = spec.split("#", 1)[0]
            if path.endswith(".whl"):
                ok, message = WheelLabel.problem(path)
                if message:
                    self.say(False, message)
                if not ok:
                    return False
        if not assets:
            self.say(
                False,
                "ERROR: gpu_tuned_publish_release: no assets given (at least one is "
                "required).",
            )
            return False
        if not target:
            head = GitRepo(Path(".")).raw("rev-parse", "HEAD").stdout
            target = head.decode().rstrip("\n")
        notes_args = ["--notes", notes]
        if notes.startswith("@"):
            notes_args = ["--notes-file", notes[1:]]
        argv = ["release", "create", tag, "--repo", repo, "--title", title]
        argv += ["--target", target]
        argv += ["--prerelease"] if prerelease else []
        argv += [*notes_args, *assets]
        if self.gh.attached(*argv) != 0:
            return False
        kind = "published pre-release" if prerelease else "published"
        self.say(
            True,
            f"OK: {kind} {repo}@{tag} -- https://github.com/{repo}/releases/tag/{tag}",
        )
        return True

    def publish_ready(self, marker: str, target: str) -> bool:
        """publish.sh's whole job: check the marker's record, publish, retire it."""
        record = self._read_marker(marker)
        if record is None:
            return False
        fields, assets, shas = record
        if not (
            fields["repo"]
            and fields["tag"]
            and fields["head"]
            and assets
            and len(assets) == len(shas)
        ):
            self.say(
                False, f"ERROR: {marker} is incomplete; run tuned/release.sh again."
            )
            return False
        head = fields["head"]
        git = GitRepo(Path("."))
        now = git.raw("rev-parse", "HEAD").stdout.decode().rstrip("\n")
        if now != head:
            short = git.raw("rev-parse", "--short=9", "HEAD").stdout.decode()
            self.say(
                False,
                f"ERROR: HEAD moved since release.sh passed ({head[:9]} -> "
                f"{short.rstrip()}); run tuned/release.sh again.",
            )
            return False
        notes = fields["notes"]
        if not self._same(notes, fields["notes_sha256"]):
            self.say(
                False,
                "ERROR: the release notes changed since release.sh passed; run "
                "tuned/release.sh again.",
            )
            return False
        for spec, sha in zip(assets, shas):
            path = spec.split("#", 1)[0]
            if not self._same(path, sha):
                self.say(
                    False,
                    f"ERROR: {path} changed or vanished since release.sh passed; run "
                    "tuned/release.sh again.",
                )
                return False
        self.say(
            True,
            f"Publishing {fields['repo']}@{fields['tag']} ({len(assets)} assets, HEAD "
            f"{head[:9]})...",
        )
        release = [fields["repo"], fields["tag"], fields["title"], f"@{notes}"]
        if not self.publish_release(
            release, assets, fields["prerelease"] == "1", target
        ):
            return False
        replace(marker, f"{marker}.published")
        return True

    def _read_marker(
        self, marker: str
    ) -> Optional[tuple[dict[str, str], list[str], list[str]]]:
        """(fields, assets, asset sha256s) as bash's `while IFS= read -r` loop read it.

        A last line without a newline is not read; an unknown key is ignored; a key
        given twice keeps its last value, and asset lines accumulate in order.
        """
        try:
            text = Path(marker).read_bytes().decode("utf-8", "surrogateescape")
        except OSError:
            self.say(
                False,
                f"ERROR: no ready-marker at {marker} -- run tuned/release.sh first; it "
                "must pass every gate.",
            )
            return None
        fields = dict.fromkeys(
            ("repo", "tag", "title", "head", "notes", "notes_sha256", "prerelease"), ""
        )
        assets: list[str] = []
        shas: list[str] = []
        for line in text.split("\n")[:-1]:
            key = line.split("=", 1)[0]
            value = line.split("=", 1)[1] if "=" in line else line
            if key in fields:
                fields[key] = value
            elif key == "asset":
                assets.append(value)
            elif key == "asset_sha256":
                shas.append(value)
        return fields, assets, shas

    def _say_all(self, lines: list[tuple[bool, str]]) -> None:
        """Hand every line to <say>, in order."""
        for on_stdout, text in lines:
            self.say(on_stdout, text)

    @staticmethod
    def _same(path: str, sha: str) -> bool:
        """<path> is a file whose sha256 is <sha>."""
        return Path(path).is_file() and ReleaseGates.digest(path) == sha
