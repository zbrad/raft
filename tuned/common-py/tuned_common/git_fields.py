"""Named git format fields: a dataclass declares the fields it wants, by name.

A record type marks each field with the git format code that fills it:

    @dataclass(frozen=True)
    class CommitInfo:
        sha: str = GitFields.field("%H")
        subject: str = GitFields.field("%s")

GitFields.format_of(CommitInfo) is "%H%x00%s" (NUL-separated, so a subject may hold
any text) and GitFields.parse(CommitInfo, output) builds the instance. Callers read
attributes instead of positional format codes and split output.
"""

import logging
from dataclasses import Field, field, fields, is_dataclass
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

_META_KEY = "git_format"
_SEPARATOR = "%x00"

T = TypeVar("T")


class GitFields:
    """Builds a git --format from a record dataclass and reads output back into it."""

    @staticmethod
    def field(code: str) -> Any:
        """A dataclass field filled by git format code <code> (e.g. "%H", "%cd")."""
        return field(default="", metadata={_META_KEY: code})

    @staticmethod
    def _git_fields(record_type: type) -> list[Field]:
        """The record's fields that carry a git format code, in declaration order.

        Raises:
            TypeError: <record_type> is not a dataclass or declares no git fields.
        """
        if not is_dataclass(record_type):
            raise TypeError(f"{record_type!r} is not a dataclass")
        marked = [f for f in fields(record_type) if _META_KEY in f.metadata]
        if not marked:
            raise TypeError(f"{record_type.__name__} declares no GitFields.field")
        return marked

    @classmethod
    def format_of(cls, record_type: type) -> str:
        """The --format value for <record_type>: its codes joined by %x00."""
        return _SEPARATOR.join(
            f.metadata[_META_KEY] for f in cls._git_fields(record_type)
        )

    @classmethod
    def parse(cls, record_type: type[T], text: str) -> T:
        """An instance of <record_type> from one record of git output.

        Raises:
            ValueError: the output has a different number of fields.
        """
        names = [f.name for f in cls._git_fields(record_type)]
        values = text.split("\0")
        if len(values) != len(names):
            raise ValueError(
                f"{record_type.__name__}: expected {len(names)} fields from git, "
                f"got {len(values)}"
            )
        return record_type(**dict(zip(names, values)))
