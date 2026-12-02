import os
import subprocess
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.orchestration.branch_sequence import check_branch_status


class _Result:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _run_by_ref(base_rc=0, merge_rc=0, conflict=False):
    """Fake subprocess.run keyed on the git subcommand being invoked.

    The script resolves the fork point with ``git merge-base main -- <branch>`` and then
    runs ``git merge-tree <base> main -- <branch>``, both with ``check=True``, so a fake
    that reports a non-zero return code has to raise the CalledProcessError itself. A
    conflict is signalled by conflict markers on stdout with a zero exit status, not by
    rc=1.
    """

    def fake(cmd, **kwargs):
        if "merge-base" in cmd:
            if base_rc != 0:
                raise subprocess.CalledProcessError(base_rc, cmd)
            return _Result(base_rc, stdout="base-sha\n")
        if "merge-tree" in cmd:
            if merge_rc != 0:
                raise subprocess.CalledProcessError(merge_rc, cmd)
            out = "<<<<<<< ours\nx\n=======\ny\n>>>>>>> theirs\n" if conflict else ""
            return _Result(merge_rc, stdout=out)
        raise AssertionError(f"unexpected command: {cmd}")

    return fake


def test_unknown_branch_is_error_not_conflicting():
    # git merge-base exits non-zero for a ref it cannot resolve; a missing branch must not
    # be reported as a fork that needs resolving.
    with patch("subprocess.run", side_effect=_run_by_ref(base_rc=1)):
        assert check_branch_status("no-such-branch") == "error"


def test_real_conflict_still_reported_as_conflicting():
    with patch("subprocess.run", side_effect=_run_by_ref(conflict=True)):
        assert check_branch_status("feature/x") == "conflicting"


def test_clean_merge_reported_as_clean():
    with patch("subprocess.run", side_effect=_run_by_ref()):
        assert check_branch_status("feature/x") == "clean"


def test_unsafe_ref_rejected_without_invoking_git():
    with patch("subprocess.run") as run:
        assert check_branch_status("--upload-pack=evil") == "error"
        run.assert_not_called()


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def real_repo(tmp_path):
    """A real two-branch repo, so the argv the script actually runs is exercised.

    The fakes above cannot catch a malformed git command line: they answer on the
    subcommand name, so ``git merge-tree <base> main -- <branch>`` looked fine while
    git rejected it with exit 129 and every branch was classified "error".
    """
    _git(tmp_path, "init", "-q", "-b", "main", ".")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    (tmp_path / "f.txt").write_text("a\n")
    _git(tmp_path, "add", "f.txt")
    _git(tmp_path, "commit", "-qm", "init")

    # A branch that merges into main cleanly: adds its own file.
    _git(tmp_path, "checkout", "-qb", "feat-clean")
    (tmp_path / "g.txt").write_text("clean\n")
    _git(tmp_path, "add", "g.txt")
    _git(tmp_path, "commit", "-qm", "clean change")

    # A branch that changes the same line as main, in a different way.
    _git(tmp_path, "checkout", "-q", "main")
    _git(tmp_path, "checkout", "-qb", "feat-conflict")
    (tmp_path / "f.txt").write_text("b\n")
    _git(tmp_path, "commit", "-qam", "conflicting change")
    _git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "f.txt").write_text("c\n")
    _git(tmp_path, "commit", "-qam", "main change")
    return tmp_path


def test_real_git_classifies_clean_conflict_and_unknown(real_repo, monkeypatch):
    monkeypatch.chdir(real_repo)
    assert check_branch_status("feat-clean") == "clean"
    assert check_branch_status("feat-conflict") == "conflicting"
    assert check_branch_status("no-such-branch") == "error"
