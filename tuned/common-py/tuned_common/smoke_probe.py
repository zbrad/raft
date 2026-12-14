"""The probe gpu_tuned_smoke_wheel runs inside the clean throwaway venv.

Run as a script (fed on stdin), never imported from tuned_common: the venv must see only
what a user of the wheel would, so this file imports the standard library and nothing
else, and tuned-common.sh feeds it to `python -I -` from an empty directory, as it fed
the heredoc, which also keeps this file's directory off sys.path. It replaced the
heredoc in gpu_tuned_smoke_wheel on 2026-12-12 and prints the same key=value lines,
which the bash function checks:

    dists=<every installed version of <dist-name>, sorted, comma-separated>
    module_version=<import-name>.__version__
    module_file=<import-name>.__file__
    cuda_available=, cuda_version=, capability=, matmul_ok=   (import-name torch only)

Usage: python -I - <dist-name> <import-name> < smoke_probe.py
"""

from importlib import import_module
from importlib.metadata import distributions
from re import sub
from sys import argv
from sys import exit as sys_exit
from sys import stdout
from typing import Any


class SmokeProbe:
    """Loads one module the way a user of the wheel would, and reports what it found."""

    @staticmethod
    def main(args: list[str]) -> int:
        """Print the key=value lines for <dist-name> <import-name>; rc 64 on misuse.

        An import that fails raises, as the heredoc did: the traceback is the report
        gpu_tuned_smoke_wheel shows.
        """
        if len(args) != 2:
            stdout.write("usage: smoke_probe.py <dist-name> <import-name>\n")
            return 64
        dist, name = args
        versions = sorted(
            d.version
            for d in distributions()
            if SmokeProbe._canonical(d.metadata["Name"] or "")
            == SmokeProbe._canonical(dist)
        )
        SmokeProbe._put("dists", ",".join(versions))
        module = import_module(name)
        SmokeProbe._put("module_version", getattr(module, "__version__", ""))
        SmokeProbe._put("module_file", getattr(module, "__file__", ""))
        if name == "torch":
            SmokeProbe._torch(module)
        return 0

    @staticmethod
    def _torch(torch: Any) -> None:
        """CUDA availability and version, the device capability, a small GPU matmul."""
        cuda = torch.cuda
        SmokeProbe._put("cuda_available", cuda.is_available())
        SmokeProbe._put("cuda_version", torch.version.cuda)
        if cuda.is_available():
            SmokeProbe._put("capability", "%d.%d" % cuda.get_device_capability(0))
            a = torch.arange(16, dtype=torch.float32, device="cuda").reshape(4, 4)
            same = torch.allclose((a @ a).cpu(), a.cpu() @ a.cpu())
            SmokeProbe._put("matmul_ok", bool(same))

    @staticmethod
    def _put(key: str, value: object) -> None:
        """One key=value line, the value as str() gives it (None -> "None")."""
        stdout.write(f"{key}={value}\n")

    @staticmethod
    def _canonical(name: str) -> str:
        """A distribution name normalized as PEP 503 does."""
        return sub(r"[-_.]+", "-", name).lower()


if __name__ == "__main__":
    sys_exit(SmokeProbe.main(argv[1:]))
