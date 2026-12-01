import git
from datetime import datetime
from typing import Dict, List

from ..lib.git_wrapper import GitWrapper
from ..models.analysis import Commit, Intention
from .analysis_service import DiffParser


class RebaseAnalyzer:
    """
    Analyzes the commit history of rebased branches to understand the
    sequence of changes and their original intent.
    """

    def __init__(self, git_wrapper: GitWrapper):
        self.git_wrapper = git_wrapper
        self.diff_parser = DiffParser()

    def analyze(
        self, branch_name: str, target_branch: str = "main"
    ) -> List[Intention]:
        """
        Rebuild intentions from the real commit history.

        Commits on ``branch_name`` since its merge base with ``target_branch``
        are grouped by the set of paths they touch.  Each group's status is
        derived from the branch tip's content compared with the target:

        * ``fulfilled`` - every touched path matches the target (or is absent
          from both sides, for deletions);
        * ``partially_fulfilled`` - the path exists on both sides with
          different content;
        * ``unfulfilled`` - the target lacks an added/modified path or still
          has a path the branch deleted.
        """
        try:
            base = self.git_wrapper.get_merge_base(branch_name, target_branch)
        except (git.BadName, git.BadObject, git.GitCommandError, ValueError, KeyError):
            return []
        if base is None:
            return []

        commits = list(
            self.git_wrapper.get_commits(f"{base.hexsha}..{branch_name}")
        )
        commits.reverse()  # oldest first

        groups: Dict[frozenset, List[Commit]] = {}
        for commit in commits:
            records = self.diff_parser.parse_diff_for_changes(
                self.git_wrapper.get_commit_diff(commit)
            )
            if not records:
                continue

            paths = frozenset(
                record.get("file_path")
                for record in records
                if record.get("file_path")
            )
            groups.setdefault(paths, []).append(
                self._to_commit(commit, records)
            )

        intentions: List[Intention] = []
        for paths, group_commits in groups.items():
            group_commits.sort(key=lambda item: item.timestamp)
            intentions.append(
                Intention(
                    description=self._describe(group_commits),
                    associated_commits=group_commits,
                    status=self._status(paths, branch_name, target_branch),
                )
            )

        intentions.sort(
            key=lambda intention: intention.associated_commits[0].timestamp
        )
        return intentions

    # -- helpers ---------------------------------------------------------------

    @staticmethod
    def _to_commit(commit, records) -> Commit:
        changes = []
        added = removed = 0
        for record in records:
            kind = record.get("change_type", "modify")
            path = record.get("file_path", "")
            added += record.get("added_lines", 0)
            removed += record.get("removed_lines", 0)
            if kind == "add":
                changes.append(f"A {path}")
            elif kind == "delete":
                changes.append(f"D {path}")
            elif kind == "rename":
                old_path = record.get("old_path") or path
                changes.append(f"R {old_path} -> {path}")
            else:
                changes.append(f"M {path}")

        return Commit(
            message=commit.message.strip(),
            author=commit.author.email,
            changes=changes,
            timestamp=datetime.fromtimestamp(commit.authored_date),
            parent_shas=[parent.hexsha for parent in commit.parents],
            file_changes_summary=(
                f"{len(records)} file(s) changed (+{added}/-{removed})"
            ),
        )

    @staticmethod
    def _describe(commits: List[Commit]) -> str:
        first = commits[0].message.splitlines()[0] if commits[0].message else ""
        if len(commits) == 1:
            return first
        return f"{first} (+{len(commits) - 1} related commit(s))"

    def _status(self, paths, branch_name: str, target_branch: str) -> str:
        fulfilled = 0
        partial = 0
        unfulfilled = 0

        for path in paths:
            branch_blob = self.git_wrapper.get_blob_content(branch_name, path)
            target_blob = self.git_wrapper.get_blob_content(target_branch, path)

            if branch_blob is None and target_blob is None:
                fulfilled += 1
            elif branch_blob is not None and target_blob == branch_blob:
                fulfilled += 1
            elif branch_blob is None:
                unfulfilled += 1
            elif target_blob is None:
                unfulfilled += 1
            else:
                partial += 1

        if unfulfilled == 0 and partial == 0:
            return "fulfilled"
        if fulfilled == 0 and partial == 0:
            return "unfulfilled"
        return "partially_fulfilled"
