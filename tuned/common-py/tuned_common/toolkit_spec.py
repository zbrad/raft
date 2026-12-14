"""One CUDA toolkit definition (toolkits/<id>.env), selected and verified.

Port of gpu_tuned_select_toolkit, gpu_tuned_load_toolkit and the nvcc part of
gpu_tuned_verify_toolkit. The toolkit is always named (CUDA_TAG or CUDA_VER), never
defaulted or guessed; the interactive prompt of the bash loader is not ported. Since
2026-12-11 gpu_tuned_load_toolkit reads the files through read() and defined()
(tuned_common.shell_commands toolkit-env and toolkit-list), and since 2026-12-12
gpu_tuned_verify_toolkit checks nvcc and NCCL through verify_install() (verify-toolkit).
"""

import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from subprocess import run
from typing import Mapping, Optional

from os import X_OK, access
from re import search
from shutil import which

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
        defined = cls.defined(data_dir)
        if not tag:
            raise ValueError(
                "no toolkit specified; name it with CUDA_TAG (e.g. cu134) or CUDA_VER "
                f"(e.g. 13.4). Defined: {' '.join(defined)}"
            )
        base = data_dir / "toolkits" / f"{tag}.env"
        if not base.is_file():
            raise ValueError(f"no toolkit file {base}; defined: {' '.join(defined)}")
        values = cls.read(data_dir, variant, tag)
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

    @staticmethod
    def defined(data_dir: Path) -> list[str]:
        """The toolkit ids under <data_dir>/toolkits, sorted.

        A <variant>-<id>.env file (any variant's) is an override, not a toolkit.
        """
        return sorted(
            p.stem for p in (data_dir / "toolkits").glob("*.env") if "-cu" not in p.stem
        )

    @staticmethod
    def read(data_dir: Path, variant: str, tag: str) -> dict[str, str]:
        """Every key toolkits/<tag>.env sets, with toolkits/<variant>-<tag>.env on top.

        Port of the reading half of gpu_tuned_load_toolkit, which sourced both files;
        these are read as plain KEY="value" lines instead (EnvFile), never run.

        Raises:
            ValueError: no such toolkit file, a malformed line, a required key unset,
                or a TOOLKIT_ID that is not <tag>.
        """
        base = data_dir / "toolkits" / f"{tag}.env"
        if not base.is_file():
            raise ValueError(f"no toolkit file {base}")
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
        return values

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

    def verify_install(self) -> tuple[str, list[str]]:
        """The install matches the definition: gpu_tuned_verify_toolkit, as bash did it.

        nvcc is <cuda_home>/bin/nvcc and executable, its first "release X.Y" is the
        declared one, and (nccl_version set and not "none") dpkg's libnccl2 is that
        version. The PATH gate (gpu_tuned_check_toolkit_path) is not here: it stays in
        bash, which knows what the shell resolves.

        Returns:
            (the OK line, warnings): a missing dpkg-query is a warning, not a failure.

        Raises:
            ValueError: with bash's message, for the first check that fails.
        """
        nvcc = f"{self.cuda_home}/bin/nvcc"
        if not (Path(nvcc).is_file() and access(nvcc, X_OK)):
            raise ValueError(f"{nvcc} not found; toolkit {self.tag} is not installed.")
        try:
            out = run([nvcc, "--version"], capture_output=True, text=True, check=False)
            found_match = search(r"release ([0-9]+\.[0-9]+)", out.stdout)
        except OSError:
            found_match = None
        found = found_match.group(1) if found_match is not None else ""
        if found != self.nvcc_release:
            raise ValueError(
                f"{nvcc} reports release '{found}', toolkit {self.tag} declares "
                f"{self.nvcc_release}."
            )
        warnings: list[str] = []
        nccl = self.nccl_version
        if nccl and nccl != "none":
            dpkg = which("dpkg-query")
            if dpkg is None:
                warnings.append(f"dpkg-query not found; NCCL {nccl} not checked.")
            else:
                query = [dpkg, "-W", "-f=${Version}", "libnccl2"]
                have = run(query, capture_output=True, text=True, check=False)
                installed = have.stdout.rstrip("\n")
                if installed != nccl:
                    raise ValueError(
                        f"libnccl2 is '{installed or 'not installed'}', toolkit "
                        f"{self.tag} declares {nccl}."
                    )
        ok = f"OK: toolkit {self.tag}: nvcc {found} at {self.cuda_home}"
        if nccl == "none":
            ok += ", no system NCCL (a pinned zbrad/nccl release is the only NCCL)"
        elif nccl:
            ok += f", libnccl2 {nccl}"
        return ok, warnings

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
