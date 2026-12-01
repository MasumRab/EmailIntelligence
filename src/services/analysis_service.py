import re
import shlex
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from tqdm.asyncio import tqdm

from src.lib.git_wrapper import GitWrapper
from src.lib.rebase_detection import find_rebased_branches
from src.models.unified_analysis import (
    ActionNarrative,
    IntentReport,
    VerificationResult,
)

_CHANGE_TYPES = {
    "A": "add",
    "D": "delete",
    "R": "rename",
    "C": "rename",
}

_PRIORITIZED_LINE = re.compile(r"^\s+(.+?) \((\w+), \+(\d+)/-(\d+)\)$")

_TEST_PATH_MARKERS = ("tests/", "test/", "/tests/", "/test/")


def _is_test_path(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith(_TEST_PATH_MARKERS)
        or "/tests/" in path
        or "/test/" in path
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _empty_record(path: Optional[str] = None) -> Dict[str, Any]:
    return {
        "file_path": path or "",
        "old_path": None,
        "change_type": "modify",
        "is_binary": False,
        "added_lines": 0,
        "removed_lines": 0,
        "hunks": [],
        "added_content": [],
        "removed_content": [],
    }


def _strip_diff_path(raw: str, prefix: str) -> Optional[str]:
    value = raw.strip()
    if value == "/dev/null":
        return None
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if value.startswith(prefix):
        value = value[len(prefix):]
    return value


def _paths_from_diff_git(line: str) -> tuple:
    try:
        parts = shlex.split(line[len("diff --git "):])
    except ValueError:
        return None, None
    if len(parts) != 2:
        return None, None
    return _strip_diff_path(parts[0], "a/"), _strip_diff_path(parts[1], "b/")


class DiffParser:
    """Deterministic unified-diff / GitPython DiffIndex parser."""

    def parse_diff_for_changes(self, diff: Any) -> List[Dict[str, Any]]:
        """Return one structured record per changed file.

        ``diff`` may be a GitPython ``DiffIndex`` (or any iterable of Diff
        objects), a unified-diff string, or an already-parsed list of records.
        """
        if diff is None:
            return []
        if isinstance(diff, str):
            return self._parse_text(diff)
        if isinstance(diff, (list, tuple)) and all(
            isinstance(item, dict) for item in diff
        ):
            return list(diff)

        records = []
        for item in diff:
            if isinstance(item, dict):
                records.append(item)
            else:
                records.append(self._parse_diff_object(item))
        return records

    # -- GitPython Diff objects ------------------------------------------------

    def _parse_diff_object(self, diff: Any) -> Dict[str, Any]:
        change_type = getattr(diff, "change_type", None)
        if getattr(diff, "new_file", False):
            change_type = "add"
        elif getattr(diff, "deleted_file", False):
            change_type = "delete"
        elif getattr(diff, "renamed_file", False):
            change_type = "rename"
        else:
            change_type = _CHANGE_TYPES.get(change_type, "modify")

        new_path = getattr(diff, "b_path", None) or getattr(diff, "a_path", None)
        old_path = getattr(diff, "a_path", None)
        record = _empty_record(new_path)
        record["change_type"] = change_type
        if change_type == "rename" and old_path and old_path != new_path:
            record["old_path"] = old_path

        try:
            record["is_binary"] = bool(getattr(diff, "is_binary", False))
        except Exception:
            record["is_binary"] = False

        patch = getattr(diff, "diff", None)
        if isinstance(patch, bytes):
            patch = patch.decode("utf-8", errors="replace")
        if patch:
            self._consume_patch_text(record, patch.splitlines())
        return record

    # -- unified diff text -----------------------------------------------------

    def _parse_text(self, text: str) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        current: Optional[Dict[str, Any]] = None
        in_hunk = False

        for line in text.splitlines():
            if line.startswith("diff --git "):
                if current is not None:
                    records.append(current)
                old_path, new_path = _paths_from_diff_git(line)
                current = _empty_record(new_path or old_path)
                if old_path and new_path and old_path != new_path:
                    current["old_path"] = old_path
                in_hunk = False
                continue

            if current is None and line.startswith("--- "):
                current = _empty_record()

            if current is None:
                continue

            if line.startswith("new file mode"):
                current["change_type"] = "add"
            elif line.startswith("deleted file mode"):
                current["change_type"] = "delete"
            elif line.startswith("rename from "):
                current["old_path"] = line[len("rename from "):].strip()
                current["change_type"] = "rename"
            elif line.startswith("rename to "):
                current["file_path"] = line[len("rename to "):].strip()
                current["change_type"] = "rename"
            elif not in_hunk and line.startswith("--- "):
                path = _strip_diff_path(line[4:], "a/")
                if path is None:
                    current["change_type"] = "add"
                else:
                    current["old_path"] = path
                    if not current["file_path"]:
                        current["file_path"] = path
            elif not in_hunk and line.startswith("+++ "):
                path = _strip_diff_path(line[4:], "b/")
                if path is None:
                    current["change_type"] = "delete"
                    current["file_path"] = current["old_path"] or ""
                else:
                    current["file_path"] = path
            elif line.startswith("@@"):
                current["hunks"].append({"header": line})
                in_hunk = True
            elif line.startswith("Binary files ") or line.startswith(
                "GIT binary patch"
            ):
                current["is_binary"] = True
            else:
                self._consume_line(current, line, in_hunk)

        if current is not None:
            records.append(current)
        return records

    def _consume_patch_text(
        self, record: Dict[str, Any], lines: Iterable[str]
    ) -> None:
        in_hunk = False
        for line in lines:
            if line.startswith("@@"):
                record["hunks"].append({"header": line})
                in_hunk = True
            elif line.startswith("Binary files ") or line.startswith(
                "GIT binary patch"
            ):
                record["is_binary"] = True
            else:
                self._consume_line(record, line, in_hunk)

    @staticmethod
    def _consume_line(record: Dict[str, Any], line: str, in_hunk: bool) -> None:
        if not in_hunk:
            return
        if line.startswith("+"):
            record["added_lines"] += 1
            record["added_content"].append(line[1:])
        elif line.startswith("-"):
            record["removed_lines"] += 1
            record["removed_content"].append(line[1:])

    # -- prioritisation --------------------------------------------------------

    def prioritize_code_changes(self, diff: Any) -> List[Dict[str, Any]]:
        """Order production changes before tests, then by change volume."""
        records = self.parse_diff_for_changes(diff)

        def sort_key(record: Dict[str, Any]):
            path = record.get("file_path", "")
            total = record.get("added_lines", 0) + record.get("removed_lines", 0)
            return (1 if _is_test_path(path) else 0, -total, path)

        return sorted(records, key=sort_key)

    @staticmethod
    def format_changes(records: Iterable[Dict[str, Any]]) -> str:
        lines = []
        for record in records:
            lines.append(
                "  {path} ({kind}, +{added}/-{removed})".format(
                    path=record.get("file_path", ""),
                    kind=record.get("change_type", "modify"),
                    added=record.get("added_lines", 0),
                    removed=record.get("removed_lines", 0),
                )
            )
        return "\n".join(lines)


class LocalNarrativeGenerator:
    """Deterministic, offline stand-in for the former LLM-backed summariser.

    It never contacts a provider: the summary is derived from the commit subject
    and the parsed file records.  Async is kept for API compatibility.
    """

    async def generate_summary(
        self, text: str, changes: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        message = ""
        for line in text.splitlines():
            if line.startswith("Commit Message:"):
                message = line.split(":", 1)[1].strip()
                break

        subject = (message.splitlines() or [""])[0].strip() or "(no commit message)"

        if changes is None:
            changes = self._changes_from_text(text)

        if not changes:
            return f"{subject}: no file changes."

        added = sum(record.get("added_lines", 0) for record in changes)
        removed = sum(record.get("removed_lines", 0) for record in changes)
        paths = ", ".join(
            "{path} ({kind})".format(
                path=record.get("file_path", ""),
                kind=record.get("change_type", "modify"),
            )
            for record in changes[:3]
        )
        if len(changes) > 3:
            paths += f", +{len(changes) - 3} more"
        return (
            f"{subject}: {len(changes)} file(s) changed "
            f"(+{added}/-{removed}); {paths}."
        )

    @staticmethod
    def _changes_from_text(text: str) -> List[Dict[str, Any]]:
        changes = []
        for line in text.splitlines():
            match = _PRIORITIZED_LINE.match(line)
            if not match:
                continue
            path, kind, added, removed = match.groups()
            changes.append(
                {
                    "file_path": path,
                    "change_type": kind,
                    "added_lines": int(added),
                    "removed_lines": int(removed),
                }
            )
        return changes


# Backwards-compatible name for code that imported the old class.
LLMClient = LocalNarrativeGenerator


class AnalysisService:
    def __init__(self, repo_path: str):
        self.git_wrapper = GitWrapper(repo_path)
        self.llm_client = LocalNarrativeGenerator()
        self.diff_parser = DiffParser()

    async def generate_action_narrative(self, commit) -> ActionNarrative:
        commit_message = commit.message
        diff_index = self.git_wrapper.get_commit_diff(commit)
        changes = self.diff_parser.prioritize_code_changes(diff_index)

        llm_input = (
            f"Commit Message: {commit_message}\n"
            f"Prioritized Diff:\n{self.diff_parser.format_changes(changes)}"
        )
        synthesized_narrative = await self.llm_client.generate_summary(
            llm_input, changes=changes
        )

        has_diff = bool(changes)
        is_consistent = has_diff
        discrepancy_notes = (
            "" if has_diff else "Commit reports no file changes."
        )

        return ActionNarrative(
            commit_hexsha=commit.hexsha,
            author_name=commit.author.name,
            authored_date=commit.authored_date,
            commit_message=commit_message,
            synthesized_narrative=synthesized_narrative,
            is_consistent=is_consistent,
            discrepancy_notes=discrepancy_notes,
        )

    async def generate_intent_report(
        self, branch_name: str, revision_range: Optional[str] = None
    ) -> IntentReport:
        commits = list(
            self.git_wrapper.get_commits(revision_range or branch_name)
        )

        commit_narratives: List[ActionNarrative] = []
        for commit in tqdm(commits, desc=f"Generating narratives for {branch_name}"):
            narrative = await self.generate_action_narrative(commit)
            commit_narratives.append(narrative)

        return IntentReport(
            branch_name=branch_name,
            generated_at=datetime.now(),
            commit_narratives=commit_narratives,
        )

    async def detect_rebased_branches(
        self, since: Optional[str] = None
    ) -> List[str]:
        return find_rebased_branches(self.git_wrapper.get_all_reflogs(), since=since)

    async def verify_integrity(
        self, intent_report: IntentReport, merged_branch_name: str
    ) -> VerificationResult:
        """Compatibility check: are the intended commits reachable from the merge?

        ``MergeVerifier`` performs the change-level comparison used by the
        ``verify-merge`` command; this method only answers the coarser question
        of commit reachability.
        """
        merged_commits = {
            commit.hexsha
            for commit in self.git_wrapper.get_commits(merged_branch_name)
        }

        missing_changes: List[Dict[str, Any]] = []
        for narrative in intent_report.commit_narratives:
            if narrative.commit_hexsha in merged_commits:
                continue
            try:
                commit = self.git_wrapper.get_commit_by_hexsha(
                    narrative.commit_hexsha
                )
                changes = self.diff_parser.parse_diff_for_changes(
                    self.git_wrapper.get_commit_diff(commit)
                )
            except Exception:
                changes = []
            for change in changes:
                missing_changes.append(
                    {
                        "commit_hexsha": narrative.commit_hexsha,
                        "file_path": change["file_path"],
                        "change_type": change["change_type"],
                    }
                )

        return VerificationResult(
            branch_name=merged_branch_name,
            verified_at=datetime.now(),
            is_fully_consistent=not missing_changes,
            missing_changes=missing_changes,
            unexpected_changes=[],
        )
