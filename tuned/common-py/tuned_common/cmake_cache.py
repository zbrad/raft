"""Checks on what CMake resolved: the cache of a build tree and an explicit _DIR pin.

Port of gpu_tuned_assert_cmake_cache_consistent, gpu_tuned_verify_pin_honored and
gpu_tuned_verify_no_pip_cmake_deps (with its helper gpu_tuned__nvtx3_from_pip), phase 3
slice 7, 2026-12-12. Each answers as the bash function did; the comments above those
functions in tuned-common.sh are the specification. Since 2026-12-12 (user: "we should be
able to glob in python just as well") gpu_tuned_cmake_ignore_pip_prefixes is here too
(ignored_pip_prefixes), with bash's glob rules, and since 2026-12-13 (user: "convert
gpu_tuned_warn_pip_cmake_packages") the warning about clashing wheels (clashing_wheels,
clash_warning).
"""

from locale import strxfrm
from os import listdir
from os.path import exists, isdir, lexists
from pathlib import Path
from re import compile as re_compile
from re import error as RegexError
from re import search
from typing import Callable, Optional

from tuned_common.loader_check import LoaderCheck

_CONFLICT_RE = "^(librmm|rapids_logger|libkvikio|libraft|libcuvs)"
_ENTRY_RE = re_compile(r"^[A-Za-z0-9_]+_(DIR|ROOT):[A-Z]+=")
_SKIPPED_RE = re_compile(r"^(CMAKE_|SWIG_DIR:)")
_NVTX3_RE = re_compile(r"^nvtx3_DIR:[A-Z]+=")

_NVTX3_NOTE = [
    "  nvtx3: this is NOT the tuned copy. The fleet fetches nvtx3 at the pinned "
    "rapids-cmake, builds and tests against",
    "  that copy and ships it in the package. The wheel's copy is unpinned, untested "
    "here and unaligned with the rest of",
    "  the tree; an equal version number (both 3.2.0 when this was written) does not "
    "show the contents match.",
]
_REMEDY = (
    "  Remove the wheel (see gpu_tuned_warn_pip_cmake_packages) and reconfigure "
    "with -U<var> for each entry above."
)


class CMakeCache:
    """What a CMake build tree resolved, checked against what was intended."""

    @staticmethod
    def lines(cache: Path) -> list[str]:
        """The cache's lines, as sed reads them (an unterminated last line counts)."""
        text = cache.read_bytes().decode("utf-8", "replace")
        lines = text.split("\n")
        if lines[-1] == "":
            lines.pop()
        return lines

    @staticmethod
    def value(lines: list[str], key: str) -> str:
        """The first <key>=<value> line's value ("" when absent): sed -n 's/^K=//p'."""
        prefix = f"{key}="
        for line in lines:
            if line.startswith(prefix):
                return line[len(prefix) :]
        return ""

    @staticmethod
    def inconsistency(build_dir: str, cuda_home: str, source_dir: str) -> Optional[str]:
        """Why <build_dir>'s cache belongs to another toolkit or source tree, or None.

        No cache yet is consistent. A cache that does not record the compiler or the
        source tree is not judged on that key.
        """
        cache = f"{build_dir}/CMakeCache.txt"
        if not Path(cache).is_file():
            return None
        lines = CMakeCache.lines(Path(cache))
        compiler = CMakeCache.value(lines, "CMAKE_CUDA_COMPILER:FILEPATH")
        if compiler and compiler != f"{cuda_home}/bin/nvcc":
            return (
                f"ERROR: {cache} was configured with {compiler}, but "
                f"CUDA_HOME={cuda_home}. Remove that tree first: rm -rf {build_dir}"
            )
        home = CMakeCache.value(lines, "CMAKE_HOME_DIRECTORY:INTERNAL")
        if home and home != source_dir:
            return (
                f"ERROR: {cache} was configured for source tree {home}, not "
                f"{source_dir} -- looks copied from another checkout. Remove that "
                f"tree first: rm -rf {build_dir}"
            )
        return None

    @staticmethod
    def pin_override(package: str, pinned: str, actual: str) -> Optional[list[str]]:
        """The error lines when CMake did not use the pinned directory, else None.

        Compared as `readlink -f` prints them, so a symlink to the pin passes. A pin
        to a path that does not exist fails (user, 2026-12-12: "a pin to a
        non-existent path should fail"); bash compared two such paths as equal when
        their directories were missing too. Nothing pinned is nothing to check.
        """
        if not pinned:
            return None
        if not exists(pinned):
            return [
                f'ERROR: explicit -D{package}_DIR="{pinned}" does not exist, so CMake '
                "cannot have used it",
                f'  (it resolved {package} to "{actual}"). Fix the pin: it must name '
                "an existing directory.",
            ]
        if CMakeCache._readlink_f(pinned) == CMakeCache._readlink_f(actual):
            return None
        return [
            f'ERROR: explicit -D{package}_DIR="{pinned}" was silently overridden by '
            "CMake",
            f'  (actually resolved to "{actual}"). This means CUDA_HOME\'s own bundled',
            f"  {package} failed CMake's version check (PACKAGE_FIND_VERSION) and was "
            "rejected --",
            "  CMake does not surface this as its own warning or error, it just "
            "searches",
            "  elsewhere. Upgrade to a newer CUDA_HOME toolkit, or investigate why the "
            "pin",
            "  failed, rather than trusting whatever CMake's fallback search happened "
            "to find.",
        ]

    @staticmethod
    def ignored_pip_prefixes(home: str, virtual_env: str) -> list[str]:
        """gpu_tuned_cmake_ignore_pip_prefixes: the pip prefixes a build must not search.

        Each <home>/.local/lib/python*/site-packages (then, with <virtual_env>, its
        lib/python*/site-packages) that is a directory, followed by each package
        directory in it that ships CMake config: anything named lib*/cmake or
        share/cmake, a file or a broken symlink included, as compgen -G saw it.

        Globbed as bash did: names starting with "." are skipped, symlinks to
        directories are followed, and each level is sorted with the process's
        LC_COLLATE (strxfrm), so the caller sets the locale from the environment. An
        unreadable directory lists nothing. A missing <home> or <virtual_env> adds
        nothing.
        """
        roots = [f"{home}/.local/lib"] if home else []
        if virtual_env:
            roots.append(f"{virtual_env}/lib")
        prefixes = []
        for root in roots:
            for python in CMakeCache._glob(
                root, lambda name: name.startswith("python")
            ):
                site = f"{root}/{python}/site-packages"
                if not isdir(site):
                    continue
                prefixes.append(site)
                for name in CMakeCache._glob(site, lambda name: True):
                    package = f"{site}/{name}"
                    if isdir(package) and CMakeCache._ships_cmake(package):
                        prefixes.append(package)
        return prefixes

    @staticmethod
    def _glob(directory: str, wanted: Callable[[str], bool]) -> list[str]:
        """The names in <directory> bash's <directory>/* would give, in its order."""
        try:
            names = listdir(directory)
        except OSError:
            return []
        shown = [name for name in names if not name.startswith(".") and wanted(name)]
        return sorted(shown, key=strxfrm)

    @staticmethod
    def _ships_cmake(package: str) -> bool:
        """<package>/lib*/cmake or <package>/share/cmake exists (lstat: a broken link counts)."""
        libs = CMakeCache._glob(package, lambda name: name.startswith("lib"))
        if any(lexists(f"{package}/{lib}/cmake") for lib in libs):
            return True
        return lexists(f"{package}/share/cmake")

    @staticmethod
    def clashing_wheels(prefixes: list[str], conflict_re: str) -> list[str]:
        """The wheels that installed a CMake-shipping package and clash with the fleet.

        For each package directory in <prefixes> (the site-packages entries themselves
        are skipped), the first *.dist-info beside it, in glob order, whose RECORD has
        a line starting with "<package>/" owns it; its distribution name (up to the
        first "-") is kept when <conflict_re> (an ERE, default librmm, rapids_logger,
        libkvikio, libraft, libcuvs) matches it. In prefix order, repeats kept.

        The package name is matched literally: bash's grep took it as a basic regular
        expression, which differs only for names holding ".", "*", "[" or "\\".
        """
        pattern = conflict_re or _CONFLICT_RE
        names = []
        for prefix in prefixes:
            if prefix.endswith("/site-packages"):
                continue
            site, package = prefix.rsplit("/", 1)
            for info in CMakeCache._glob(
                site, lambda name: name.endswith(".dist-info")
            ):
                if not CMakeCache._records(f"{site}/{info}/RECORD", package):
                    continue
                base = info.split("-", 1)[0]
                try:
                    clashes = search(pattern, base) is not None
                except RegexError:
                    clashes = False
                if clashes:
                    names.append(base)
                break
        return names

    @staticmethod
    def clash_warning(names: list[str]) -> list[str]:
        """The stderr block naming <names> and how to remove them; [] for none."""
        if not names:
            return []
        lines = [
            "",
            "#" * 80,
            "WARNING: stock pip wheels that ship CMake packages are installed in your "
            "user site-packages:",
            *[f"    {name}" for name in names],
            "This build IGNORES them (CMAKE_IGNORE_PREFIX_PATH), so it is not affected. "
            "But they carry the",
            "stock librmm/nvtx3/... names this fleet replaces, and could be loaded in "
            "place of ours at run time.",
        ]
        if any(name.startswith("librmm") for name in names):
            lines += [
                "nvtx3: librmm bundles its own nvtx3. That is NOT the tuned copy: the "
                "fleet fetches nvtx3 at the pinned",
                "rapids-cmake, tests against it and ships it. The wheel's copy is "
                "unpinned and untested here (an equal version number",
                "does not show the contents match), so a build that used it would not be "
                "the build that was tested.",
            ]
        return lines + [
            "Remove them with:",
            f"    python3 -m pip uninstall -y {' '.join(names)}",
            "(anything that depends on them, e.g. rmm-cu13 or pylibraft, must go too; "
            "pip lists dependents)",
            "#" * 80,
            "",
        ]

    @staticmethod
    def _records(record: str, package: str) -> bool:
        """<record> is a readable file with a line starting "<package>/"."""
        try:
            data = Path(record).read_bytes() if Path(record).is_file() else b""
        except OSError:
            return False
        start = f"{package}/".encode("utf-8")
        return any(line.startswith(start) for line in data.split(b"\n"))

    @staticmethod
    def pip_entries(cache: Path, ignored: str) -> list[str]:
        """The error lines for *_DIR / *_ROOT entries under an ignored pip prefix.

        <ignored> is gpu_tuned_cmake_ignore_pip_prefixes' ;-separated list. CMAKE_*
        entries and SWIG_DIR (the code generator's data, nothing linked) are not
        dependencies. An nvtx3 from a wheel adds the not-the-tuned-copy note; any
        entry adds the remedy line. [] when nothing is wrong.
        """
        prefixes = [p for p in ignored.split(";") if p]
        lines = CMakeCache.lines(cache)
        errors = []
        for line in lines:
            if not _ENTRY_RE.match(line) or _SKIPPED_RE.match(line):
                continue
            value = line.split("=", 1)[1]
            if any(CMakeCache._under(value, p) for p in prefixes):
                name = line.split(":", 1)[0]
                errors.append(f"ERROR: CMake resolved {name} from a pip wheel: {value}")
        if not errors:
            return []
        nvtx3 = next((line for line in lines if _NVTX3_RE.match(line)), None)
        if nvtx3 is not None:
            value = nvtx3.split("=", 1)[1]
            if any(CMakeCache._under(value, p) for p in prefixes):
                errors.extend(_NVTX3_NOTE)
        errors.append(_REMEDY)
        return errors

    @staticmethod
    def _under(value: str, prefix: str) -> bool:
        """<value> is <prefix> or inside it (bash: case "$v" in "$p"|"$p"/*)."""
        return value == prefix or value.startswith(f"{prefix}/")

    @staticmethod
    def _readlink_f(path: str) -> str:
        """What `readlink -f` prints; "" for an empty path, as it fails on one."""
        return LoaderCheck.readlink_f(path) if path else ""
