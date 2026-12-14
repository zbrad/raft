"""The default parallel job count (port of gpu_tuned_jobs).

The CPU count is the one GNU nproc (coreutils 9.4) prints, so Linux builds get the same
job count they got from the bash function, and Windows builds count the same way: the
CPUs this process may run on (affinity, os.process_cpu_count), replaced by a valid
OMP_NUM_THREADS and capped by a valid OMP_THREAD_LIMIT. Measured on coreutils 9.4,
2026-12-12: OMP_NUM_THREADS=64 gives 64 on a 20-CPU host and beats taskset; "4,2" and
" 3 " read as 4 and 3; "x", "0", "5x", "-2" and "" are ignored.
"""

from logging import getLogger
from os import cpu_count
from os import environ
from os import process_cpu_count
from re import compile as re_compile
from typing import Mapping, Optional

logger = getLogger(__name__)

# gnulib's parse_omp_threads: optional blanks, a decimal number, optional blanks,
# then the end or a comma (the first entry of a list such as "4,2").
_OMP_RE = re_compile(r"^[ \t\n\v\f\r]*([0-9]+)[ \t\n\v\f\r]*(?:,.*)?$")
_INT_RE = re_compile(r"^(?:0|[1-9][0-9]*)$")


class BuildJobs:
    """The largest prime not above nproc-2 (a house preference, see tuned-common.sh)."""

    @staticmethod
    def default(nproc: Optional[int] = None) -> int:
        """Jobs for <nproc> CPUs (default: GPU_TUNED_NPROC, else BuildJobs.nproc()).

        Raises:
            ValueError: GPU_TUNED_NPROC is set but not a canonical integer.
        """
        if nproc is None:
            override = environ.get("GPU_TUNED_NPROC", "")
            if override and _INT_RE.match(override) is None:
                raise ValueError(
                    f"GPU_TUNED_NPROC={override!r} must be a canonical integer"
                )
            nproc = int(override) if override else BuildJobs.nproc()
        n = nproc - 2
        if n < 2:
            return 1
        while n > 2 and any(n % d == 0 for d in range(2, int(n**0.5) + 1)):
            n -= 1
        return n

    @staticmethod
    def nproc(env: Optional[Mapping[str, str]] = None) -> int:
        """The processing units GNU nproc reports for this process (see the module)."""
        env = environ if env is None else env
        limit = BuildJobs._omp(env.get("OMP_THREAD_LIMIT", ""))
        threads = BuildJobs._omp(env.get("OMP_NUM_THREADS", ""))
        count = threads or process_cpu_count() or cpu_count() or 1
        return min(count, limit) if limit else count

    @staticmethod
    def _omp(text: str) -> int:
        """An OMP_* thread count as nproc reads it; 0 when it is not a valid one."""
        match = _OMP_RE.match(text)
        return int(match.group(1)) if match is not None else 0
