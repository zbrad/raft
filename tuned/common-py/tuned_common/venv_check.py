"""Read-only checks of a build venv and what pip installed in it.

Port of gpu_tuned_verify_venv, gpu_tuned_audit_pinned and gpu_tuned_audit_stray from
tuned-common.sh (2026-12-12). The checks and the wording are the bash functions':

- verify: refuse a venv copied from another checkout (bin/pip's shebang points outside
  it), a stale <repo-root>/*.egg-info whose version differs from what this venv's pip
  reports, and a build/**/CMakeCache.txt (outside _deps/) naming another source tree;
- pinned: each package's installed version, warning when a tuned build's tag is missing;
- stray: warn about packages that should not be installed at all;
- setuptools_minimum: the venv's own setuptools is at least the minimum, compared by
  `sort -V -C` as bash compared it (gpu_tuned_check_venv_setuptools, 2026-12-14);
- resolution: each tool the active venv provides is the one the shell resolves
  (gpu_tuned_check_venv_resolution, 2026-12-14; the shell's `command -v` answers are
  passed in, since only the shell knows them).

Lines come back as (stream, text) pairs, in order, so the caller can keep stdout and
stderr interleaved as bash printed them. Paths are compared as given, not resolved.

Two differences from bash, both at the edges: a directory named CMakeCache.txt is
skipped silently (bash's sed printed a read error), and every malformed file is read as
text with undecodable bytes replaced.
"""

from glob import escape, glob
from logging import getLogger
from os import X_OK, access, scandir
from os.path import exists
from pathlib import Path
from subprocess import DEVNULL, PIPE
from subprocess import run as run_process
from typing import Iterator, Optional

logger = getLogger(__name__)

OUT = "stdout"
ERR = "stderr"

Lines = list[tuple[str, str]]


class VenvCheck:
    """Checks a build venv and its installed packages the way tuned-common.sh did."""

    @staticmethod
    def verify(venv_dir: str, repo_root: str) -> Optional[str]:
        """None when the venv and the checkout belong together, else the error."""
        shebang = VenvCheck._shebang(Path(f"{venv_dir}/bin/pip"))
        if not shebang or not shebang.startswith(f"{venv_dir}/"):
            shown = shebang or "<unreadable>"
            return (
                f"{venv_dir}/bin/pip's shebang ('{shown}') does not resolve inside "
                f"{venv_dir} -- this venv looks copied from another repo. Delete and "
                f"rebuild: rm -rf {venv_dir}"
            )
        pip = [f"{venv_dir}/bin/pip"]
        # glob, not Path.glob: like bash's *.egg-info it skips hidden names
        for shown in sorted(glob(f"{escape(repo_root)}/*.egg-info")):
            egg_dir = Path(shown)
            if not egg_dir.is_dir():
                continue
            name = egg_dir.name[: -len(".egg-info")]
            egg = VenvCheck._first_field(egg_dir / "PKG-INFO", "Version: ")
            installed = VenvCheck.installed_version(pip, name)
            if egg and installed and egg != installed:
                return (
                    f"{shown}/PKG-INFO's Version ({egg}) does not match {venv_dir}'s "
                    f"installed {name} ({installed}) -- stale metadata, likely left "
                    f"over from a different/deleted venv. Delete it: rm -rf {shown}"
                )
        for cache in VenvCheck._find_caches(f"{repo_root}/build"):
            home = VenvCheck._all_fields(Path(cache), "CMAKE_HOME_DIRECTORY:INTERNAL=")
            if home and home != repo_root:
                return (
                    f"{cache}'s CMAKE_HOME_DIRECTORY ({home}) does not match this repo "
                    f"({repo_root}) -- this build/ dir looks copied from another repo. "
                    f"Delete it: rm -rf {repo_root}/build"
                )
        return None

    @staticmethod
    def pinned(pip_cmd: str, specs: list[str]) -> Lines:
        """Report lines for <pkg>=<expected-tag> specs (warnings, never a failure)."""
        lines: Lines = []
        for spec in specs:
            pkg = spec.split("=", 1)[0]
            tag = spec.split("=", 1)[1] if "=" in spec else spec
            installed = VenvCheck.installed_version(pip_cmd.split(), pkg)
            if not installed:
                lines.append((OUT, f"  {pkg}: not installed"))
            elif tag not in installed:
                lines.append(
                    (
                        ERR,
                        f"WARNING: gpu_tuned_audit_pinned: {pkg} {installed} does not "
                        f"carry expected tag '{tag}' -- a non-tuned build may have "
                        "silently replaced it.",
                    )
                )
            else:
                lines.append((OUT, f"  {pkg}: {installed} (OK)"))
        return lines

    @staticmethod
    def stray(pip_cmd: str, packages: list[str]) -> Lines:
        """A warning for each named package that is installed at all."""
        lines: Lines = []
        for pkg in packages:
            installed = VenvCheck.installed_version(pip_cmd.split(), pkg)
            if installed:
                lines.append(
                    (
                        ERR,
                        f"WARNING: gpu_tuned_audit_stray: {pkg} {installed} is "
                        "installed but isn't part of this fleet's dependency chain -- "
                        f"consider: {pip_cmd} uninstall {pkg}",
                    )
                )
        return lines

    @staticmethod
    def setuptools_minimum(venv_dir: str, minimum: str) -> tuple[int, Lines]:
        """The package-time gate (H10): <venv_dir>'s setuptools is at least <minimum>.

        Reads the venv's own bin/python (executable, as test -x), its stderr dropped.
        The order is GNU `sort -V -C` on "<minimum>\n<have>", so an empty or odd
        version compares as bash compared it.
        """
        python = f"{venv_dir}/bin/python"
        if not access(python, X_OK):
            return 1, [
                (
                    ERR,
                    f"ERROR: no build venv python at {python}; the setuptools minimum "
                    "cannot be checked.",
                )
            ]
        code = "import setuptools; print(setuptools.__version__)"
        try:
            done = run_process(
                [python, "-c", code], stdout=PIPE, stderr=DEVNULL, check=False
            )
            ok = done.returncode == 0
        except OSError:
            ok = False
        if not ok:
            return 1, [
                (ERR, f"ERROR: the build venv {venv_dir} has no importable setuptools.")
            ]
        have = done.stdout.decode(errors="surrogateescape").rstrip("\n")
        order = f"{minimum}\n{have}\n".encode(errors="surrogateescape")
        if run_process(["sort", "-V", "-C"], input=order, check=False).returncode:
            return 1, [
                (
                    ERR,
                    f"ERROR: the build venv {venv_dir} has setuptools {have}, older "
                    f"than the minimum {minimum} (rebuild with GPU_TUNED_CLEAN_VENV=1 "
                    "or run build.sh again).",
                )
            ]
        return 0, [(OUT, f"build venv setuptools {have} (minimum {minimum})")]

    @staticmethod
    def resolution(venv: str, resolved: list[str]) -> tuple[int, Lines]:
        """H11: each <tool>=<path> the shell resolved is <venv>/bin/<tool>.

        Only tools the venv has (bin/<tool> exists, following links, as test -e) are
        checked; each other one is an error line, then one hint line, rc 1. No venv
        (<venv> empty) is rc 0 with nothing printed.
        """
        if not venv:
            return 0, []
        lines: Lines = []
        for pair in resolved:
            tool, got = pair.split("=", 1)
            want = f"{venv}/bin/{tool}"
            if exists(want) and got != want:
                lines.append(
                    (
                        ERR,
                        f"ERROR: {tool} resolves to {got or 'nothing'}, not the build "
                        f"venv's {want}.",
                    )
                )
        if lines:
            hint = (
                "  The build venv's bin must come first on PATH (is another venv or a "
                "host tool ahead of it?)."
            )
            return 1, [*lines, (ERR, hint)]
        return 0, [(OUT, f"build venv tools resolve to {venv}/bin")]

    @staticmethod
    def installed_version(pip: list[str], package: str) -> str:
        """`<pip> show <package>`'s Version lines, "" when it is not installed.

        Like `pip show ... 2>/dev/null | sed -n 's/^Version: //p'`: every Version line
        (one per package shown), trailing newlines dropped; a pip that cannot run is
        the same as a package that is not there.
        """
        try:
            shown = run_process(
                [*pip, "show", package], stdout=PIPE, stderr=DEVNULL, check=False
            ).stdout.decode("utf-8", "replace")
        except OSError:
            return ""
        values = [
            line[len("Version: ") :]
            for line in shown.split("\n")
            if line.startswith("Version: ")
        ]
        return "\n".join(values).rstrip("\n")

    @staticmethod
    def _shebang(path: Path) -> str:
        """The interpreter of <path>'s #! line, "" when there is none or no file."""
        try:
            with path.open("rb") as stream:
                first = stream.readline().decode("utf-8", "replace").rstrip("\n")
        except OSError:
            return ""
        return first[2:] if first.startswith("#!") else ""

    @staticmethod
    def _first_field(path: Path, prefix: str) -> str:
        """The rest of the first line of <path> that starts with <prefix>, or ""."""
        values = VenvCheck._fields(path, prefix)
        return values[0] if values else ""

    @staticmethod
    def _all_fields(path: Path, prefix: str) -> str:
        """Every such line's rest, newline-joined (sed -n 's/^prefix//p')."""
        return "\n".join(VenvCheck._fields(path, prefix)).rstrip("\n")

    @staticmethod
    def _fields(path: Path, prefix: str) -> list[str]:
        """The rest of each line of <path> starting with <prefix>; [] if unreadable."""
        try:
            text = path.read_bytes().decode("utf-8", "replace")
        except OSError:
            return []
        return [
            line[len(prefix) :] for line in text.split("\n") if line.startswith(prefix)
        ]

    @staticmethod
    def _find_caches(top: str) -> Iterator[str]:
        """CMakeCache.txt paths under <top>, outside any _deps/, in `find` order.

        Depth-first in directory order, entering a directory where it is listed,
        never following a symlink, not even <top> itself (find -P): what `find <top>
        -name CMakeCache.txt -not -path '*/_deps/*'` prints. So a build/ that is a
        symlink is not looked into, as in bash.
        """
        if Path(top).is_symlink():
            return
        yield from VenvCheck._walk(top)

    @staticmethod
    def _walk(top: str) -> Iterator[str]:
        """_find_caches below a directory that is not a symlink."""
        try:
            entries = list(scandir(top))
        except OSError:
            return
        for entry in entries:
            path = f"{top}/{entry.name}"
            if entry.name == "CMakeCache.txt" and "/_deps/" not in path:
                yield path
            if entry.is_dir(follow_symlinks=False):
                yield from VenvCheck._walk(path)
