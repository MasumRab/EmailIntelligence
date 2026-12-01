import subprocess
from datetime import datetime

from src.lib.git_wrapper import GitWrapper
from src.services.rebase_analyzer import RebaseAnalyzer


def run(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=check,
        capture_output=True,
        text=True,
    ).stdout.strip()


def init_repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    run(path, "config", "user.email", "t@example.com")
    run(path, "config", "user.name", "T")


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", message)


def build_feature(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "a.py", "a = 1\n", "add a")
    commit_file(tmp_path, "a.py", "a = 2\n", "update a")
    commit_file(tmp_path, "b.py", "b = 1\n", "add b")
    return tmp_path


def test_intentions_are_grouped_and_unfulfilled_before_landing(tmp_path):
    repo = build_feature(tmp_path)
    analyzer = RebaseAnalyzer(GitWrapper(repo))

    intentions = analyzer.analyze("feature", "main")

    # Commit 1 and 2 touch a.py; commit 3 touches b.py.
    assert len(intentions) == 2
    assert intentions[0].description == "add a (+1 related commit(s))"
    assert intentions[1].description == "add b"
    assert all(item.status == "unfulfilled" for item in intentions)

    first = intentions[0].associated_commits
    assert [commit.message for commit in first] == ["add a", "update a"]
    assert all(isinstance(commit.timestamp, datetime) for commit in first)
    assert first[0].author == "t@example.com"
    assert first[0].parent_shas
    assert "A a.py" in first[0].changes
    assert "M a.py" in first[1].changes
    assert "file(s) changed" in first[0].file_changes_summary


def test_intentions_fulfilled_when_content_lands_on_target(tmp_path):
    repo = build_feature(tmp_path)
    run(repo, "checkout", "-q", "main")
    (repo / "a.py").write_text("a = 2\n")
    (repo / "b.py").write_text("b = 1\n")
    run(repo, "add", "a.py", "b.py")
    run(repo, "commit", "-q", "-m", "cherry-pick the feature")

    intentions = RebaseAnalyzer(GitWrapper(repo)).analyze("feature", "main")

    assert [item.status for item in intentions] == ["fulfilled", "fulfilled"]


def test_intentions_partially_fulfilled(tmp_path):
    repo = build_feature(tmp_path)
    run(repo, "checkout", "-q", "main")
    (repo / "a.py").write_text("a = 2\n")
    run(repo, "add", "a.py")
    run(repo, "commit", "-q", "-m", "land a only")

    intentions = RebaseAnalyzer(GitWrapper(repo)).analyze("feature", "main")

    statuses = {item.description: item.status for item in intentions}
    assert statuses["add a (+1 related commit(s))"] == "fulfilled"
    assert statuses["add b"] == "unfulfilled"

    # The a.py group is fulfilled; add a divergent b.py on main to force a
    # partially-fulfilled group.
    (repo / "b.py").write_text("b = 99\n")
    run(repo, "add", "b.py")
    run(repo, "commit", "-q", "-m", "different b")

    intentions = RebaseAnalyzer(GitWrapper(repo)).analyze("feature", "main")
    statuses = {item.description: item.status for item in intentions}
    assert statuses["add b"] == "partially_fulfilled"


def test_rename_is_tracked(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "old.py", "value = 1\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    run(tmp_path, "mv", "old.py", "new.py")
    run(tmp_path, "commit", "-q", "-m", "rename")

    analyzer = RebaseAnalyzer(GitWrapper(tmp_path))
    intentions = analyzer.analyze("feature", "main")

    assert len(intentions) == 1
    assert intentions[0].status == "unfulfilled"
    assert intentions[0].associated_commits[0].changes == [
        "R old.py -> new.py"
    ]


def test_unknown_target_returns_empty(tmp_path):
    repo = build_feature(tmp_path)
    analyzer = RebaseAnalyzer(GitWrapper(repo))
    assert analyzer.analyze("feature", "no-such-branch") == []


def test_empty_commits_are_ignored(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    run(tmp_path, "commit", "-q", "--allow-empty", "-m", "empty")

    assert RebaseAnalyzer(GitWrapper(tmp_path)).analyze("feature", "main") == []


def test_branch_health_has_no_rebase_analyzer_dependency():
    from src.cli.commands.git.branch_health import BranchHealthCommand

    command = BranchHealthCommand()
    assert "rebase_analyzer" not in command.get_dependencies()
    command.set_dependencies({})
    assert command._repo_ops is None
