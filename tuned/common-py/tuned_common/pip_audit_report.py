"""The dependency audit's Python steps (H9, H14): what to audit, and the verdict.

Port of the three heredocs in tuned-common.sh's gpu_tuned_audit_deps,
gpu_tuned_audit_venv and _gpu_tuned_pip_audit_verdict. The bash functions still make the
venvs and run pip and pip-audit; this class turns their output into the name==version
list pip-audit checks and into the report lines, word for word as the heredocs did.
What changed: malformed pip or pip-audit JSON is a ValueError, where the heredocs ended
in a traceback.

The requirement lists come back as (requirements, notes): requirements are name==version
lines for pip-audit, notes are the "not audited ..." and "audited as ..." lines the log
shows, so nothing is silently dropped.
"""

from logging import getLogger
from re import fullmatch, sub
from typing import Any, Optional
from urllib.parse import unquote

logger = getLogger(__name__)

PASSED = "no vulnerable package has a fix available"
NOTHING_PINNED = "the venv lists no pinned packages; the audit has nothing to check"


class PipAuditReport:
    """Selects what pip-audit checks and turns its JSON into the audit's report."""

    @staticmethod
    def from_install_report(
        report: dict[str, Any], wheel: str
    ) -> tuple[list[str], list[str]]:
        """What `pip install --dry-run --report` would install besides <wheel> itself.

        A direct-URL dependency or one resolved from a local file (our own sibling
        wheels) has a version PyPI does not know: it is a note, not a requirement.
        Both lists empty means the wheel has no runtime dependencies.

        Raises:
            ValueError: the report is not pip's install report.
        """
        own = PipAuditReport._canonical(wheel.rsplit("/", 1)[-1].split("-", 1)[0])
        requirements: list[str] = []
        notes: list[str] = []
        try:
            for item in report["install"]:
                meta = item["metadata"]
                name, version = meta["name"], meta["version"]
                if PipAuditReport._canonical(name) == own:
                    continue
                url = (item.get("download_info") or {}).get("url", "")
                if item.get("is_direct"):
                    notes.append(
                        f"not audited (direct URL, not on PyPI): {name}=={version}"
                    )
                elif url.startswith("file:"):
                    notes.append(
                        f"not audited (local wheel, not on PyPI): {name}=={version}"
                    )
                else:
                    requirements.append(f"{name}=={version}")
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"not a pip install report (missing {error})") from None
        return requirements, notes

    @staticmethod
    def from_freeze(text: str) -> tuple[list[str], list[str]]:
        """The `pip freeze --all` lines of a venv as pip-audit requirements.

        A local version (torch==2.11.0+cpu) is audited as its public base version, and
        a wheel installed from a URL or file as the version in its file name; both
        with a note. Anything else unpinned is "not audited". No requirements at all
        means the audit has nothing to check: the caller fails it (NOTHING_PINNED).
        """
        requirements: list[str] = []
        notes: list[str] = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            pinned = fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([^+\s]+)(\+\S+)?", line)
            if pinned is not None:
                name, version, local = pinned.groups()
                if local:
                    notes.append(
                        f"audited as {name}=={version} "
                        f"(installed {name}=={version}{local}, a local version)"
                    )
                requirements.append(f"{name}=={version}")
                continue
            entry = PipAuditReport._wheel_entry(line)
            if entry is None:
                notes.append(
                    f"not audited (not a pinned release or a wheel file): {line}"
                )
                continue
            name, version, file_name = entry
            notes.append(f"audited as {name}=={version} (installed from {file_name})")
            requirements.append(f"{name}=={version}")
        return requirements, notes

    @staticmethod
    def parse_allow(text: str, path: str) -> dict[str, str]:
        """Accepted advisories, id -> reason, from an allow-file's "<id>  <reason>".

        Spaces or tabs separate the id from its reason (tabs since 2026-12-12; the
        heredoc read a tab-separated line as an id with no reason).

        Raises:
            ValueError: an id without a reason.
        """
        allowed: dict[str, str] = {}
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            ident, *rest = line.split(None, 1)
            reason = rest[0] if rest else ""
            if not reason.strip():
                raise ValueError(f"{path}: '{ident}' has no reason")
            allowed[ident] = reason.strip()
        return allowed

    @staticmethod
    def verdict(
        audit: dict[str, Any], allowed: dict[str, str]
    ) -> tuple[list[str], bool]:
        """The report lines for pip-audit's JSON, and whether the audit passed.

        One ACCEPTED, VIOLATION or WARNING line per advisory, then the RESULT line. A
        fixable advisory not accepted fails; one with no fix is only a warning. Every
        dependency skipped is a failure, reported as an ERROR line and no RESULT.

        Raises:
            ValueError: the JSON is not pip-audit's.
        """
        try:
            return PipAuditReport._verdict(audit, allowed)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"not a pip-audit JSON report (missing {error})") from None

    @staticmethod
    def _verdict(
        audit: dict[str, Any], allowed: dict[str, str]
    ) -> tuple[list[str], bool]:
        """verdict() without the malformed-input translation."""
        every = audit["dependencies"]
        deps = [d for d in every if "skip_reason" not in d]
        lines = [
            f'not audited ({d["skip_reason"]}): {d["name"]}=={d.get("version", "?")}'
            for d in every
            if "skip_reason" in d
        ]
        listed = " ".join(f'{d["name"]}=={d["version"]}' for d in deps)
        lines.append(f"audited {len(deps)} packages: {listed}")
        if not deps:
            lines.append(
                "ERROR: every dependency was skipped; the audit has nothing to check."
            )
            return lines, False
        failed = False
        seen: set[tuple[str, str, str]] = set()
        for dep in deps:
            for vuln in dep.get("vulns", []):
                key = (dep["name"], dep["version"], vuln["id"])
                if key in seen:
                    continue
                seen.add(key)
                ids = {vuln["id"], *vuln.get("aliases", [])}
                accepted = next((allowed[i] for i in ids if i in allowed), None)
                fixes = ", ".join(vuln.get("fix_versions", [])) or "none"
                if accepted:
                    tag = "ACCEPTED"
                elif vuln.get("fix_versions"):
                    tag = "VIOLATION"
                else:
                    tag = "WARNING"
                reason = f" ({accepted})" if accepted else ""
                lines.append(
                    f'{tag}: {dep["name"]}=={dep["version"]} {vuln["id"]} '
                    f"fixed in: {fixes}{reason}"
                )
                failed = failed or tag == "VIOLATION"
        lines.append("RESULT: " + ("FAILED" if failed else PASSED))
        return lines, not failed

    @staticmethod
    def _wheel_entry(line: str) -> Optional[tuple[str, str, str]]:
        """(name, version, file name) of a "name @ <url-to-a-wheel>" freeze line."""
        direct = fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*) @ (\S+)", line)
        if direct is None:
            return None
        url = direct.group(2).split("#", 1)[0].split("?", 1)[0]
        file_name = unquote(url.rsplit("/", 1)[-1])
        wheel = fullmatch(r"[^/-]+-([^-+/]+)(\+[^-/]+)?-[^/]+\.whl", file_name)
        if wheel is None:
            return None
        return direct.group(1), wheel.group(1), file_name

    @staticmethod
    def _canonical(name: str) -> str:
        """A distribution name normalized as PEP 503 does."""
        return sub(r"[-_.]+", "-", name).lower()
