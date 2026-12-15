"""The check that a wheel's file name carries the date-form local version.

Port of gpu_tuned_check_wheel_label from tuned-common.sh (2026-12-12), with its
messages: <public>+[<scm>.]<variant>.cu<cuda>.<YYYYMMDDhhmm> (the UTC stamp, 2026-12-15),
or the older <public>+[<scm>.]<variant>.cu<cuda>.<YYYYMMDD>[.<seq>], with a real calendar
date (docs/VERSIONING.md). It reads the file NAME only, so it runs before anything is
uploaded. The retired <variant>.cu<cuda>.tuning.<N> counter is refused like any other
label (its allow flag was removed 2026-12-12).

Since 2026-12-13 also gpu_tuned_wheel_version (version): the version segment of a wheel
file name, for tuned/package.py and the bridge.
"""

from logging import getLogger
from re import DOTALL, fullmatch, match
from typing import Optional

from tuned_common.date_label import DateLabel

logger = getLogger(__name__)

_FN = "gpu_tuned_check_wheel_label"
_PARTS = r"([a-z][a-z0-9]*\.)*[a-z][a-z0-9]*\.cu[0-9]+\."


class WheelLabel:
    """Whether a wheel file name may be published."""

    @staticmethod
    def problem(path: str) -> tuple[bool, str]:
        """(acceptable, message); message is "" for a good dated label."""
        name = WheelLabel._basename(path)
        wheel = fullmatch(r"[A-Za-z0-9_.]+-([^-]+)-.+\.whl", name, DOTALL)
        if wheel is None:
            return False, f"ERROR: {_FN}: '{name}' is not a wheel file name."
        version = wheel.group(1)
        if "+" not in version:
            return False, (
                f"ERROR: {_FN}: {name} has no local version label "
                "(+<variant>.cu<cuda>.<YYYYMMDD>); refusing to publish an unlabelled "
                "build."
            )
        local = version.split("+", 1)[1]
        stamped = fullmatch(rf"{_PARTS}([1-9][0-9]{{11}})", local)
        if stamped is not None:
            stamp = stamped.group(2)
            if DateLabel.valid_stamp(stamp):
                return True, ""
            return False, (
                f"ERROR: {_FN}: {name} carries {stamp}, which is not a real UTC "
                "<YYYYMMDDhhmm> stamp (24-hour clock)."
            )
        dated = fullmatch(rf"{_PARTS}([1-9][0-9]{{7}})(\.(0|[1-9][0-9]*))?", local)
        if dated is not None:
            day = dated.group(2)
            if DateLabel.valid_date(day):
                return True, ""
            return False, (
                f"ERROR: {_FN}: {name} carries {day}, which is not a real calendar "
                "date."
            )
        return False, (
            f"ERROR: {_FN}: {name} local version '{local}' is not "
            "<variant>.cu<cuda>.<YYYYMMDDhhmm> or the older "
            "<variant>.cu<cuda>.<YYYYMMDD>[.<seq>] (docs/VERSIONING.md)."
        )

    @staticmethod
    def version(path: str, prefix: str) -> tuple[Optional[str], str]:
        """(version, "") or (None, the ERROR line): the segment after "<prefix>-".

        <prefix> is a regular expression, inlined unescaped as bash's sed did; the
        fleet's package names (letters, digits, underscores) read the same either way.
        """
        name = WheelLabel._basename(path)
        found = match(rf"{prefix}-([^-]+)-", name)
        if found is None:
            return None, (
                f"ERROR: gpu_tuned_wheel_version: could not extract a version from "
                f"'{name}' (expected it to start with '{prefix}-')."
            )
        return found.group(1), ""

    @staticmethod
    def _basename(path: str) -> str:
        """What the basename command prints: trailing slashes dropped first."""
        stripped = path.rstrip("/")
        if not stripped:
            return "/" if path else ""
        return stripped.rsplit("/", 1)[-1]
