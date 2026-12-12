"""One device definition (devices/<variant>.conf).

Python counterpart of the `source devices/<variant>.conf` step in each consumer's env.sh.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from tuned_common.build_target import BuildTarget
from tuned_common.env_file import EnvFile

logger = logging.getLogger(__name__)

_KEYS = (
    "GPU_TUNED_VARIANT",
    "GPU_TUNED_PLATFORM",
    "GPU_TUNED_HOST_OS",
    "GPU_TUNED_CUDA_ARCH",
    "GPU_TUNED_HW_LABEL",
)


@dataclass(frozen=True)
class DeviceSpec:
    """The hardware facts of one variant, shared by every consumer."""

    variant: str
    platform: str
    host_os: str
    cuda_arch: str
    hw_label: str

    @property
    def cmake_arch(self) -> str:
        """The bare arch CMake takes (120a -> 120); llama.cpp adds the suffix itself."""
        return "".join(c for c in self.cuda_arch if c.isdigit())

    @staticmethod
    def variants(data_dir: Path) -> list[str]:
        """Every variant with a device file in <data_dir>/devices, sorted."""
        return sorted(p.stem for p in (data_dir / "devices").glob("*.conf"))

    @classmethod
    def load(cls, data_dir: Path, variant: str) -> "DeviceSpec":
        """Read <data_dir>/devices/<variant>.conf.

        Raises:
            ValueError: malformed variant, missing file or key, or a file that names
                another variant.
        """
        if not BuildTarget.valid_variant(variant):
            raise ValueError(f"variant {variant!r} is malformed (e.g. gb10, rtx50-win)")
        path = data_dir / "devices" / f"{variant}.conf"
        if not path.is_file():
            known = cls.variants(data_dir)
            raise ValueError(f"no device file {path}; defined: {' '.join(known)}")
        values = EnvFile.read(path)
        missing = [k for k in _KEYS if not values.get(k)]
        if missing:
            raise ValueError(f"{path} does not set {', '.join(missing)}")
        if values["GPU_TUNED_VARIANT"] != variant:
            raise ValueError(
                f"{path} sets GPU_TUNED_VARIANT={values['GPU_TUNED_VARIANT']}, "
                f"expected {variant}"
            )
        return cls(
            variant=variant,
            platform=values["GPU_TUNED_PLATFORM"],
            host_os=values["GPU_TUNED_HOST_OS"],
            cuda_arch=values["GPU_TUNED_CUDA_ARCH"],
            hw_label=values["GPU_TUNED_HW_LABEL"],
        )
