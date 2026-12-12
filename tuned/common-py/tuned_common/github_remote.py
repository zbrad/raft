"""A git remote URL in its public form, and the GitHub owner/name it names.

Port of tuned-common.sh: gpu_tuned_public_repo_url and the
`sed 's#^https://github.com/##'` its callers apply, as a value type parsed once:
upstream_sync.py and migrate_fork_to_current.py name repos to gh this way.
"""

import re
from dataclasses import dataclass
from typing import Optional

# The same four rewrites, in the same order, as gpu_tuned_public_repo_url's sed.
_REWRITES = (
    (re.compile(r"\.git$"), ""),
    (re.compile(r"^ssh://[^@/]*@([^/:]+)(:[0-9]+)?/"), r"https://\1/"),
    (re.compile(r"^[^@/:]+@([^:/]+):"), r"https://\1/"),
    (re.compile(r"^(https?://)[^/@]*@"), r"\1"),
)
_GITHUB_RE = re.compile(r"^https://github\.com/([^/]+)/([^/]+)$")


@dataclass(frozen=True)
class GitHubRemote:
    """A repository on github.com: owner and name (zbrad, vllm)."""

    owner: str
    name: str

    @property
    def slug(self) -> str:
        """owner/name, as gh --repo and gh api repos/... take it."""
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        """The public https URL."""
        return f"https://github.com/{self.slug}"

    @staticmethod
    def public_url(remote_url: str) -> str:
        """The public https form of any remote URL: no .git, no user or token, no port.

        scp-like and ssh:// URLs become https; a URL that is neither (a local path) only
        loses its .git, as in the bash function.
        """
        url = remote_url
        for pattern, replacement in _REWRITES:
            url = pattern.sub(replacement, url, count=1)
        return url

    @classmethod
    def parse(cls, remote_url: str) -> Optional["GitHubRemote"]:
        """The github.com repo a remote URL names; None for another host or a path."""
        match = _GITHUB_RE.match(cls.public_url(remote_url))
        return cls(match.group(1), match.group(2)) if match else None
