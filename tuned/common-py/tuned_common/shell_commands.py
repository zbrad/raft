"""The commands tuned-common.sh delegates to Python, each answering as bash did.

tuned-common.sh is moving onto this package one function group at a time (design
note "tuned-fleet-python-consolidation", end state 3): a ported gpu_tuned_* function
keeps its name, arguments, stdout and exit code, and its body becomes one call to
_gpu_tuned_py, which runs

    python3 -I -c '<load this class>' <package-dir> <command> [args...]

so consumers' scripts and the compliance rows that name the function do not change.
The logic itself is in the typed classes (ReleaseLabel, DateLabel, BuildTarget,
GitRepo); this class only reads bash-style arguments, prints the bash function's
output, and writes its failures as "ERROR: <bash function>: <reason>." on stderr with
exit 1.

Commands (the bash function each serves):

    date-label <version>                    gpu_tuned_date_label
    next-seq <YYYYMMDD>   (labels on stdin)  gpu_tuned_next_seq
    native-tag <variant> <cuda-tag> <label> [<upstream-version>]
                                            gpu_tuned_native_tag
    taken-date-labels [<dir>] [<remote>]     gpu_tuned_taken_date_labels
    allocate-date-label [<dir>] [<remote>]   gpu_tuned_allocate_date_label
    toolkit-list <data-dir>                  gpu_tuned_load_toolkit, no toolkit named:
                                             "<id>\t<cuda-ver>\t<cuda-home>" per toolkit
    toolkit-env <data-dir> <variant> <id>    gpu_tuned_load_toolkit, the files' keys as
                                             shell-quoted KEY=value lines for eval
    verify-toolkit <id> <cuda-home> <toolkit-cuda-home> <nvcc-release> <nccl-version>
                                             gpu_tuned_verify_toolkit, all but its PATH
                                             gate; prints the OK line
    check-toolkit-path <cuda-home> <first-nvcc> <path> <strict>
                                             gpu_tuned_check_toolkit_path
    jobs                                     gpu_tuned_jobs
    assert-platform <uname-m> [<variant>]    gpu_tuned_assert_platform
    assert-host-os <os> [<variant>]          gpu_tuned_assert_host_os
    build-info-json [<name[:type]=value>...] gpu_tuned_build_info_json
    read-build-info <elf>                    gpu_tuned_read_build_info
    build-info-full <upstream-ref> [<name[:type]=value>...]
                                             gpu_tuned__build_info_full (errors as
                                             gpu_tuned_build_info_json, as before)
    embed-build-info-json <upstream-ref> <elf> [<name[:type]=value>...]
                                             gpu_tuned_embed_build_info_json
    stamp-lib-json <upstream-ref> <elf> <package> <release> <variant> <hardware>
        <cuda-arch> <cuda-tag> <cuda-ver> <nvcc> [<name[:type]=value>...]
                                             gpu_tuned_stamp_lib_json (the embed and
                                             the read-back of release, variant and
                                             cuda.tag; bash keeps the rest)
    git-provenance <fork-url> <build-info-tag> <upstream-ref>
                                             gpu_tuned_git_provenance
    verify-build-info <file> <package> <version> [<section>]
                                             gpu_tuned_verify_build_info
    verify-resolves-in <ld-extra> [<dir> <elf> <lib-regex>...]
                                             gpu_tuned_verify_resolves_in
    verify-pin-honored <package> <pinned-dir> <actual-dir>
                                             gpu_tuned_verify_pin_honored
    assert-cmake-cache-consistent <build-dir> <cuda-home> <source-dir>
                                             gpu_tuned_assert_cmake_cache_consistent
    cmake-ignore-pip-prefixes <home> <virtual-env>
                                             gpu_tuned_cmake_ignore_pip_prefixes
    warn-pip-cmake-packages <home> <virtual-env> <conflict-re>
                                             gpu_tuned_warn_pip_cmake_packages
    verify-no-pip-cmake-deps <cache> <home> <virtual-env>
                                             gpu_tuned_verify_no_pip_cmake_deps
    verify-json-fields <json> [<name[:type]=expected>...]
                                            gpu_tuned__verify_json_fields
    audit-deps <pip-audit-version> <allow-file> <wheel> <log> [<pip-arg>...]
                                             gpu_tuned_audit_deps
    check-pytest <python> <spec>             gpu_tuned_check_pytest
    freeze-requirements <python3> <requirements> <pipefail>
                                             gpu_tuned_freeze_requirements, the lock's
                                             text (bash redirects it and counts)
    pip-install-requirements <python3> <spec> <unlocked> <tmpdir> <requirements>
        [<pip-arg>...]                       gpu_tuned_pip_install_requirements
    verify-consumer-configure <home> <virtual-env> [<package-dir> <name>...]
                                             gpu_tuned_verify_consumer_configure
    audit-freeze-reqs <freeze.txt>           gpu_tuned_audit_venv, what to audit
    audit-verdict <audit.json> <allow-file>  _gpu_tuned_pip_audit_verdict
    verify-venv <venv-dir> <repo-root>       gpu_tuned_verify_venv
    check-mapped-libs <python> <mode> <prefixes> <setup-code>
                                             gpu_tuned_check_mapped_libs
    audit-pinned <pip-cmd> [<pkg>=<tag>...]  gpu_tuned_audit_pinned
    audit-stray <pip-cmd> [<pkg>...]         gpu_tuned_audit_stray
    check-venv-resolution <virtual-env> [<tool>=<resolved>...]
                                             gpu_tuned_check_venv_resolution
    check-venv-setuptools <venv-dir> <minimum>
                                             gpu_tuned_check_venv_setuptools
    native-tag-fields <tag>                  gpu_tuned_native_tag_fields
    newest-release-tag <variant> <cuNNN>     (tags on stdin)
                                             gpu_tuned_newest_release_tag
    check-release-tag <tag>                  gpu_tuned_check_release_tag
    require-clean-tree <pwd>                 gpu_tuned_require_clean_tree
    require-pushed <dir>                     gpu_tuned_require_pushed
    release-gates [<key>=<value>...]         gpu_tuned_release_gates
    release-ready <prerelease> <marker> <repo> <tag> <title> <notes> [<asset>...]
                                             gpu_tuned_release_ready
    check-wheel-label <path>                 gpu_tuned_check_wheel_label
    wheel-version <path> <prefix>            gpu_tuned_wheel_version
    write-sha256-sidecar <file>              gpu_tuned_write_sha256_sidecar
    verify-sha256-sidecar <file>             gpu_tuned_verify_sha256_sidecar
    assert-versioned-runpath [<so>...]       gpu_tuned_assert_versioned_runpath
    verify-toolkit-libs <cuda-home> <toolkit-lib-dir> [<elf>...]
                                             gpu_tuned_verify_toolkit_libs
    so-has-device-code <cuda-home> <elf>     gpu_tuned_so_has_device_code
    verify-jit-cache <cuda-home> <toolkit-lib-dir> <arch> <prefix> <dir>...
                                             gpu_tuned_verify_jit_cache
    so-mark-for <cuda-home> <elf> <variant> <toolkit>
                                             gpu_tuned_so_mark_for
    axes-manifest <cuda-home> <so-mark> <stage> <variant> <toolkit> <out> <name>...
                                             gpu_tuned_axes_manifest
    verify-so-axes <cuda-home> <stage> <variant> <toolkit> <manifest> <keep> [<file>...]
                                             gpu_tuned_verify_so_axes
    verify-unique-sonames <stage> <manifest> <keep> <assume> <mark-re> <so-mark>
        [<file>...]                          gpu_tuned_verify_unique_sonames
    verify-arch <so> <arch>                  gpu_tuned_verify_arch
    verify-cuda-compat <so> <cuda-version>   gpu_tuned_verify_cuda_compat
    verify-cccl-version <cccl-src-dir> <min-version>
                                             gpu_tuned_verify_cccl_version
    verify-cccl-toolkit-match <cuda-home> <strict> <dir> <package> <cuda-version>
                                             gpu_tuned_verify_cccl_toolkit_match
    verify-bundled-cuda-flavor <cuda-version> [<file>...]
                                             gpu_tuned_verify_bundled_cuda_flavor
    publish-release <pwd> <prerelease> <target> <repo> <tag> <title> <notes>
        [<asset>...]                         gpu_tuned_publish_release
    publish-ready <pwd> <target> <marker>    gpu_tuned_publish_ready

Exit status: 0 ok, 1 refused (the bash function's failure), 64 usage.
"""

from collections.abc import Callable
from locale import LC_COLLATE, setlocale
from locale import Error as LocaleError
from logging import getLogger
from os.path import basename, isdir, isfile
from pathlib import Path
from platform import system
from shlex import quote
from sys import stderr as sys_stderr
from sys import stdin as sys_stdin
from sys import stdout as sys_stdout
from typing import TextIO

from tuned_common.build_info import BuildInfo
from tuned_common.checkout_provenance import CheckoutProvenance
from tuned_common.cmake_cache import CMakeCache
from tuned_common.build_jobs import BuildJobs
from tuned_common.build_target import BuildTarget
from tuned_common.cuda_check import CudaCheck
from tuned_common.date_label import DateLabel
from tuned_common.dependency_audit import DependencyAudit
from tuned_common.git_repo import GitRepo
from tuned_common.host_platform import HostPlatform
from tuned_common.jit_cache_gate import JitCacheGate
from tuned_common.lib_stamp import LibStamp
from tuned_common.mapped_libs import MappedLibs
from tuned_common.gh_cli import GhCli
from tuned_common.loader_check import LoaderCheck
from tuned_common.native_tag import NativeTag
from tuned_common.soname_gate import SonameGate
from tuned_common.release_gates import ReleaseGates
from tuned_common.release_publish import ReleasePublish
from tuned_common.release_repo import ReleaseRepo
from tuned_common.pip_audit_report import NOTHING_PINNED, PipAuditReport
from tuned_common.pip_requirements import PipRequirements
from tuned_common.env_file import EnvFile
from tuned_common.release_label import ReleaseLabel
from tuned_common.sha256_sidecar import Sha256Sidecar
from tuned_common.toolkit_spec import ToolkitSpec
from tuned_common.wheel_label import WheelLabel
from tuned_common.venv_check import ERR, OUT, Lines, VenvCheck

logger = getLogger(__name__)

USAGE = 64
_ANY = 1 << 30  # no upper bound on a command's arguments


class _Refused(Exception):
    """A command's failure: its message goes to stderr after the bash function name."""

    def __init__(self, message: str, end: str = ".", rc: int = 1) -> None:
        """<message>, ended with <end> ("" where bash wrote no full stop); exit <rc>."""
        super().__init__(message)
        self.end = end
        self.rc = rc


class ShellCommands:
    """Runs one delegated command with bash-style arguments, printing what bash did."""

    def __init__(self, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> None:
        """Set the streams the command reads and writes."""
        self._stdin = stdin
        self._stdout = stdout
        self._stderr = stderr
        self._commands: dict[str, tuple[str, int, int, Callable[[list[str]], None]]] = {
            "date-label": ("gpu_tuned_date_label", 0, 1, self.date_label),
            "next-seq": ("gpu_tuned_next_seq", 0, 1, self.next_seq),
            "native-tag": ("gpu_tuned_native_tag", 0, 4, self.native_tag),
            "taken-date-labels": (
                "gpu_tuned_taken_date_labels",
                0,
                2,
                self.taken_date_labels,
            ),
            "allocate-date-label": (
                "gpu_tuned_allocate_date_label",
                0,
                2,
                self.allocate_date_label,
            ),
            "toolkit-list": ("gpu_tuned_load_toolkit", 1, 1, self.toolkit_list),
            "toolkit-env": ("gpu_tuned_load_toolkit", 3, 3, self.toolkit_env),
            "verify-toolkit": ("gpu_tuned_verify_toolkit", 5, 5, self.verify_toolkit),
            "check-toolkit-path": (
                "gpu_tuned_check_toolkit_path",
                4,
                4,
                self.check_toolkit_path,
            ),
            "jobs": ("gpu_tuned_jobs", 0, 0, self.jobs),
            "assert-platform": (
                "gpu_tuned_assert_platform",
                1,
                2,
                self.assert_platform,
            ),
            "assert-host-os": ("gpu_tuned_assert_host_os", 1, 2, self.assert_host_os),
            "build-info-json": (
                "gpu_tuned_build_info_json",
                0,
                _ANY,
                self.build_info_json,
            ),
            "build-info-full": (
                "gpu_tuned_build_info_json",
                1,
                _ANY,
                self.build_info_full,
            ),
            "embed-build-info-json": (
                "gpu_tuned_embed_build_info_json",
                2,
                _ANY,
                self.embed_build_info_json,
            ),
            "stamp-lib-json": (
                "gpu_tuned_stamp_lib_json",
                10,
                _ANY,
                self.stamp_lib_json,
            ),
            "git-provenance": (
                "gpu_tuned_git_provenance",
                3,
                3,
                self.git_provenance,
            ),
            "read-build-info": (
                "gpu_tuned_read_build_info",
                1,
                1,
                self.read_build_info,
            ),
            "verify-build-info": (
                "gpu_tuned_verify_build_info",
                3,
                4,
                self.verify_build_info,
            ),
            "verify-resolves-in": (
                "gpu_tuned_verify_resolves_in",
                1,
                _ANY,
                self.verify_resolves_in,
            ),
            "verify-pin-honored": (
                "gpu_tuned_verify_pin_honored",
                3,
                3,
                self.verify_pin_honored,
            ),
            "assert-cmake-cache-consistent": (
                "gpu_tuned_assert_cmake_cache_consistent",
                3,
                3,
                self.assert_cmake_cache_consistent,
            ),
            "cmake-ignore-pip-prefixes": (
                "gpu_tuned_cmake_ignore_pip_prefixes",
                2,
                2,
                self.cmake_ignore_pip_prefixes,
            ),
            "warn-pip-cmake-packages": (
                "gpu_tuned_warn_pip_cmake_packages",
                3,
                3,
                self.warn_pip_cmake_packages,
            ),
            "verify-no-pip-cmake-deps": (
                "gpu_tuned_verify_no_pip_cmake_deps",
                3,
                3,
                self.verify_no_pip_cmake_deps,
            ),
            "verify-json-fields": (
                "gpu_tuned_verify_build_info_json",
                1,
                _ANY,
                self.verify_json_fields,
            ),
            "audit-deps": ("gpu_tuned_audit_deps", 4, _ANY, self.audit_deps),
            "check-pytest": ("gpu_tuned_check_pytest", 2, 2, self.check_pytest),
            "verify-consumer-configure": (
                "gpu_tuned_verify_consumer_configure",
                2,
                _ANY,
                self.verify_consumer_configure,
            ),
            "freeze-requirements": (
                "gpu_tuned_freeze_requirements",
                3,
                3,
                self.freeze_requirements,
            ),
            "pip-install-requirements": (
                "gpu_tuned_pip_install_requirements",
                5,
                _ANY,
                self.pip_install_requirements,
            ),
            "audit-freeze-reqs": (
                "gpu_tuned_audit_venv",
                1,
                1,
                self.audit_freeze_reqs,
            ),
            "audit-verdict": (
                "_gpu_tuned_pip_audit_verdict",
                2,
                2,
                self.audit_verdict,
            ),
            "verify-venv": ("gpu_tuned_verify_venv", 2, 2, self.verify_venv),
            "check-mapped-libs": (
                "gpu_tuned_check_mapped_libs",
                4,
                4,
                self.check_mapped_libs,
            ),
            "audit-pinned": ("gpu_tuned_audit_pinned", 1, _ANY, self.audit_pinned),
            "audit-stray": ("gpu_tuned_audit_stray", 1, _ANY, self.audit_stray),
            "check-venv-resolution": (
                "gpu_tuned_check_venv_resolution",
                1,
                _ANY,
                self.check_venv_resolution,
            ),
            "check-venv-setuptools": (
                "gpu_tuned_check_venv_setuptools",
                2,
                2,
                self.check_venv_setuptools,
            ),
            "native-tag-fields": (
                "gpu_tuned_native_tag_fields",
                1,
                1,
                self.native_tag_fields,
            ),
            "newest-release-tag": (
                "gpu_tuned_newest_release_tag",
                2,
                2,
                self.newest_release_tag,
            ),
            "check-release-tag": (
                "gpu_tuned_check_release_tag",
                1,
                1,
                self.check_release_tag,
            ),
            "require-clean-tree": (
                "gpu_tuned_require_clean_tree",
                1,
                1,
                self.require_clean_tree,
            ),
            "require-pushed": ("gpu_tuned_require_pushed", 1, 1, self.require_pushed),
            "release-gates": ("gpu_tuned_release_gates", 0, _ANY, self.release_gates),
            "release-ready": ("gpu_tuned_release_ready", 6, _ANY, self.release_ready),
            "check-wheel-label": (
                "gpu_tuned_check_wheel_label",
                1,
                1,
                self.check_wheel_label,
            ),
            "wheel-version": ("gpu_tuned_wheel_version", 2, 2, self.wheel_version),
            "write-sha256-sidecar": (
                "gpu_tuned_write_sha256_sidecar",
                1,
                1,
                self.write_sha256_sidecar,
            ),
            "verify-sha256-sidecar": (
                "gpu_tuned_verify_sha256_sidecar",
                1,
                1,
                self.verify_sha256_sidecar,
            ),
            "publish-release": (
                "gpu_tuned_publish_release",
                7,
                _ANY,
                self.publish_release,
            ),
            "publish-ready": ("gpu_tuned_publish_ready", 3, 3, self.publish_ready),
            "assert-versioned-runpath": (
                "gpu_tuned_assert_versioned_runpath",
                0,
                _ANY,
                self.assert_versioned_runpath,
            ),
            "verify-toolkit-libs": (
                "gpu_tuned_verify_toolkit_libs",
                2,
                _ANY,
                self.verify_toolkit_libs,
            ),
            "so-has-device-code": (
                "gpu_tuned_so_has_device_code",
                2,
                2,
                self.so_has_device_code,
            ),
            "verify-jit-cache": (
                "gpu_tuned_verify_jit_cache",
                2,
                _ANY,
                self.verify_jit_cache,
            ),
            "so-mark-for": ("gpu_tuned_so_mark_for", 4, 4, self.so_mark_for),
            "axes-manifest": (
                "gpu_tuned_axes_manifest",
                2,
                _ANY,
                self.axes_manifest,
            ),
            "verify-so-axes": (
                "gpu_tuned_verify_so_axes",
                6,
                _ANY,
                self.verify_so_axes,
            ),
            "verify-unique-sonames": (
                "gpu_tuned_verify_unique_sonames",
                6,
                _ANY,
                self.verify_unique_sonames,
            ),
            "verify-arch": ("gpu_tuned_verify_arch", 2, 2, self.verify_arch),
            "verify-cuda-compat": (
                "gpu_tuned_verify_cuda_compat",
                2,
                2,
                self.verify_cuda_compat,
            ),
            "verify-cccl-version": (
                "gpu_tuned_verify_cccl_version",
                2,
                2,
                self.verify_cccl_version,
            ),
            "verify-cccl-toolkit-match": (
                "gpu_tuned_verify_cccl_toolkit_match",
                5,
                5,
                self.verify_cccl_toolkit_match,
            ),
            "verify-bundled-cuda-flavor": (
                "gpu_tuned_verify_bundled_cuda_flavor",
                1,
                _ANY,
                self.verify_bundled_cuda_flavor,
            ),
        }

    @classmethod
    def main(cls, argv: list[str]) -> int:
        """Run <command> [args...] on the process's streams; the exit status.

        The streams are bound when this module is imported, which is right for the
        fresh process _gpu_tuned_py starts; tests call run() with their own streams.
        """
        return cls(sys_stdin, sys_stdout, sys_stderr).run(argv)

    def run(self, argv: list[str]) -> int:
        """Dispatch argv[0]; 0 ok, 1 refused, 64 for an unknown command or arity."""
        name, args = (argv[0], argv[1:]) if argv else ("", [])
        if name not in self._commands:
            self._stderr.write(
                f"ERROR: shell_commands: unknown command {name!r}; "
                f"one of {', '.join(self._commands)}.\n"
            )
            return USAGE
        function, low, high, command = self._commands[name]
        if not low <= len(args) <= high:
            self._stderr.write(
                f"ERROR: {function}: takes {low} to {high} arguments, "
                f"got {len(args)}.\n"
            )
            return USAGE
        try:
            command(args)
        except _Refused as refused:
            if str(refused):
                self._stderr.write(f"ERROR: {function}: {refused}{refused.end}\n")
            return refused.rc
        return 0

    def date_label(self, args: list[str]) -> None:
        """The <YYYYMMDD>[.<seq>] label a version or tag ends with; nothing if none."""
        label = ReleaseLabel.date_label(args[0] if args else "")
        if label is not None:
            self._print(str(label))

    def next_seq(self, args: list[str]) -> None:
        """The lowest unused sequence for <day>, given the taken labels on stdin."""
        day = args[0] if args else ""
        if not DateLabel.valid_date(day):
            raise _Refused(f"{day!r} is not a valid YYYYMMDD date")
        self._print(str(ReleaseLabel.next_seq(day, self._read_labels(self._stdin))))

    def native_tag(self, args: list[str]) -> None:
        """The release tag of a native build (bash's two refusals, same wording)."""
        variant, cuda_tag, text, version = (args + ["", "", "", ""])[:4]
        try:
            target = BuildTarget(variant, cuda_tag)
            label = DateLabel.parse(text)
        except ValueError:
            raise _Refused(
                f"need <variant> <cuNNN> <YYYYMMDDhhmm | YYYYMMDD[.seq]> [<upstream-version>], got "
                f"'{variant}' '{cuda_tag}' '{text}' '{version}'"
            ) from None
        try:
            tag = ReleaseLabel.native_tag(target, label, version or None)
        except ValueError as error:
            raise _Refused(str(error)) from None
        self._print(tag)

    def taken_date_labels(self, args: list[str]) -> None:
        """Every label a tag in <remote> or a local tag carries, sorted, one a line."""
        directory, remote = self._dir_remote(args)
        names = GitRepo(Path(directory)).tag_names(remote)
        if names is None:
            raise _Refused(
                f"cannot read tags from remote '{remote}' in {directory}, so an unused "
                f"sequence cannot be chosen. Check the network, or choose it yourself "
                f"with GPU_TUNED_LABEL_SEQ=<n>"
            )
        for text in sorted(str(label) for label in ReleaseLabel.taken_labels(names)):
            self._print(text)

    def allocate_date_label(self, args: list[str]) -> None:
        """The label for a build of HEAD in <dir>: its date, lowest unused sequence."""
        directory, remote = self._dir_remote(args)
        try:
            label = ReleaseLabel.allocate(GitRepo(Path(directory)), remote)
        except ValueError as error:
            raise _Refused(str(error)) from None
        self._print(str(label))

    def toolkit_list(self, args: list[str]) -> None:
        """Each defined toolkit's id, CUDA version and home, tab-separated, sorted.

        For bash's listing and prompt when no toolkit is named. A file that cannot be
        read still lists its id, with "?" for the version and an empty home.
        """
        data_dir = Path(args[0])
        for tag in ToolkitSpec.defined(data_dir):
            try:
                values = EnvFile.read(data_dir / "toolkits" / f"{tag}.env")
            except ValueError:
                values = {}
            ver = values.get("TOOLKIT_CUDA_VER") or "?"
            self._print(f"{tag}\t{ver}\t{values.get('TOOLKIT_CUDA_HOME', '')}")

    def toolkit_env(self, args: list[str]) -> None:
        """The toolkit's keys (override applied) as KEY='value' lines, for eval."""
        data_dir, variant, tag = Path(args[0]), args[1], args[2]
        base = data_dir / "toolkits" / f"{tag}.env"
        if not base.is_file():
            listed = " ".join(ToolkitSpec.defined(data_dir)) or "(none)"
            raise _Refused(
                f"no toolkit file {base}\n       available toolkits: {listed}", end=""
            )
        try:
            values = ToolkitSpec.read(data_dir, variant, tag)
        except ValueError as error:
            raise _Refused(str(error), end="") from None
        for key, value in values.items():
            self._print(f"{key}={quote(value)}")

    def verify_toolkit(self, args: list[str]) -> None:
        """Check nvcc and NCCL against the loaded toolkit; print the OK line.

        The values come as arguments: gpu_tuned_load_toolkit sets TOOLKIT_* with eval
        and does not export them.
        """
        tag, cuda_home, home, release, nccl = args
        if not tag:
            raise _Refused("no toolkit loaded (call gpu_tuned_load_toolkit first)")
        if cuda_home != home:
            raise _Refused(f"CUDA_HOME is '{cuda_home}', expected {home}")
        spec = ToolkitSpec(tag, "", Path(home), release, nccl)
        try:
            ok, warnings = spec.verify_install()
        except ValueError as error:
            raise _Refused(str(error), end="") from None
        self._say([(ERR, f"WARNING: gpu_tuned_verify_toolkit: {w}") for w in warnings])
        self._print(ok)

    def check_toolkit_path(self, args: list[str]) -> None:
        """The PATH gate: <cuda-home> <first-nvcc> <path> <strict>, all from the shell."""
        cuda_home, first, path, strict = args
        rc, lines = ToolkitSpec.path_gate(cuda_home, first, path, strict == "1")
        self._checked(rc, [(False, line) for line in lines])

    def jobs(self, args: list[str]) -> None:
        """The default parallel job count (BuildJobs.default, nproc as GNU counts)."""
        try:
            self._print(str(BuildJobs.default()))
        except ValueError as error:
            raise _Refused(str(error)) from None

    def assert_platform(self, args: list[str]) -> None:
        """Refuse a host whose uname -m is not <expected>."""
        expected, variant = args[0], self._variant(args)
        actual = HostPlatform.machine()
        if actual != expected:
            raise _Refused(
                f"expected platform '{expected}' for variant '{variant}', but uname -m "
                f"reports '{actual}'"
            )

    def assert_host_os(self, args: list[str]) -> None:
        """Refuse a host whose OS is not <expected> (WSL is linux, deliberately)."""
        expected, variant = args[0], self._variant(args)
        actual = HostPlatform.os_name()
        if actual != expected:
            message = (
                f"variant '{variant}' declares GPU_TUNED_HOST_OS='{expected}', but "
                f"this host is '{actual}' (uname -s: {system()})."
            )
            if expected == "windows":
                message += (
                    "\n       A windows variant is built through "
                    "windows/tuned-common.ps1, not these bash scripts. Building it "
                    "here would emit an ELF labelled as Windows."
                )
            raise _Refused(message, end="")

    def build_info_json(self, args: list[str]) -> None:
        """The build-info JSON object for name[:type]=value fields, schema first."""
        try:
            self._print(BuildInfo.json_text(args))
        except ValueError as error:
            raise _Refused(str(error)) from None

    def build_info_full(self, args: list[str]) -> None:
        """The JSON stamp: the given fields, the checkout's git fields, "built".

        A given field drops the automatic one of the same name (the part before the
        first ":" or "="); the given ones come first, as in bash.
        """
        self._print(self._full_json(args[0], args[1:]))

    def _full_json(self, upstream_ref: str, given: list[str]) -> str:
        """build_info_full's object; a bad field is gpu_tuned_build_info_json's error."""
        text, problem = LibStamp(upstream_ref, Path(".")).full_json(given)
        if text is None:
            self._stderr.write(f"{problem}\n")
            raise _Refused("")
        return text

    def embed_build_info_json(self, args: list[str]) -> None:
        """Stamp <elf> with build_info_full's object; objcopy's error on failure."""
        upstream_ref, target, given = args[0], args[1], args[2:]
        if not isfile(target):
            raise _Refused(f"{target or '<none>'} is not a file")
        self._embed(Path(target), self._full_json(upstream_ref, given))

    def stamp_lib_json(self, args: list[str]) -> None:
        """Embed the library stamp (LibStamp.lib_fields, then <fields>), read it back.

        The read-back errors name the functions bash called.
        """
        upstream_ref, elf, package, release = args[:4]
        names = ("GPU_TUNED_VARIANT", "GPU_TUNED_HW_LABEL", "GPU_TUNED_CUDA_ARCH")
        env = dict(zip((*names, "CUDA_TAG", "CUDA_VER"), args[4:9]))
        fields = LibStamp.lib_fields(elf, package, release, env, args[9])
        self._stderr.flush()
        stamper = LibStamp(upstream_ref, Path("."))
        stamped, problems = stamper.stamp(Path(elf), [*fields, *args[10:]])
        self._say([(ERR, problem) for problem in problems])
        if not stamped:
            raise _Refused("")

    def _embed(self, target: Path, text: str) -> None:
        """BuildInfo.embed, failing silently (objcopy has said why) as bash did."""
        self._stderr.flush()
        try:
            embedded = BuildInfo.embed(target, text)
        except OSError as error:
            raise _Refused(f"cannot run objcopy ({error})") from None
        if not embedded:
            raise _Refused("")

    def git_provenance(self, args: list[str]) -> None:
        """The provenance line, no newline; never fails."""
        fork_url, build_tag, upstream_ref = args
        line = CheckoutProvenance(Path(".")).line(fork_url, build_tag, upstream_ref)
        self._stdout.write(line)

    def read_build_info(self, args: list[str]) -> None:
        """The stamp of an ELF file as one line of JSON."""
        try:
            self._print(BuildInfo.read(Path(args[0])))
        except (OSError, ValueError) as error:
            raise _Refused(str(error)) from None

    def verify_build_info(self, args: list[str]) -> None:
        """Require <file>'s stamp section to hold <version>; print the OK line."""
        file, package, version = args[:3]
        section = BuildInfo.section_name(package, args[3] if len(args) > 3 else "")
        content = BuildInfo.section_text(Path(file), section)
        if content is None:
            raise _Refused(
                f"{file} has no {section} section -- the build-info stamp did not "
                "survive into this artifact (a packaging/install step likely rebuilt "
                "or copied from an unstamped source)"
            )
        if not content:
            raise _Refused(f"{file}'s {section} section is empty")
        if version not in content:
            raise _Refused(
                f"{file}'s {section} section ('{content}') does not mention expected "
                f"version '{version}' -- wrong/stale binary shipped"
            )
        self._print(f"OK: {file}'s {section} section: {content}")

    def verify_resolves_in(self, args: list[str]) -> None:
        """Each <lib-regex> of <elf> must resolve inside <dir> (ldd, package first)."""
        extra, rest = args[0], args[1:]
        directory = rest[0] if rest else ""
        elf = rest[1] if len(rest) > 1 else ""
        if not isdir(directory) or not isfile(elf) or len(rest) < 3:
            raise _Refused(
                f"need <dir> <elf> <lib-regex>... (got dir='{directory}' elf='{elf}')"
            )
        errors = LoaderCheck.resolves_in(directory, elf, rest[2:], extra)
        self._say([(ERR, error) for error in errors])
        if errors:
            raise _Refused("")

    def verify_pin_honored(self, args: list[str]) -> None:
        """CMake must have used the pinned directory; print the OK line."""
        package, pinned, actual = args
        errors = CMakeCache.pin_override(package, pinned, actual)
        if errors is not None:
            self._say([(ERR, error) for error in errors])
            raise _Refused("")
        if pinned:
            self._print(
                f"OK: {package} used the explicitly pinned directory ({actual})"
            )

    def assert_cmake_cache_consistent(self, args: list[str]) -> None:
        """Refuse a cache configured for another toolkit or source tree."""
        problem = CMakeCache.inconsistency(*args)
        if problem is not None:
            self._say([(ERR, problem)])
            raise _Refused("")

    def verify_consumer_configure(self, args: list[str]) -> None:
        """<home> <virtual-env> [<package-dir> <cmake-package>...]: a consumer configures."""
        home, virtual_env, *rest = args
        package, names = (rest[0], rest[1:]) if rest else ("", [])
        ignored = ";".join(self._pip_prefixes(home, virtual_env)) if rest else ""
        rc, lines = CMakeCache.consumer_configure(package, names, ignored)
        self._checked(rc, [(False, line) for line in lines])

    def cmake_ignore_pip_prefixes(self, args: list[str]) -> None:
        """The ;-separated prefixes, with no newline (bash's printf '%s')."""
        self._stdout.write(";".join(self._pip_prefixes(args[0], args[1])))

    def warn_pip_cmake_packages(self, args: list[str]) -> None:
        """The clashing-wheel warning on stderr; always rc 0."""
        names = CMakeCache.clashing_wheels(
            self._pip_prefixes(args[0], args[1]), args[2]
        )
        self._say([(ERR, line) for line in CMakeCache.clash_warning(names)])

    @staticmethod
    def _pip_prefixes(home: str, virtual_env: str) -> list[str]:
        """CMakeCache.ignored_pip_prefixes, sorted in the environment's collation.

        bash sorted its globs with the locale's LC_COLLATE; an unusable locale falls
        back to C, as bash's does.
        """
        try:
            setlocale(LC_COLLATE, "")
        except LocaleError:
            setlocale(LC_COLLATE, "C")
        return CMakeCache.ignored_pip_prefixes(home, virtual_env)

    def verify_no_pip_cmake_deps(self, args: list[str]) -> None:
        """Refuse cache entries that resolved into an ignored pip prefix."""
        cache = Path(args[0])
        if not args[0] or not cache.is_file():
            raise _Refused(f"no such cache file: {args[0]}", end="")
        ignored = ";".join(self._pip_prefixes(args[1], args[2]))
        errors = CMakeCache.pip_entries(cache, ignored)
        self._say([(ERR, error) for error in errors])
        if errors:
            raise _Refused("")

    def verify_json_fields(self, args: list[str]) -> None:
        """Require each name[:type]=expected field; one error line per wrong field."""
        try:
            problems = BuildInfo.mismatches(args[0], args[1:])
        except ValueError as error:
            raise _Refused(str(error)) from None
        for problem in problems:
            self._stderr.write(f"ERROR: gpu_tuned_verify_build_info_json: {problem}.\n")
        if problems:
            raise _Refused("")

    def audit_deps(self, args: list[str]) -> None:
        """The dependency audit of a wheel; the report on stdout and in the log."""
        version, allow, wheel, log, *pip_args = args
        audit = DependencyAudit(version, allow)
        rc = audit.run(wheel, log, pip_args, self._stdout, self._stderr)
        if rc:
            raise _Refused("", rc=rc)

    def check_pytest(self, args: list[str]) -> None:
        """<python>'s pytest satisfies <spec> (GPU_TUNED_PYTEST_SPEC, as an argument)."""
        if not self._pip_requirements(*args).check_pytest():
            raise _Refused("")

    def freeze_requirements(self, args: list[str]) -> None:
        """The lock's text on stdout: <python3> <requirements> <pipefail>, from the shell."""
        python, requirements, pipefail = args
        pip = self._pip_requirements(python, "")
        rc = pip.freeze(requirements, pipefail == "1", self._stdout)
        if rc:
            raise _Refused("", rc=rc)

    def pip_install_requirements(self, args: list[str]) -> None:
        """pip install -r under the lock: <python3> <spec> <unlocked> <tmpdir> <req> [args]."""
        python, spec, unlocked, tmpdir, requirements, *pip_args = args
        pip = self._pip_requirements(python, spec)
        rc = pip.install(requirements, pip_args, unlocked == "1", tmpdir)
        if rc:
            raise _Refused("", rc=rc)

    def audit_freeze_reqs(self, args: list[str]) -> None:
        """A venv's pip freeze as requirements (stdout) and notes (stderr)."""
        try:
            text = Path(args[0]).read_text(encoding="utf-8")
        except OSError as error:
            raise _Refused(str(error)) from None
        requirements, notes = PipAuditReport.from_freeze(text)
        self._write_lines(self._stderr, notes)
        if not requirements:
            self._write_lines(self._stderr, [f"ERROR: {NOTHING_PINNED}."])
            raise _Refused("")
        self._write_lines(self._stdout, requirements)

    def audit_verdict(self, args: list[str]) -> None:
        """The audit report lines, all on stdout as the heredoc printed them."""
        passed, lines = DependencyAudit.report_lines(Path(args[0]), args[1])
        self._verdict(passed, lines)

    def check_mapped_libs(self, args: list[str]) -> None:
        """<python> <mode> <prefixes> <setup>: each library mapped from one file."""
        python, mode, prefixes, setup = args
        fn = "gpu_tuned_check_mapped_libs"
        if not python or not setup:
            usage = f"usage: {fn} <python> <strict|allow-identical> "
            raise _Refused(usage + "<venv-only-prefixes> <setup-code>", end="", rc=2)
        if mode not in ("strict", "allow-identical"):
            raise _Refused(
                f"the mode must be strict or allow-identical, not '{mode}'", rc=2
            )
        self._stdout.flush()
        rc, lines = MappedLibs.check(python, mode, prefixes, setup)
        self._checked(rc, [(True, line) for line in lines])

    def verify_venv(self, args: list[str]) -> None:
        """Refuse a venv or build/ copied from another checkout, or stale egg-info."""
        problem = VenvCheck.verify(args[0], args[1])
        if problem is not None:
            raise _Refused(problem, end="")

    def audit_pinned(self, args: list[str]) -> None:
        """Each package's installed version; a missing tuned tag is a warning."""
        self._say(VenvCheck.pinned(args[0], args[1:]))

    def check_venv_resolution(self, args: list[str]) -> None:
        """<virtual-env> [<tool>=<resolved>...]: the venv's tools come first (H11)."""
        rc, lines = VenvCheck.resolution(args[0], args[1:])
        self._say(lines)
        if rc:
            raise _Refused("", rc=rc)

    def check_venv_setuptools(self, args: list[str]) -> None:
        """<venv-dir> <minimum>: the venv's setuptools is at least the minimum (H10)."""
        rc, lines = VenvCheck.setuptools_minimum(args[0], args[1])
        self._say(lines)
        if rc:
            raise _Refused("", rc=rc)

    def audit_stray(self, args: list[str]) -> None:
        """A warning for each named package that is installed."""
        self._say(VenvCheck.stray(args[0], args[1:]))

    def native_tag_fields(self, args: list[str]) -> None:
        """The fields line of a dated native tag; rc 1 and silence for anything else."""
        found = NativeTag.fields(args[0])
        if found is None:
            raise _Refused("")
        self._print(found.line())

    def newest_release_tag(self, args: list[str]) -> None:
        """The newest tag on stdin for <variant> <cuda>; rc 1 if none."""
        try:
            NativeTag.newest([], *args)
        except ValueError as error:
            raise _Refused(str(error)) from None
        # Lines as bash's `while IFS= read -r` sees them: an unterminated last line is
        # not read.
        tags = self._stdin.read().split("\n")[:-1]
        tag, note = NativeTag.newest(tags, *args)
        if note is not None:
            self._say([(ERR, note)])
        if tag is None:
            raise _Refused("")
        self._print(tag)

    def check_release_tag(self, args: list[str]) -> None:
        """Refuse a release tag without a date label."""
        ok, message = NativeTag.release_tag_problem(args[0])
        if message:
            self._say([(ERR, message)])
        if not ok:
            raise _Refused("")

    def require_clean_tree(self, args: list[str]) -> None:
        """No tracked change in the checkout at cwd (<pwd> names it in the message)."""
        self._verdict(*ReleaseRepo.clean_tree(args[0]))

    def require_pushed(self, args: list[str]) -> None:
        """HEAD of <dir> is on an origin branch, after a fetch."""
        self._verdict(*ReleaseRepo.pushed(args[0]))

    def release_gates(self, args: list[str]) -> None:
        """Every release gate's ok/FAIL line; rc 1 if one failed, 2 on a bad key."""
        try:
            values = ReleaseGates.parse(args)
        except KeyError as error:
            raise _Refused(f"unknown key '{error.args[0]}'", end="", rc=2) from None
        lines = ReleaseGates.run(values)
        self._verdict(all(passed for passed, _ in lines), lines)

    def release_ready(self, args: list[str]) -> None:
        """Write the ready-marker of a release that passed its gates."""
        prerelease, marker, *release = args[:6]
        problem = ReleaseGates.ready(marker, release, args[6:], prerelease == "1")
        if problem is not None:
            raise _Refused(problem, end="")
        self._print(
            f"READY: {release[1]} passed every gate; nothing was published. Publish "
            "it with: bash tuned/publish.sh <variant>"
        )

    def check_wheel_label(self, args: list[str]) -> None:
        """Refuse a wheel file name without the date-form local version."""
        ok, message = WheelLabel.problem(args[0])
        if message:
            self._say([(ERR, message)])
        if not ok:
            raise _Refused("")

    def wheel_version(self, args: list[str]) -> None:
        """Print the version segment of a wheel file name."""
        version, message = WheelLabel.version(args[0], args[1])
        if version is None:
            self._say([(ERR, message)])
            raise _Refused("")
        self._print(version)

    def write_sha256_sidecar(self, args: list[str]) -> None:
        """Write and check <file>.sha256; print its base name."""
        message = Sha256Sidecar.write(args[0])
        if message is not None:
            self._say([(ERR, message)])
            raise _Refused("")
        self._print(f"Checksum: {basename(args[0])}.sha256")

    def verify_sha256_sidecar(self, args: list[str]) -> None:
        """<file>.sha256 exists and matches; quiet on success."""
        message = Sha256Sidecar.verify(args[0])
        if message is not None:
            self._say([(ERR, message)])
            raise _Refused("")

    def publish_release(self, args: list[str]) -> None:
        """gh release create, after the clean-tree, pushed, tag and wheel checks."""
        pwd, prerelease, target, *release = args[:7]
        publisher = self._publisher(pwd)
        if not publisher.publish_release(release, args[7:], prerelease == "1", target):
            raise _Refused("")

    def publish_ready(self, args: list[str]) -> None:
        """publish.sh: check the ready-marker's record, publish it, retire it."""
        pwd, target, marker = args
        if not self._publisher(pwd).publish_ready(marker, target):
            raise _Refused("")

    def assert_versioned_runpath(self, args: list[str]) -> None:
        """Refuse libraries whose RUNPATH goes through /usr/local/cuda[-<major>]."""
        errors = [LoaderCheck.unversioned_runpath(path) for path in args]
        self._say([(ERR, error) for error in errors if error is not None])
        if any(error is not None for error in errors):
            raise _Refused("")

    def verify_toolkit_libs(self, args: list[str]) -> None:
        """Refuse CUDA libraries that ldd resolves outside <cuda-home>."""
        cuda_home, lib_dir, *paths = args
        if not lib_dir:
            raise _Refused("no toolkit loaded (call gpu_tuned_load_toolkit first)")
        failed = False
        for path in paths:
            errors = LoaderCheck.toolkit_libs(path, cuda_home, lib_dir)
            self._say([(ERR, error) for error in errors])
            failed = failed or bool(errors)
        if failed:
            raise _Refused("")

    def so_has_device_code(self, args: list[str]) -> None:
        """rc 0 with device code, 1 without, 2 (with the ERROR) when it cannot tell."""
        code, message = SonameGate(args[0]).has_device_code(args[1])
        if message is not None:
            self._say([(ERR, message)])
        if code:
            raise _Refused("", rc=code)

    def verify_jit_cache(self, args: list[str]) -> None:
        """The jit-cache gate: every device module single-arch, no PTX, toolkit OK."""
        cuda_home, lib_dir, *rest = args
        if len(rest) < 3 or not rest[0]:
            raise _Refused("need <arch> <display-prefix> <dir>...", end="")
        arch, prefix, *dirs = rest
        self._checked(*JitCacheGate(cuda_home, lib_dir).check(arch, prefix, dirs))

    def so_mark_for(self, args: list[str]) -> None:
        """Print the mark a shared object must carry; rc 1 when it cannot be told."""
        cuda_home, path, variant, toolkit = args
        mark, said = SonameGate(cuda_home).mark_for(path, variant, toolkit)
        self._say([(OUT if out else ERR, text) for out, text in said])
        if not mark:
            raise _Refused("")
        self._print(mark)

    def axes_manifest(self, args: list[str]) -> None:
        """Write the rename manifest; nothing is written when a name fails."""
        cuda_home, so_mark = args[0], args[1]
        stage, variant, toolkit, out = (args[2:6] + ["", "", "", ""])[:4]
        names = args[6:]
        if not isdir(stage) or not out or not names:
            raise _Refused(
                "need <stage-dir> <variant> <toolkit> <out-manifest> <name>...",
                end="",
            )
        target = [variant, toolkit, so_mark]
        lines, said = SonameGate(cuda_home).axes_manifest(stage, names, target)
        self._say([(OUT if on_out else ERR, text) for on_out, text in said])
        if lines is None:
            raise _Refused("")
        try:
            Path(out).write_text(
                "".join(f"{line}\n" for line in lines),
                encoding="utf-8",
                errors="surrogateescape",
            )
        except OSError as error:
            raise _Refused(f"cannot write {out} ({error.strerror})") from None

    def verify_so_axes(self, args: list[str]) -> None:
        """The F1 gate over a stage's files, given in the shell's glob order."""
        cuda_home, stage, variant, toolkit, manifest, keep = args[:6]
        gate = SonameGate(cuda_home)
        target = [variant, toolkit, manifest]
        self._verdict(*gate.verify_axes(stage, args[6:], target, keep))

    def verify_unique_sonames(self, args: list[str]) -> None:
        """The unique-identity gate over a stage's files, in the glob order."""
        stage, manifest, keep, assume, mark_re, so_mark = args[:6]
        mark_re = mark_re or SonameGate.default_mark_re(so_mark)
        patterns = [keep, assume, mark_re]
        self._verdict(*SonameGate.verify_unique(stage, args[6:], manifest, patterns))

    def verify_arch(self, args: list[str]) -> None:
        """The library's cubins are exactly the one requested architecture."""
        self._checked(*CudaCheck.arch(args[0], args[1]))

    def verify_cuda_compat(self, args: list[str]) -> None:
        """The NEEDED CUDA runtime has the build's CUDA major."""
        self._checked(*CudaCheck.cuda_compat(args[0], args[1]))

    def verify_cccl_version(self, args: list[str]) -> None:
        """The fetched CCCL is at least the minimum version."""
        self._checked(*CudaCheck.cccl_version(args[0], args[1]))

    def verify_cccl_toolkit_match(self, args: list[str]) -> None:
        """A resolved CMake package directory is from the build's CUDA toolkit."""
        cuda_home, strict, dep_dir, package, expected = args
        dep = [dep_dir, package]
        self._checked(
            *CudaCheck.cccl_toolkit_match(dep, expected, cuda_home, strict == "1")
        )

    def verify_bundled_cuda_flavor(self, args: list[str]) -> None:
        """No bundled system file belongs to a package built for another CUDA."""
        self._checked(*CudaCheck.bundled_flavor(args[0], args[1:]))

    def _checked(self, rc: int, lines: list[tuple[bool, str]]) -> None:
        """Print (on_stdout, text) lines in order; exit <rc>."""
        self._say([(OUT if on_stdout else ERR, text) for on_stdout, text in lines])
        if rc:
            raise _Refused("", rc=rc)

    def _publisher(self, pwd: str) -> ReleasePublish:
        """A ReleasePublish whose lines go to this command's streams, flushed."""
        return ReleasePublish(
            GhCli(),
            lambda on_stdout, text: self._say([(OUT if on_stdout else ERR, text)]),
            pwd,
        )

    def _pip_requirements(self, python: str, pytest_spec: str) -> PipRequirements:
        """A PipRequirements whose lines go to this command's streams, flushed.

        stdout is flushed before each line so that what a child prints on the
        inherited streams stays in order with ours.
        """

        def say(on_stdout: bool, text: str) -> None:
            self._say([(OUT if on_stdout else ERR, text)])

        self._stdout.flush()
        return PipRequirements(python, pytest_spec, say)

    def _verdict(self, passed: bool, lines: list[tuple[bool, str]]) -> None:
        """Print (on_stdout, text) lines in order; rc 1 unless <passed>."""
        self._say([(OUT if on_stdout else ERR, text) for on_stdout, text in lines])
        if not passed:
            raise _Refused("")

    def _say(self, lines: Lines) -> None:
        """Each (stream, text) line, flushed, so stdout and stderr keep their order."""
        for stream_name, text in lines:
            stream = self._stdout if stream_name == OUT else self._stderr
            stream.write(f"{text}\n")
            stream.flush()

    @staticmethod
    def _write_lines(stream: TextIO, lines: list[str]) -> None:
        """Each line to <stream>, newline-terminated."""
        for line in lines:
            stream.write(f"{line}\n")

    @staticmethod
    def _variant(args: list[str]) -> str:
        """The variant label of a host check, "<unset>" as in bash when not given."""
        return args[1] if len(args) > 1 and args[1] else "<unset>"

    def _print(self, text: str) -> None:
        """One line of the command's answer on stdout."""
        self._stdout.write(f"{text}\n")

    @staticmethod
    def _dir_remote(args: list[str]) -> tuple[str, str]:
        """[<dir>] [<remote>], defaulted as bash's ${1:-.} ${2:-origin} (empty too)."""
        directory = args[0] if args and args[0] else "."
        remote = args[1] if len(args) > 1 and args[1] else "origin"
        return directory, remote

    @staticmethod
    def _read_labels(stream: TextIO) -> list[DateLabel]:
        """The labels on <stream>, one a line; a line that is no label matches none."""
        labels = []
        for line in stream.read().splitlines():
            try:
                labels.append(DateLabel.parse(line))
            except ValueError:
                continue
        return labels
