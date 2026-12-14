"""The JSON build-info stamp of a shared object (docs/ARCHITECTURE.md H7): the fields
gpu_tuned_stamp_lib_json writes, embedded with objcopy and read back.

Lifted from tuned_common.shell_commands (2026-12-13) so a Python driver such as a
consumer's tuned/package.py stamps exactly as the bridge does: the given fields, the
checkout's provenance fields (CheckoutProvenance at <checkout>, the caller's working
directory in bash) that were not given, and built=<UTC time>. The library fields and
the nvcc version are built here as gpu_tuned_stamp_lib_json builds them in bash.

Errors come back as the ERROR lines bash printed, naming the function bash called.
"""

from collections.abc import Mapping
from datetime import datetime, timezone
from logging import getLogger
from os.path import basename
from pathlib import Path
from re import match
from subprocess import DEVNULL, PIPE
from subprocess import run as run_process
from typing import Optional

from tuned_common.build_info import BuildInfo
from tuned_common.checkout_provenance import CheckoutProvenance

logger = getLogger(__name__)


class LibStamp:
    """Builds, embeds and checks the stamp of one checkout's build."""

    def __init__(self, upstream_ref: str, checkout: Path) -> None:
        """<upstream_ref> is $GPU_TUNED_UPSTREAM_REF; <checkout> the repo root."""
        self.upstream_ref = upstream_ref
        self.checkout = checkout

    def full_json(self, given: list[str]) -> tuple[Optional[str], str]:
        """(build_info_full's object, "") or (None, gpu_tuned_build_info_json's ERROR)."""
        names = {field.split("=", 1)[0].split(":", 1)[0] for field in given}
        auto = [
            line
            for line in CheckoutProvenance(self.checkout).fields("", self.upstream_ref)
            if line.split("=", 1)[0].split(":", 1)[0] not in names
        ]
        built = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            return BuildInfo.json_text([*given, *auto, f"built={built}"]), ""
        except ValueError as error:
            return None, f"ERROR: gpu_tuned_build_info_json: {error}."

    def stamp(self, elf: Path, given: list[str]) -> tuple[bool, list[str]]:
        """Embed the stamp, then read back release, variant and cuda.tag.

        (stamped, ERROR lines). objcopy writes its own error to this process's stderr
        and adds no line here, as in bash: flush your own stderr before calling. The
        expected values are the given fields of those names.
        """
        text, problem = self.full_json(given)
        if text is None:
            return False, [problem]
        try:
            if not BuildInfo.embed(elf, text):
                return False, []
        except OSError as error:
            return False, [
                f"ERROR: gpu_tuned_stamp_lib_json: cannot run objcopy ({error})."
            ]
        wanted = ("release=", "variant=", "cuda.tag=")
        expected = [
            next((field for field in given if field.startswith(name)), name)
            for name in wanted
        ]
        try:
            read = BuildInfo.read(elf)
        except (OSError, ValueError) as error:
            return False, [f"ERROR: gpu_tuned_read_build_info: {error}."]
        problems = [
            f"ERROR: gpu_tuned_verify_build_info_json: {problem}."
            for problem in BuildInfo.mismatches(read, expected)
        ]
        return not problems, problems

    @staticmethod
    def lib_fields(
        elf: str, package: str, release: str, env: Mapping[str, str], nvcc: str
    ) -> list[str]:
        """The fields gpu_tuned_stamp_lib_json passes before the caller's own.

        <env> holds GPU_TUNED_VARIANT, GPU_TUNED_HW_LABEL, GPU_TUNED_CUDA_ARCH, CUDA_TAG
        and CUDA_VER, as env.sh exports them; <nvcc> is nvcc_version's answer.
        """
        return [
            f"package={package}",
            f"component={basename(elf)}",
            f"release={release}",
            f"variant={env.get('GPU_TUNED_VARIANT', '')}",
            f"hardware={env.get('GPU_TUNED_HW_LABEL', '')}",
            f"arch=sm_{env.get('GPU_TUNED_CUDA_ARCH', '')}",
            f"cuda.tag={env.get('CUDA_TAG', '')}",
            f"cuda.version={env.get('CUDA_VER', '')}",
            f"cuda.nvcc={nvcc or 'unknown'}",
        ]

    @staticmethod
    def nvcc_version(cuda_home: str) -> str:
        """The V<x.y.z> of `<cuda_home>/bin/nvcc --version`, "" when there is none."""
        try:
            done = run_process(
                [f"{cuda_home}/bin/nvcc", "--version"],
                stdin=DEVNULL,
                stdout=PIPE,
                stderr=DEVNULL,
                check=False,
            )
        except OSError:
            return ""
        for line in done.stdout.decode("utf-8", "surrogateescape").split("\n"):
            found = match(r".*release [0-9.]*, V([0-9.]*)", line)
            if found is not None:
                return found.group(1)
        return ""
