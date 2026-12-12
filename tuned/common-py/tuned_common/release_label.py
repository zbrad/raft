"""Release labels and native release tags (docs/VERSIONING.md).

Port of tuned-common.sh: gpu_tuned_date_label, gpu_tuned_next_seq, gpu_tuned_native_tag,
gpu_tuned_taken_date_labels (as taken_labels) and gpu_tuned_allocate_date_label. The
values are typed: a label is a DateLabel, a variant and toolkit a BuildTarget;
gpu_tuned_head_date and the tag listing are GitRepo's.
The bash comments there are the specification; tests/test_py_parity.py compares the two.
"""

import logging
import os
import re
from collections.abc import Iterable
from typing import Optional

from tuned_common.build_target import BuildTarget
from tuned_common.date_label import DateLabel
from tuned_common.git_repo import GitRepo

logger = logging.getLogger(__name__)

_VARIANT = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
_INT = r"(?:0|[1-9][0-9]*)"
_SEQ_RE = re.compile(rf"^{_INT}$")
_VERSION_RE = re.compile(rf"^{_INT}(?:\.{_INT}){{0,3}}$")
# The four forms gpu_tuned_date_label reads, in the order it tries them.
_WHEEL_RE = re.compile(rf"\.cu[0-9]+\.([1-9][0-9]{{7}})(?:\.({_INT}))?$")
_TAG_V0_RE = re.compile(rf"^v0\.([1-9][0-9]{{7}})\.({_INT})-{_VARIANT}-cu[0-9]+$")
_TAG_VERSION_RE = re.compile(
    rf"^v{_INT}(?:\.{_INT}){{0,3}}-([1-9][0-9]{{7}})\.({_INT})-{_VARIANT}-cu[0-9]+$"
)
_TAG_SEMVER_RE = re.compile(
    rf"^v{_INT}\.{_INT}\.{_INT}(?:-dev\.{_INT})?\+([1-9][0-9]{{7}})\.({_INT})\."
    rf"{_VARIANT}\.cu[0-9]+$"
)


class ReleaseLabel:
    """Reads the DateLabel a version or tag carries, and allocates and tags new ones."""

    @staticmethod
    def date_label(version: str) -> Optional[DateLabel]:
        """The label a wheel version or native tag carries, or None.

        Sequence 0 reads as the bare date, as in bash.
        """
        match = _WHEEL_RE.search(version)
        if match is None:
            for pattern in (_TAG_V0_RE, _TAG_VERSION_RE, _TAG_SEMVER_RE):
                match = pattern.match(version)
                if match is not None:
                    break
        if match is None or not DateLabel.valid_date(match.group(1)):
            return None
        return DateLabel(match.group(1), int(match.group(2) or 0))

    @staticmethod
    def next_seq(day: str, taken: Iterable[DateLabel]) -> int:
        """The lowest sequence whose label for <day> is not in <taken>.

        Raises:
            ValueError: <day> is not a valid date.
        """
        used = {label.seq for label in taken if label.day == day}
        seq = DateLabel(day).seq
        while seq in used:
            seq += 1
        return seq

    @staticmethod
    def native_tag(
        target: BuildTarget, label: DateLabel, version: Optional[str] = None
    ) -> str:
        """The release tag of a native build, e.g. v1.1.1-20261210.0-rtx50-win-cu134.

        Without <version>, the older v0.<date>.<seq>-<variant>-<cuda> form.

        Raises:
            ValueError: a malformed upstream version.
        """
        suffix = f"{label.day}.{label.seq}-{target.variant}-{target.cuda_tag}"
        if not version:
            return f"v0.{suffix}"
        if _VERSION_RE.match(version) is None or version == "0":
            raise ValueError(
                f"upstream version {version!r} must be 1-4 dot-separated canonical "
                f"integers, and not 0 alone"
            )
        return f"v{version}-{suffix}"

    @classmethod
    def taken_labels(cls, names: Iterable[str]) -> set[DateLabel]:
        """The labels carried by tag names (names without one are ignored)."""
        return {label for label in map(cls.date_label, names) if label is not None}

    @classmethod
    def allocate(cls, repo: GitRepo, remote: str = "origin") -> DateLabel:
        """The label for a build of HEAD: its UTC date plus the lowest unused sequence.

        GPU_TUNED_LABEL_SEQ=<n> skips the remote lookup (offline or never-published builds).

        Raises:
            ValueError: bad override, unreadable HEAD date or remote (a silent fallback
                to local tags could hand out a published sequence).
        """
        day = repo.head_date() or ""
        if not DateLabel.valid_date(day):
            raise ValueError(
                f"cannot read a valid HEAD commit date in {repo.path} (got {day!r})"
            )
        override = os.environ.get("GPU_TUNED_LABEL_SEQ", "")
        if override:
            if _SEQ_RE.match(override) is None:
                raise ValueError(
                    f"GPU_TUNED_LABEL_SEQ={override!r} must be a canonical integer"
                )
            seq = int(override)
        else:
            names = repo.tag_names(remote)
            if names is None:
                raise ValueError(
                    f"cannot read tags from remote {remote!r} in {repo.path}; check the "
                    f"network, or choose the sequence with GPU_TUNED_LABEL_SEQ=<n>"
                )
            seq = cls.next_seq(day, cls.taken_labels(names))
        label = DateLabel(day, seq)
        logger.info("allocated release label %s", label)
        return label
