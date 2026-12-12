"""tuned_common: the Python port of tuned-common.sh, one implementation for Linux and Windows.

Started 2026-12-09 for the native-Windows variants (rtx50-win first), which the bash library
cannot build: its host gate refuses them on purpose. Ported so far: device and toolkit
definitions, the host gate, release labels and native tags, the per-toolkit build tree and
the default job count. tuned-common.sh stays the Linux implementation until each piece is
ported and checked against it (tests/test_py_parity.py runs both through WSL).

Shared building blocks: GitRepo runs every git call (keyword options, and log_record
reads a commit into a dataclass of named GitFields, such as CommitInfo); DateLabel and
BuildTarget are the validated values the label, tag and build-tree code passes around;
GitHubRemote is the github.com owner/name a remote URL names; GhCli runs every gh call,
and CliOptions spells keyword arguments as long options for both runners.
ForkRepo joins them for a fork checkout: upstream's default branch, GitHub's parent
check by repository ID, and the dotfiles quarantine tool.
"""
