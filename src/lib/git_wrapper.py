import git
from datetime import datetime


EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class GitWrapper:
    def __init__(self, repo_path):
        self.repo = git.Repo(repo_path)

    def get_commits(self, revision_range=None):
        """
        Iterate through commits in the repository.
        :param revision_range: A string representing the revision range (e.g., 'HEAD~5..HEAD', 'main').
                               If None, iterates through all commits on the current branch.
        :return: An iterator of GitPython Commit objects.
        """
        if revision_range:
            return self.repo.iter_commits(revision_range)
        else:
            return self.repo.iter_commits()

    def get_reflog(self):
        """
        Access the reflog of the repository.
        :return: A list of GitPython RefLogEntry objects.
        """
        return self.repo.head.ref.log()

    def get_all_reflogs(self):
        """
        Return the reflog entries of HEAD and of every local branch, deduplicated.

        A rebase finishes by updating the reflog of the rebased branch itself, so
        scanning only ``HEAD``'s reflog misses every branch that is not checked out.
        Entries are deduplicated because a branch reflog can repeat entries also
        present in HEAD's reflog; the first occurrence is kept.
        """
        entries = []

        try:
            entries.extend(self.repo.head.log())
        except (AttributeError, ValueError):
            # Detached HEAD or a repository without a HEAD reflog.
            pass

        for branch in self.repo.heads:
            try:
                entries.extend(branch.log())
            except (AttributeError, ValueError):
                continue

        seen = set()
        unique = []
        for entry in entries:
            timestamp = entry.time[0] if entry.time else None
            key = (entry.oldhexsha, entry.newhexsha, timestamp, entry.message)
            if key in seen:
                continue
            seen.add(key)
            unique.append(entry)
        return unique

    def get_commit_diff(self, commit, create_patch=True):
        """
        Get the diff of a specific commit.
        :param commit: A GitPython Commit object.
        :param create_patch: When True (the default) each diff carries its patch
                             text in ``diff.diff``. When False only the stat/index
                             metadata is populated.
        :return: A GitPython DiffIndex.
        """
        # For the initial commit, there's no parent to diff against
        if len(commit.parents) == 0:
            # Diff against an empty tree for the very first commit.  GitPython
            # treats the receiver as the "a" (old) side, so the empty tree must
            # be the receiver for the patch to read as additions.
            return self.repo.tree(EMPTY_TREE_SHA).diff(
                commit.tree, create_patch=create_patch
            )
        else:
            return commit.parents[0].diff(commit, create_patch=create_patch)

    def get_range_diff(self, base, head, paths=None):
        """
        Get the unified diff between two revisions.

        :param base: Base revision (commit, branch or SHA).
        :param head: Head revision (commit, branch or SHA).
        :param paths: Optional iterable of paths to restrict the diff to.
        :return: The diff as a string.
        """
        if paths:
            return self.repo.git.diff(base, head, "--", *paths)
        return self.repo.git.diff(base, head)

    def get_merge_base(self, rev_a, rev_b):
        """
        Return the merge base commit of two revisions, or None when they are
        unrelated histories.
        """
        bases = self.repo.merge_base(rev_a, rev_b)
        return bases[0] if bases else None

    def get_blob_content(self, revision, path):
        """
        Read a blob from a revision's tree.

        :return: The blob as text (UTF-8, undecodable bytes replaced), or None
                 when the path does not exist at that revision.
        """
        try:
            blob = self.repo.commit(revision).tree / path
            data = blob.data_stream.read()
        except (KeyError, ValueError, git.GitCommandError):
            return None
        return data.decode("utf-8", errors="replace")

    def get_blob_exists(self, revision, path):
        """Return True when ``path`` exists in ``revision``'s tree."""
        try:
            self.repo.commit(revision).tree / path
        except (KeyError, ValueError, git.GitCommandError):
            return False
        return True

    def get_branch_head_commit(self, branch_name):
        """
        Get the head commit of a specific branch.
        :param branch_name: The name of the branch.
        :return: A GitPython Commit object.
        """
        return self.repo.commit(branch_name)

    def get_all_branches(self):
        """
        Get all local branches.
        :return: A list of GitPython Head objects.
        """
        return self.repo.heads

    def get_current_branch(self):
        """
        Get the currently active branch.
        :return: A GitPython Head object.
        """
        return self.repo.active_branch

    def get_commit_by_hexsha(self, hexsha):
        """
        Get a commit object by its hexadecimal SHA.
        :param hexsha: The hexadecimal SHA of the commit.
        :return: A GitPython Commit object.
        """
        return self.repo.commit(hexsha)
