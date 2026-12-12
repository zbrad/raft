"""Keyword arguments spelled as long command-line options, for the git and gh runs."""

from collections.abc import Mapping
from typing import TypeAlias

# A keyword option's value: True -> --name, False -> left out, else --name=<value>.
CliOption: TypeAlias = str | int | bool


class CliOptions:
    """Spells keyword arguments as long options; GitRepo and GhCli share it."""

    @staticmethod
    def to_args(options: Mapping[str, CliOption]) -> list[str]:
        """Long options from keyword arguments, in the order given.

        format="%cd" -> --format=%cd, list=True -> --list, a False value is left out,
        and underscores become hyphens (max_count=1 -> --max-count=1).
        """
        args = []
        for name, value in options.items():
            flag = "--" + name.replace("_", "-")
            if value is True:
                args.append(flag)
            elif value is not False:
                args.append(f"{flag}={value}")
        return args
