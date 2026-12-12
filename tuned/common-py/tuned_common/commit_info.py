"""One commit's identity, date and subject, read through named git format fields."""

import logging
from dataclasses import dataclass

from tuned_common.git_fields import GitFields

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CommitInfo:
    """A commit as git log reports it; committer_date follows the call's --date option."""

    sha: str = GitFields.field("%H")
    committer_date: str = GitFields.field("%cd")
    subject: str = GitFields.field("%s")
