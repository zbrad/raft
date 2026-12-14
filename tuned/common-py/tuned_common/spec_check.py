"""Whether a version satisfies a requirement spec, as a given venv's pip reads it.

Run as a script by the interpreter under test, never imported from tuned_common: it uses
the packaging copy that interpreter's pip vendors, so the answer is the one that pip
would give, with every specifier pip supports, in any venv that has pip. Pre-releases
count as versions. It replaced the heredoc in gpu_tuned_spec_allows on 2026-12-12.

Usage: <python> -W ignore - <requirement-spec> <version> < spec_check.py
(on stdin, as tuned-common.sh feeds it, so the interpreter's sys.path is its own)
rc 0 allowed, 1 not allowed, 2 the spec cannot be read, 64 misuse.
"""

from sys import argv
from sys import exit as sys_exit
from sys import stderr

from pip._vendor.packaging.requirements import Requirement  # this pip's own copy


class SpecCheck:
    """Asks the interpreter's own pip whether a version fits a requirement."""

    @staticmethod
    def main(args: list[str]) -> int:
        """0 when <version> satisfies <requirement-spec>, 1 when not, 2 unreadable."""
        if len(args) != 2:
            stderr.write("usage: spec_check.py <requirement-spec> <version>\n")
            return 64
        spec, version = args
        try:
            requirement = Requirement(spec)
        except Exception as error:  # any parse failure pip's packaging raises
            stderr.write(f"ERROR: cannot read the requirement spec {spec!r}: {error}\n")
            return 2
        return 0 if requirement.specifier.contains(version, prereleases=True) else 1


if __name__ == "__main__":
    sys_exit(SpecCheck.main(argv[1:]))
