"""Strict reader for the shared KEY="value" data files (devices/*.conf, toolkits/*.env).

Python must not run these files through a shell, so this reads the one form they use and
refuses anything else, rather than half-understanding shell. Since 2026-12-11 the bash
library reads the toolkit files through it too (gpu_tuned_load_toolkit); consumers'
env.sh still source their devices/<variant>.conf.
"""

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_LINE_RE = re.compile(r'^([A-Z][A-Z0-9_]*)=(?:"([^"$`\\]*)"|([A-Za-z0-9_./:+-]*))$')


class EnvFile:
    """Parses a data file of comments, blank lines and KEY="value" assignments."""

    @staticmethod
    def read(path: Path) -> dict[str, str]:
        """Return the file's assignments in order.

        Args:
            path: the .conf or .env file.

        Returns:
            KEY -> value. A later assignment of the same key wins, as in bash.

        Raises:
            ValueError: a line is not a comment, blank, or a plain assignment (no
                expansion, command substitution, escapes or arrays).
        """
        return EnvFile.parse(path.read_text(encoding="utf-8"), str(path))

    @staticmethod
    def parse(text: str, origin: str) -> dict[str, str]:
        """Return the assignments in <text>, read as EnvFile.read reads a file.

        Args:
            text: the file's content.
            origin: what to name in an error (a path, or <commit>:<path>).

        Raises:
            ValueError: as EnvFile.read.
        """
        values: dict[str, str] = {}
        for number, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            match = _LINE_RE.match(line)
            if match is None:
                raise ValueError(
                    f'{origin}:{number}: not a plain KEY="value" assignment: {raw!r}'
                )
            quoted, bare = match.group(2), match.group(3)
            values[match.group(1)] = quoted if quoted is not None else bare
        logger.debug("read %d keys from %s", len(values), origin)
        return values
