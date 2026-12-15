"""Reading and ranking native release tags, and the release-tag check.

Port of gpu_tuned_native_tag_fields, gpu_tuned_newest_release_tag and
gpu_tuned_check_release_tag from tuned-common.sh (2026-12-12), one grammar for all
three:

    v26.12.0-202612152147-gb10-cu134        26.12.0 202612152147 0 gb10 cu134
    v1.0.0-20261115.1-gb10-cu134            1.0.0 20261115 1 gb10 cu134
    v0.20261011.0-gb10-cu134                0 20261011 0 gb10 cu134

The first is the UTC stamp form (2026-12-15, docs/VERSIONING.md): its date field is the
12-digit stamp and its sequence is always 0. An impossible date or time reads as no tag.
Ranking is by upstream version (each part a number), then the label (every stamp above
every older <date>.<seq>, as DateLabel orders them), never list order; ties keep the
first tag listed, as bash did. The SemVer form and its release/dev channels (2026-11-16) were dropped on
2026-12-12 (user decision); no release ever used them.
"""

from logging import getLogger
from re import escape, fullmatch
from typing import NamedTuple, Optional

from tuned_common.build_target import BuildTarget
from tuned_common.date_label import DateLabel
from tuned_common.release_label import ReleaseLabel

logger = getLogger(__name__)

_V0 = r"v0\.([1-9][0-9]{7})\.(0|[1-9][0-9]*)-([a-z][a-z0-9]*(-[a-z0-9]+)*)-(cu[0-9]+)"
_STAMPED = (
    r"v((0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){0,3})-([1-9][0-9]{11})-"
    r"([a-z][a-z0-9]*(-[a-z0-9]+)*)-(cu[0-9]+)"
)
_VERSIONED = (
    r"v((0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){0,3})-([1-9][0-9]{7})\.(0|[1-9][0-9]*)-"
    r"([a-z][a-z0-9]*(-[a-z0-9]+)*)-(cu[0-9]+)"
)


class _Fields(NamedTuple):
    """The parts of a dated native tag."""

    version: str
    date: str
    seq: str
    variant: str
    cuda: str

    def line(self) -> str:
        """The space-separated line gpu_tuned_native_tag_fields prints."""
        return " ".join(self)


class NativeTag:
    """The native tag grammar: its fields, the newest of a list, the release check."""

    @staticmethod
    def fields(tag: str) -> Optional[_Fields]:
        """The fields of a dated native tag, or None for anything else."""
        found: Optional[_Fields] = None
        if (stamped := fullmatch(_STAMPED, tag)) is not None:
            if not DateLabel.valid_stamp(stamped.group(5)):
                return None
            return _Fields(
                stamped.group(1),
                stamped.group(5),
                "0",
                stamped.group(6),
                stamped.group(8),
            )
        if (v0 := fullmatch(_V0, tag)) is not None:
            found = _Fields("0", v0.group(1), v0.group(2), v0.group(3), v0.group(5))
        elif (versioned := fullmatch(_VERSIONED, tag)) is not None:
            found = _Fields(
                versioned.group(1),
                versioned.group(5),
                versioned.group(6),
                versioned.group(7),
                versioned.group(9),
            )
        if found is None or not DateLabel.valid_date(found.date):
            return None
        return found

    @staticmethod
    def newest(
        tags: list[str], variant: str, cuda: str
    ) -> tuple[Optional[str], Optional[str]]:
        """(the newest tag for <variant> <cuda>, a note to show), (None, None) if none.

        A pre-date tag (v<ver>-<variant>-<cuda>[-g<sha>]) is used only when no dated
        tag for that variant and toolkit exists at all, with a note.

        Raises:
            ValueError: a bad variant or toolkit tag.
        """
        if (
            not BuildTarget.valid_variant(variant)
            or "\n" in variant
            or fullmatch(r"cu[0-9]+", cuda) is None
        ):
            raise ValueError(f"need <variant> <cuNNN>, got '{variant}' '{cuda}'")
        legacy_re = rf"v[0-9].*-{escape(variant)}-{escape(cuda)}(-g[0-9a-f]+)?"
        best: Optional[str] = None
        best_key = ""
        legacy: Optional[str] = None
        dated = False
        for tag in tags:
            found = NativeTag.fields(tag)
            if found is not None:
                if (found.variant, found.cuda) != (variant, cuda):
                    continue
                dated = True
                key = NativeTag._rank(found)
                if best is None or key > best_key:
                    best, best_key = tag, key
            elif legacy is None and fullmatch(legacy_re, tag) is not None:
                legacy = tag
        if best is not None:
            return best, None
        if legacy is not None and not dated:
            note = (
                f"NOTE: no date-label {variant}-{cuda} release exists; using the "
                f"older-form tag {legacy}."
            )
            return legacy, note
        return None, None

    @staticmethod
    def release_tag_problem(tag: str) -> tuple[bool, str]:
        """(acceptable, message): a release tag must carry the date label.

        message is "" for a dated tag.
        """
        if ReleaseLabel.date_label(tag) is not None:
            return True, ""
        return False, (
            f"ERROR: gpu_tuned_check_release_tag: release tag '{tag}' carries no date "
            "label. Native tags are v<upstream-version>-<YYYYMMDDhhmm>-<variant>-"
            "cu<cuda>, or the older v<upstream-version>-<YYYYMMDD>.<seq>-<variant>-"
            "cu<cuda> and v0.<YYYYMMDD>.<seq>-<variant>-cu<cuda> "
            "(gpu_tuned_native_tag); wheel tags end <variant>.cu<cuda>.<YYYYMMDDhhmm>"
            ", or the older <variant>.cu<cuda>.<YYYYMMDD>[.<seq>] "
            "(docs/ARCHITECTURE.md E2)."
        )

    @staticmethod
    def _rank(found: _Fields) -> str:
        """bash's ranking key: 4 version parts, then the label: form (1 for a stamp,
        0 for the older <date>.<seq>), date or stamp, sequence."""
        parts = [*found.version.split("."), "0", "0", "0", "0"]
        version_key = "".join(f"{int(p):012d}" for p in parts)[:48]
        form = 1 if len(found.date) == 12 else 0
        return f"{version_key} {form} {found.date:<12} {int(found.seq):012d}"
