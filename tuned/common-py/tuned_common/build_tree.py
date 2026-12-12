"""The per-toolkit output tree, tuned/build/<cuda-tag>/ (docs/ARCHITECTURE.md C2).

Port of gpu_tuned_cuda_subdir, gpu_tuned_out_dir and gpu_tuned_claim_toolkit_tree.
"""

import logging
import re
from pathlib import Path
from typing import Literal, TypeAlias

from tuned_common.build_target import BuildTarget

logger = logging.getLogger(__name__)

_CUDA_TAG_RE = re.compile(r"^cu[0-9]{3,4}$")
OutKind: TypeAlias = Literal["build", "dist", "releases"]
_KINDS = {"build": "cmake", "dist": "dist", "releases": "releases"}


class BuildTree:
    """tuned/build/<cuda-tag>/ under one repo, owned by one variant."""

    def __init__(self, repo_root: Path, target: BuildTarget) -> None:
        """Name the tree for <target>; nothing is created until claim().

        Raises:
            ValueError: the cuda tag is not cu<3-4 digits> (stricter than a release
                tag's cu<digits>, as gpu_tuned_cuda_subdir is in bash).
        """
        if _CUDA_TAG_RE.match(target.cuda_tag) is None:
            raise ValueError(
                f"cuda tag {target.cuda_tag!r} is not of the form cu<3-4 digits> "
                f"(e.g. cu134)"
            )
        self._target = target
        self._root = repo_root / "tuned" / "build" / target.cuda_tag

    @property
    def root(self) -> Path:
        """tuned/build/<cuda-tag>."""
        return self._root

    def out_dir(self, kind: OutKind) -> Path:
        """build -> cmake/, dist -> dist/, releases -> releases/.

        Raises:
            ValueError: an unknown kind.
        """
        if kind not in _KINDS:
            raise ValueError(
                f"unknown kind {kind!r} (expected build, dist or releases)"
            )
        return self._root / _KINDS[kind]

    def claim(self) -> None:
        """Create the tree and record the target's variant in .variant; refuse another's.

        Raises:
            ValueError: the tree was last used by a different variant.
        """
        variant = self._target.variant
        self._root.mkdir(parents=True, exist_ok=True)
        marker = self._root / ".variant"
        if marker.is_file():
            owner = marker.read_text(encoding="utf-8").strip()
            if owner != variant:
                raise ValueError(
                    f"{self._root} was built for variant {owner!r}, not {variant!r}; "
                    f"use a separate checkout for another variant"
                )
            return
        marker.write_text(f"{variant}\n", encoding="utf-8", newline="\n")
        logger.info("claimed %s for %s", self._root, variant)
