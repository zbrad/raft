"""A release label: the UTC stamp <YYYYMMDDhhmm>, or the older <YYYYMMDD>[.<seq>].

Port of tuned-common.sh: gpu_tuned_valid_date and gpu_tuned_label_seq, as a value type,
so callers pass a validated label instead of splitting "20261210.1" themselves.

The stamp form (user decision 2026-12-15, docs/VERSIONING.md) is one 12-digit number,
the UTC date and 24-hour time the label was assigned. It is a single segment because
PEP 440 drops leading zeros from a numeric local-version segment: a separate ".0530"
would read ".530" in a wheel. Every stamp ranks above every older <day>[.<seq>] label,
as it does under PEP 440 (its first local segment is 12 digits against 8); stamps exist
only from the cutover on, so that is also their real order.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date
from functools import total_ordering

logger = logging.getLogger(__name__)

_DATE_RE = re.compile(r"^[1-9][0-9]{7}$")
_SEQ_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_STAMP_RE = re.compile(r"^[1-9][0-9]{11}$")
_TIME_RE = re.compile(r"^([01][0-9]|2[0-3])[0-5][0-9]$")


@total_ordering
@dataclass(frozen=True)
class DateLabel:
    """A build's label; str() is the label text.

    The stamp form has <time> (hhmm, UTC, 24-hour) and sequence 0: DateLabel("20261215",
    time="2147") is "202612152147". The older form has no time; its sequence 0 is
    written as the bare date: DateLabel("20261210", 0) is "20261210".
    """

    day: str
    seq: int = 0
    time: str = ""

    def __post_init__(self) -> None:
        """Raises ValueError for a day that is not a real date, a negative sequence,
        a time that is not hhmm on the 24-hour clock, or a stamp with a sequence."""
        if not self.valid_date(self.day):
            raise ValueError(f"{self.day!r} is not a valid YYYYMMDD date")
        if self.seq < 0:
            raise ValueError(f"sequence {self.seq} is negative")
        if self.time:
            if _TIME_RE.match(self.time) is None:
                raise ValueError(f"{self.time!r} is not an hhmm time (00:00 to 23:59)")
            if self.seq:
                raise ValueError("a stamp label carries no sequence")

    def __str__(self) -> str:
        """The label text: the stamp, the bare day for sequence 0, else <day>.<seq>."""
        if self.time:
            return f"{self.day}{self.time}"
        return self.day if self.seq == 0 else f"{self.day}.{self.seq}"

    def __lt__(self, other: object) -> bool:
        """Stamps above every older label; then by day, time and sequence."""
        if not isinstance(other, DateLabel):
            return NotImplemented
        return self.sort_key() < other.sort_key()

    @property
    def is_stamp(self) -> bool:
        """Whether this is the <YYYYMMDDhhmm> form."""
        return bool(self.time)

    def sort_key(self) -> tuple[int, str, str, int]:
        """(form, day, time, sequence): form 1 for a stamp, 0 for the older label."""
        return (1 if self.time else 0, self.day, self.time, self.seq)

    @staticmethod
    def valid_date(text: str) -> bool:
        """An 8-digit real calendar date that does not start with 0."""
        if _DATE_RE.match(text) is None:
            return False
        try:
            date(int(text[:4]), int(text[4:6]), int(text[6:]))
        except ValueError:
            return False
        return True

    @classmethod
    def valid_stamp(cls, text: str) -> bool:
        """A 12-digit <YYYYMMDDhhmm>: a real date and a 24-hour time."""
        return (
            _STAMP_RE.match(text) is not None
            and cls.valid_date(text[:8])
            and _TIME_RE.match(text[8:]) is not None
        )

    @classmethod
    def from_stamp(cls, text: str) -> "DateLabel":
        """The label of a 12-digit stamp.

        Raises:
            ValueError: not a valid <YYYYMMDDhhmm>.
        """
        if not cls.valid_stamp(text):
            raise ValueError(f"{text!r} is not a <YYYYMMDDhhmm> stamp")
        return cls(text[:8], 0, text[8:])

    @classmethod
    def parse(cls, text: str) -> "DateLabel":
        """Read label text: a <YYYYMMDDhhmm> stamp, <day>, or <day>.<seq> with a
        canonical non-zero seq.

        "20261210.0" is refused: sequence 0 is only ever written as the bare day.

        Raises:
            ValueError: anything else.
        """
        if len(text) == 12 and "." not in text:
            return cls.from_stamp(text)
        day, dot, seq = text.partition(".")
        if dot and (_SEQ_RE.match(seq) is None or seq == "0"):
            raise ValueError(
                f"{text!r} is not a <YYYYMMDDhhmm> or <YYYYMMDD>[.<seq>] label"
            )
        return cls(day, int(seq) if dot else 0)
