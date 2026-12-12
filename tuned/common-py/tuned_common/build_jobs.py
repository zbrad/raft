"""The default parallel job count (port of gpu_tuned_jobs)."""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


class BuildJobs:
    """The largest prime not above nproc-2 (a house preference, see tuned-common.sh)."""

    @staticmethod
    def default(nproc: Optional[int] = None) -> int:
        """Jobs for <nproc> CPUs (default: GPU_TUNED_NPROC, else os.cpu_count())."""
        if nproc is None:
            nproc = int(os.environ.get("GPU_TUNED_NPROC") or os.cpu_count() or 1)
        n = nproc - 2
        if n < 2:
            return 1
        while n > 2 and any(n % d == 0 for d in range(2, int(n**0.5) + 1)):
            n -= 1
        return n
