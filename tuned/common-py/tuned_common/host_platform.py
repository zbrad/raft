"""The host gate: gpu_tuned_assert_platform and gpu_tuned_assert_host_os in one place.

A variant name is only a string; without this gate a Windows variant could be built on
Linux (or the reverse) and the artifact labelled as something it is not.
"""

import logging
import platform
import sys

from tuned_common.device_spec import DeviceSpec

logger = logging.getLogger(__name__)

# Windows and Python spell CPU architectures differently from uname -m, which the device
# files use (see devices/rtx50-win.conf and n1x-win.conf).
_MACHINE_NAMES = {
    "amd64": "x86_64",
    "x86_64": "x86_64",
    "arm64": "aarch64",
    "aarch64": "aarch64",
}


class HostPlatform:
    """Describes this host in the device files' vocabulary and checks it against one."""

    @staticmethod
    def os_name() -> str:
        """linux, windows or darwin. WSL is linux, deliberately (it builds Linux ELFs)."""
        if sys.platform.startswith("linux"):
            return "linux"
        if sys.platform == "win32":
            return "windows"
        if sys.platform == "darwin":
            return "darwin"
        return sys.platform

    @staticmethod
    def machine() -> str:
        """The CPU architecture as uname -m spells it (x86_64, aarch64)."""
        raw = platform.machine()
        return _MACHINE_NAMES.get(raw.lower(), raw)

    @classmethod
    def assert_matches(cls, device: DeviceSpec) -> None:
        """Refuse a variant whose platform or host OS is not this host's.

        Raises:
            ValueError: the host differs from the device file.
        """
        if cls.machine() != device.platform:
            raise ValueError(
                f"variant {device.variant!r} is for platform {device.platform!r}, "
                f"but this host is {cls.machine()!r}"
            )
        if cls.os_name() != device.host_os:
            raise ValueError(
                f"variant {device.variant!r} declares GPU_TUNED_HOST_OS="
                f"{device.host_os!r}, but this host is {cls.os_name()!r}"
            )
        logger.debug(
            "host matches %s (%s, %s)", device.variant, device.platform, device.host_os
        )
