"""One CUDA toolkit definition (toolkits/<id>.env), selected and verified.

Port of gpu_tuned_select_toolkit, gpu_tuned_load_toolkit and the nvcc part of
gpu_tuned_verify_toolkit. The toolkit is always named (CUDA_TAG or CUDA_VER), never
defaulted or guessed; the interactive prompt of the bash loader is not ported.
"""

import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from subprocess import run
from typing import Mapping, Optional

from tuned_common.env_file import EnvFile

logger = logging.getLogger(__name__)

_REQUIRED = (
    "TOOLKIT_ID",
    "TOOLKIT_CUDA_VER",
    "TOOLKIT_CUDA_HOME",
    "TOOLKIT_NVCC_RELEASE",
)
_RELEASE_RE = re.compile(r"release ([0-9]+\.[0-9]+), V([0-9.]+)")


@dataclass(frozen=True)
class ToolkitSpec:
    """A toolkit as its data files define it, for one variant."""

    tag: str
    cuda_ver: str
    cuda_home: Path
    nvcc_release: str
    nccl_version: str

    @property
    def nvcc(self) -> Path:
        """The toolkit's own nvcc (nvcc.exe on Windows)."""
        name = "nvcc.exe" if os.name == "nt" else "nvcc"
        return self.cuda_home / "bin" / name

    @classmethod
    def select(
        cls, data_dir: Path, variant: str, env: Optional[Mapping[str, str]] = None
    ) -> "ToolkitSpec":
        """Load the toolkit named by CUDA_TAG (cu134) or CUDA_VER (13.4) in <env>.

        Args:
            data_dir: the common-data directory (holds toolkits/).
            variant: selects the optional toolkits/<variant>-<id>.env override,
                which is where a native-Windows variant sets its CUDA home.
            env: defaults to os.environ.

        Raises:
            ValueError: no toolkit named, unknown id, a tag/version conflict, a
                malformed file, or a CUDA_HOME that differs from the toolkit's.
        """
        env = os.environ if env is None else env
        tag, ver = env.get("CUDA_TAG", ""), env.get("CUDA_VER", "")
        if not tag and ver:
            tag = "cu" + ver.replace(".", "")
        defined = sorted(
            p.stem
            for p in (data_dir / "toolkits").glob("*.env")
            if "-cu"
            not in p.stem  # <variant>-<id>.env files are overrides, any variant's
        )
        if not tag:
            raise ValueError(
                "no toolkit specified; name it with CUDA_TAG (e.g. cu134) or CUDA_VER "
                f"(e.g. 13.4). Defined: {' '.join(defined)}"
            )
        base = data_dir / "toolkits" / f"{tag}.env"
        if not base.is_file():
            raise ValueError(f"no toolkit file {base}; defined: {' '.join(defined)}")
        values = EnvFile.read(base)
        override = data_dir / "toolkits" / f"{variant}-{tag}.env"
        if override.is_file():
            values.update(EnvFile.read(override))
            logger.info("toolkit %s: per-variant override %s", tag, override.name)
        missing = [k for k in _REQUIRED if not values.get(k)]
        if missing:
            raise ValueError(f"{base} does not set {', '.join(missing)}")
        if values["TOOLKIT_ID"] != tag:
            raise ValueError(
                f"{base} sets TOOLKIT_ID={values['TOOLKIT_ID']}, expected {tag}"
            )
        if ver and ver != values["TOOLKIT_CUDA_VER"]:
            raise ValueError(
                f"CUDA version {ver} conflicts with toolkit {tag} "
                f"(CUDA {values['TOOLKIT_CUDA_VER']})"
            )
        home = Path(values["TOOLKIT_CUDA_HOME"])
        preset = env.get("CUDA_HOME", "")
        if preset and Path(preset) != home:
            raise ValueError(
                f"CUDA_HOME is {preset!r} but toolkit {tag} requires {home}; unset it"
            )
        return cls(
            tag=tag,
            cuda_ver=values["TOOLKIT_CUDA_VER"],
            cuda_home=home,
            nvcc_release=values["TOOLKIT_NVCC_RELEASE"],
            nccl_version=values.get("TOOLKIT_NCCL_VERSION", "none"),
        )

    def nvcc_version(self) -> str:
        """Verify nvcc reports the declared release; return its full version (13.4.92).

        Raises:
            ValueError: nvcc missing, unreadable, or reporting another release.
        """
        if not self.nvcc.is_file():
            raise ValueError(
                f"{self.nvcc} not found; toolkit {self.tag} is not installed"
            )
        out = run(
            [str(self.nvcc), "--version"], capture_output=True, text=True, check=False
        )
        match = _RELEASE_RE.search(out.stdout)
        if match is None:
            raise ValueError(f"cannot read 'release X.Y' from {self.nvcc} --version")
        if match.group(1) != self.nvcc_release:
            raise ValueError(
                f"{self.nvcc} reports release {match.group(1)}, toolkit {self.tag} "
                f"declares {self.nvcc_release}"
            )
        return match.group(2)

    def check_path(self, path: str) -> None:
        """Require the first nvcc on <path> to be this toolkit's (gpu_tuned_check_toolkit_path).

        Raises:
            ValueError: no nvcc on <path>, or the first one is another toolkit's.
        """
        first = shutil.which("nvcc", path=path)
        if first is None:
            raise ValueError(
                f"no nvcc on PATH; expected {self.cuda_home / 'bin'} first"
            )
        if not Path(first).resolve().is_relative_to(self.cuda_home.resolve()):
            raise ValueError(
                f"the first nvcc on PATH is {first}, not under {self.cuda_home}"
            )
