"""A release date label, <YYYYMMDD>[.<seq>] (docs/VERSIONING.md).

Port of tuned-common.sh: gpu_tuned_valid_date and gpu_tuned_label_seq, as a value type,
so callers pass a validated label instead of splitting "20261210.1" themselves.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date

logger = logging.getLogger(__name__)

_DATE_RE = re.compile(r"^[1-9][0-9]{7}$")
_SEQ_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")


@dataclass(frozen=True, order=True)
class DateLabel:
    """A build's UTC commit day and its sequence that day; str() is the label text.

    Sequence 0 is written as the bare date: DateLabel("20261210", 0) is "20261210".
    """

    day: str
    seq: int = 0

    def __post_init__(self) -> None:
        """Raises ValueError for a day that is not a real date, or a negative sequence."""
        if not self.valid_date(self.day):
            raise ValueError(f"{self.day!r} is not a valid YYYYMMDD date")
        if self.seq < 0:
            raise ValueError(f"sequence {self.seq} is negative")

    def __str__(self) -> str:
        """The label text: the bare day for sequence 0, else <day>.<seq>."""
        return self.day if self.seq == 0 else f"{self.day}.{self.seq}"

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
    def parse(cls, text: str) -> "DateLabel":
        """Read label text: <day>, or <day>.<seq> with a canonical non-zero seq.

        "20261210.0" is refused: sequence 0 is only ever written as the bare day.

        Raises:
            ValueError: anything else.
        """
        day, dot, seq = text.partition(".")
        if dot and (_SEQ_RE.match(seq) is None or seq == "0"):
            raise ValueError(f"{text!r} is not a <YYYYMMDD>[.<seq>] label")
        return cls(day, int(seq) if dot else 0)
