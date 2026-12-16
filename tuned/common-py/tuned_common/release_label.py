"""Release labels and native release tags (docs/VERSIONING.md).

Port of tuned-common.sh: gpu_tuned_date_label, gpu_tuned_next_seq, gpu_tuned_native_tag,
gpu_tuned_taken_date_labels (as taken_labels) and gpu_tuned_allocate_date_label. The
values are typed: a label is a DateLabel, a variant and toolkit a BuildTarget; the
tag listing is GitRepo's. The allocator is the UTC clock (2026-12-15).
The bash comments there are the specification; tests/test_py_parity.py compares the two.
"""

import logging
import os
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Optional

from tuned_common.build_target import BuildTarget
from tuned_common.date_label import DateLabel
from tuned_common.git_repo import GitRepo

logger = logging.getLogger(__name__)

_VARIANT = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
_INT = r"(?:0|[1-9][0-9]*)"
_SEQ_RE = re.compile(rf"^{_INT}$")
_VERSION_RE = re.compile(rf"^{_INT}(?:\.{_INT}){{0,3}}$")
# The forms gpu_tuned_date_label reads, in the order it tries them: the stamp
# <YYYYMMDDhhmm> (2026-12-15) in a wheel version and a tag, then the older <day>.<seq>.
_STAMP = r"[1-9][0-9]{11}"
_WHEEL_STAMP_RE = re.compile(rf"\.cu[0-9]+\.({_STAMP})$")
_TAG_STAMP_RE = re.compile(
    rf"^v{_INT}(?:\.{_INT}){{0,3}}-({_STAMP})-{_VARIANT}-cu[0-9]+$"
)
_WHEEL_RE = re.compile(rf"\.cu[0-9]+\.([1-9][0-9]{{7}})(?:\.({_INT}))?$")
_TAG_V0_RE = re.compile(rf"^v0\.([1-9][0-9]{{7}})\.({_INT})-{_VARIANT}-cu[0-9]+$")
_TAG_VERSION_RE = re.compile(
    rf"^v{_INT}(?:\.{_INT}){{0,3}}-([1-9][0-9]{{7}})\.({_INT})-{_VARIANT}-cu[0-9]+$"
)


class ReleaseLabel:
    """Reads the DateLabel a version or tag carries, and allocates and tags new ones."""

    @staticmethod
    def date_label(version: str) -> Optional[DateLabel]:
        """The label a wheel version or native tag carries, or None.

        A <YYYYMMDDhhmm> stamp is read first; in the older form sequence 0 reads as
        the bare date, as in bash.
        """
        stamp = _WHEEL_STAMP_RE.search(version) or _TAG_STAMP_RE.match(version)
        if stamp is not None:
            if not DateLabel.valid_stamp(stamp.group(1)):
                return None
            return DateLabel.from_stamp(stamp.group(1))
        match = _WHEEL_RE.search(version)
        if match is None:
            for pattern in (_TAG_V0_RE, _TAG_VERSION_RE):
                match = pattern.match(version)
                if match is not None:
                    break
        if match is None or not DateLabel.valid_date(match.group(1)):
            return None
        return DateLabel(match.group(1), int(match.group(2) or 0))

    @staticmethod
    def next_seq(day: str, taken: Iterable[DateLabel]) -> int:
        """The lowest sequence whose label for <day> is not in <taken>.

        Stamp labels carry no sequence and take none.

        Raises:
            ValueError: <day> is not a valid date.
        """
        used = {label.seq for label in taken if label.day == day and not label.is_stamp}
        seq = DateLabel(day).seq
        while seq in used:
            seq += 1
        return seq

    @staticmethod
    def native_tag(
        target: BuildTarget, label: DateLabel, version: Optional[str] = None
    ) -> str:
        """The release tag of a native build, e.g. v1.1.1-202612152147-rtx50-win-cu134
        for a stamp label, v1.1.1-20261210.0-rtx50-win-cu134 for an older one.

        Without <version>, the older v0.<date>.<seq>-<variant>-<cuda> form, which
        takes no stamp.

        Raises:
            ValueError: a malformed upstream version.
        """
        written = str(label) if label.is_stamp else f"{label.day}.{label.seq}"
        suffix = f"{written}-{target.variant}-{target.cuda_tag}"
        if not version:
            if label.is_stamp:
                raise ValueError("the v0.<date>.<seq> tag form takes no stamp label")
            return f"v0.{suffix}"
        if _VERSION_RE.match(version) is None or version == "0":
            raise ValueError(
                f"upstream version {version!r} must be 1-4 dot-separated canonical "
                f"integers (e.g. 1.0.0), and not 0 alone"
            )
        return f"v{version}-{suffix}"

    @classmethod
    def taken_labels(cls, names: Iterable[str]) -> set[DateLabel]:
        """The labels carried by tag names (names without one are ignored)."""
        return {label for label in map(cls.date_label, names) if label is not None}

    @classmethod
    def allocate(
        cls,
        repo: GitRepo,
        remote: str = "origin",
        now: Optional[datetime] = None,
    ) -> DateLabel:
        """The label for a build: the UTC clock now, as one <YYYYMMDDhhmm> stamp.

        The label says when the binaries were built or packaged (user decision
        2026-12-15), so it reads neither HEAD's date nor any tags: <repo> and <remote>
        are kept for the callers' signature and not used. GPU_TUNED_LABEL=<stamp>
        gives the label instead (a relabel passing one label through a rebuild).
        <now> is for tests.

        Raises:
            ValueError: GPU_TUNED_LABEL is not a valid stamp, or the retired
                GPU_TUNED_LABEL_SEQ is set (a silent ignore would hand out a label
                the caller did not ask for).
        """
        del repo, remote
        if os.environ.get("GPU_TUNED_LABEL_SEQ", ""):
            raise ValueError(
                "GPU_TUNED_LABEL_SEQ is retired (2026-12-15): the label is the UTC "
                "clock <YYYYMMDDhhmm>, with no sequence. Unset it, or give the whole "
                "label with GPU_TUNED_LABEL=<YYYYMMDDhhmm>"
            )
        override = os.environ.get("GPU_TUNED_LABEL", "")
        if override:
            if not DateLabel.valid_stamp(override):
                raise ValueError(
                    f"GPU_TUNED_LABEL={override!r} must be a <YYYYMMDDhhmm> stamp "
                    f"(UTC, 24-hour clock); the older <YYYYMMDD>.<seq> form is only "
                    f"read, never written"
                )
            label = DateLabel.from_stamp(override)
        else:
            clock = now if now is not None else datetime.now(UTC)
            label = DateLabel.from_stamp(clock.astimezone(UTC).strftime("%Y%m%d%H%M"))
        logger.info("allocated release label %s", label)
        return label
