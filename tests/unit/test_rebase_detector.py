import subprocess

from src.lib.git_wrapper import GitWrapper
from src.services.rebase_detector import RebaseDetector


def run(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", message)


def test_detects_real_rebase(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    run(tmp_path, "config", "user.email", "t@example.com")
    run(tmp_path, "config", "user.name", "T")
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "checkout", "-q", "feature")
    run(tmp_path, "rebase", "main")

    detector = RebaseDetector(GitWrapper(tmp_path))
    assert detector.identify_rebased_branches() == ["feature"]


def test_since_filter_excludes_old_rebases(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    run(tmp_path, "config", "user.email", "t@example.com")
    run(tmp_path, "config", "user.name", "T")
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "checkout", "-q", "feature")
    run(tmp_path, "rebase", "main")

    detector = RebaseDetector(GitWrapper(tmp_path))
    assert detector.identify_rebased_branches(since="1 hour ago") == ["feature"]
    assert detector.identify_rebased_branches(since="2999-01-01") == []


def test_invalid_since_raises():
    class Dummy:
        def get_all_reflogs(self):
            return []

    detector = RebaseDetector(Dummy())
    try:
        detector.identify_rebased_branches(since="not a date")
    except ValueError:
        pass
    else:  # pragma: no cover - explicit failure message
        raise AssertionError("invalid --since must raise ValueError")


def test_no_rebase_returns_empty(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    run(tmp_path, "config", "user.email", "t@example.com")
    run(tmp_path, "config", "user.name", "T")
    commit_file(tmp_path, "base.txt", "base\n", "base")

    detector = RebaseDetector(GitWrapper(tmp_path))
    assert detector.identify_rebased_branches() == []
