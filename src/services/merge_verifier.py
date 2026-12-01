from collections import Counter
from datetime import datetime
from itertools import islice
from typing import Any, Dict, List, Optional

import git

from ..lib.git_wrapper import GitWrapper
from ..models.unified_analysis import IntentReport, VerificationResult
from .analysis_service import DiffParser


class MergeVerifier:
    """
    Verifies that the actual changes made in a rebased branch, once merged,
    reflect the original intentions.

    The expected changes come from an ``IntentReport`` (when supplied) or from
    the source branch's commits since its merge base.  The actual changes come
    from the merge commit's first-parent diff (which is where a bad conflict
    resolution shows up), falling back to a path-filtered diff for a
    fast-forward or squash merge.
    """

    MAX_MERGE_SCAN = 200

    def __init__(self, git_wrapper: GitWrapper):
        self.git_wrapper = git_wrapper
        self.diff_parser = DiffParser()

    # -- public API ------------------------------------------------------------

    def verify(
        self,
        merged_branch_name: str,
        report: Optional[IntentReport] = None,
        source_branch: Optional[str] = None,
    ) -> VerificationResult:
        merged = self._resolve_commit(merged_branch_name)
        merge_commit = None

        head_source = None
        if source_branch:
            head_source = self._resolve_commit(source_branch)
        elif report is not None and report.branch_name:
            head_source = self._resolve_commit(report.branch_name, required=False)

        if head_source is None and not report:
            merge_commit = self._newest_merge_commit(merged)
            if merge_commit is not None and len(merge_commit.parents) > 1:
                head_source = merge_commit.parents[1]

        if merge_commit is None and head_source is not None:
            merge_commit = self._find_merge_commit(merged, head_source)

        if report is not None:
            expected, missing_commits = self._expected_from_report(report)
        elif head_source is not None:
            expected = self._expected_from_range(
                head_source, merged, merge_commit
            )
            missing_commits = []
        else:
            raise ValueError(
                "Cannot determine which branch was merged: pass --source-branch "
                "or --report, or merge with a merge commit."
            )

        actual = self._actual_changes(merged, head_source, expected, merge_commit)
        missing, unexpected = self._compare(expected, actual)

        missing = missing_commits + missing

        return VerificationResult(
            branch_name=merged_branch_name,
            verified_at=datetime.now(),
            is_fully_consistent=not missing and not unexpected,
            missing_changes=missing,
            unexpected_changes=unexpected,
        )

    def format_summary(self, result: VerificationResult) -> str:
        lines = [f"Merge verification for {result.branch_name}"]
        lines.append(
            "Consistent: " + ("yes" if result.is_fully_consistent else "no")
        )
        if result.missing_changes:
            lines.append(f"Missing changes ({len(result.missing_changes)}):")
            for change in result.missing_changes:
                detail = change.get("file_path") or change.get("commit_hexsha", "")
                extra = ""
                if change.get("missing_lines"):
                    extra = f" missing lines: {change['missing_lines']}"
                lines.append(
                    f"  - {detail} ({change.get('change_type', '?')}){extra}"
                )
        if result.unexpected_changes:
            lines.append(f"Unexpected changes ({len(result.unexpected_changes)}):")
            for change in result.unexpected_changes:
                lines.append(
                    f"  - {change.get('file_path', '')} "
                    f"({change.get('change_type', '?')})"
                )
        if result.is_fully_consistent:
            lines.append("All intended changes are present in the merged tree.")
        return "\n".join(lines)

    # -- resolution helpers ----------------------------------------------------

    def _resolve_commit(self, name: str, required: bool = True):
        try:
            return self.git_wrapper.get_commit_by_hexsha(name)
        except (git.BadName, git.BadObject, git.GitCommandError, ValueError, KeyError):
            if required:
                raise ValueError(f"Unknown revision: {name}")
            return None

    def _newest_merge_commit(self, merged):
        for commit in islice(
            self.git_wrapper.get_commits(merged.hexsha), self.MAX_MERGE_SCAN
        ):
            if len(commit.parents) > 1:
                return commit
        return None

    def _find_merge_commit(self, merged, source_head):
        for commit in islice(
            self.git_wrapper.get_commits(merged.hexsha), self.MAX_MERGE_SCAN
        ):
            if len(commit.parents) < 2:
                continue
            if any(
                parent.hexsha == source_head.hexsha
                for parent in commit.parents[1:]
            ):
                return commit
        return None

    # -- expected / actual changes --------------------------------------------

    def _expected_from_report(self, report: IntentReport):
        expected: List[Dict[str, Any]] = []
        missing_commits: List[Dict[str, Any]] = []

        for narrative in report.commit_narratives:
            try:
                commit = self.git_wrapper.get_commit_by_hexsha(
                    narrative.commit_hexsha
                )
                records = self.diff_parser.parse_diff_for_changes(
                    self.git_wrapper.get_commit_diff(commit)
                )
            except (git.BadName, git.BadObject, git.GitCommandError, ValueError, KeyError):
                missing_commits.append(
                    {
                        "commit_hexsha": narrative.commit_hexsha,
                        "file_path": "",
                        "change_type": "missing-commit",
                    }
                )
                continue
            for record in records:
                record["_commit"] = narrative.commit_hexsha
                expected.append(record)

        return expected, missing_commits

    def _expected_from_range(self, source_head, merged, merge_commit=None):
        if merge_commit is not None and merge_commit.parents:
            # The fork point is relative to the merged branch *before* the
            # merge; after the merge, merge-base(source, merged) collapses to
            # the source tip and would yield an empty range.
            base = self.git_wrapper.get_merge_base(
                source_head.hexsha, merge_commit.parents[0].hexsha
            )
        else:
            base = self.git_wrapper.get_merge_base(
                source_head.hexsha, merged.hexsha
            )
        if base is None:
            return []
        expected = []
        for commit in self.git_wrapper.get_commits(
            f"{base.hexsha}..{source_head.hexsha}"
        ):
            for record in self.diff_parser.parse_diff_for_changes(
                self.git_wrapper.get_commit_diff(commit)
            ):
                record["_commit"] = commit.hexsha
                expected.append(record)
        return expected

    def _actual_changes(self, merged, source_head, expected, merge_commit):
        if merge_commit is not None:
            return self.diff_parser.parse_diff_for_changes(
                self.git_wrapper.get_commit_diff(merge_commit)
            )

        if source_head is None:
            return []

        base = self.git_wrapper.get_merge_base(source_head.hexsha, merged.hexsha)
        if base is None:
            return []

        if base.hexsha == source_head.hexsha:
            # Fast-forward: the source commits themselves are the change.
            return list(expected)

        paths = sorted(
            {record.get("file_path") for record in expected if record.get("file_path")}
        )
        if not paths:
            return []

        diff_text = self.git_wrapper.get_range_diff(
            base.hexsha, merged.hexsha, paths=paths
        )
        return self.diff_parser.parse_diff_for_changes(diff_text)

    # -- comparison ------------------------------------------------------------

    @staticmethod
    def _compare(expected: List[Dict[str, Any]], actual: List[Dict[str, Any]]):
        actual_by_path: Dict[str, Dict[str, Any]] = {}
        for record in actual:
            path = record.get("file_path") or ""
            if path:
                actual_by_path[path] = record

        expected_paths = {
            record.get("file_path") for record in expected if record.get("file_path")
        }

        missing: List[Dict[str, Any]] = []
        for record in expected:
            path = record.get("file_path") or ""
            if not path:
                continue
            actual_record = actual_by_path.get(path)
            if actual_record is None:
                absent_lines = [
                    f"+{line}" for line in record.get("added_content", [])
                ] + [
                    f"-{line}" for line in record.get("removed_content", [])
                ]
                missing.append(
                    MergeVerifier._missing_entry(
                        record, absent_lines or ["<file absent>"]
                    )
                )
                continue

            expected_added = Counter(record.get("added_content", []))
            actual_added = Counter(actual_record.get("added_content", []))
            missing_added = list((expected_added - actual_added).elements())

            expected_removed = Counter(record.get("removed_content", []))
            actual_removed = Counter(actual_record.get("removed_content", []))
            missing_removed = list((expected_removed - actual_removed).elements())

            missing_lines = [f"+{line}" for line in missing_added] + [
                f"-{line}" for line in missing_removed
            ]
            if missing_lines:
                missing.append(
                    MergeVerifier._missing_entry(record, missing_lines)
                )

        unexpected = []
        for record in actual:
            path = record.get("file_path") or ""
            if path and path not in expected_paths:
                unexpected.append(
                    {
                        "file_path": path,
                        "change_type": record.get("change_type", "modify"),
                    }
                )

        return missing, unexpected

    @staticmethod
    def _missing_entry(record: Dict[str, Any], missing_lines):
        entry = {
            "commit_hexsha": record.get("_commit", ""),
            "file_path": record.get("file_path", ""),
            "change_type": record.get("change_type", "modify"),
        }
        if missing_lines:
            entry["missing_lines"] = missing_lines
        return entry
