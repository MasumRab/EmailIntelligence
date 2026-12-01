import subprocess

from src.lib.git_wrapper import GitWrapper


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def make_repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    git(path, "config", "user.email", "test@example.com")
    git(path, "config", "user.name", "Test User")
    git(path, "config", "commit.gpgsign", "false")
    return path


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def test_commit_diff_defaults_to_patch(tmp_path):
    repo = make_repo(tmp_path)
    base = commit_file(repo, "a.txt", "base\n", "initial")
    head = commit_file(repo, "a.txt", "base\nchanged\n", "change")

    wrapper = GitWrapper(repo)
    diffs = list(wrapper.get_commit_diff(wrapper.get_commit_by_hexsha(head)))
    assert len(diffs) == 1
    assert diffs[0].a_path == "a.txt"
    assert diffs[0].b_path == "a.txt"
    patch = diffs[0].diff.decode("utf-8")
    assert "@@" in patch
    assert "+changed" in patch
    assert base != head


def test_initial_commit_diff_against_empty_tree(tmp_path):
    repo = make_repo(tmp_path)
    head = commit_file(repo, "first.txt", "hello\n", "initial")

    wrapper = GitWrapper(repo)
    diffs = list(wrapper.get_commit_diff(wrapper.get_commit_by_hexsha(head)))
    assert diffs[0].b_path == "first.txt"
    assert diffs[0].new_file is True
    patch = diffs[0].diff.decode("utf-8")
    assert "+hello" in patch


def test_all_reflogs_unions_branches_and_dedupes(tmp_path):
    repo = make_repo(tmp_path)
    commit_file(repo, "base.txt", "base\n", "base work")
    git(repo, "checkout", "-q", "-b", "feature")
    commit_file(repo, "feature.txt", "feature\n", "feature work")
    git(repo, "checkout", "-q", "main")

    wrapper = GitWrapper(repo)
    entries = wrapper.get_all_reflogs()
    messages = [entry.message for entry in entries]

    assert any("feature work" in message for message in messages)
    assert any("base work" in message for message in messages)

    keys = [
        (entry.oldhexsha, entry.newhexsha, entry.time[0], entry.message)
        for entry in entries
    ]
    assert len(keys) == len(set(keys))


def test_merge_base_and_blob_content(tmp_path):
    repo = make_repo(tmp_path)
    base = commit_file(repo, "f.txt", "base\n", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    commit_file(repo, "f.txt", "feature\n", "feature change")
    git(repo, "checkout", "-q", "main")
    commit_file(repo, "f.txt", "main\n", "main change")

    wrapper = GitWrapper(repo)
    assert wrapper.get_merge_base("main", "feature").hexsha == base
    assert wrapper.get_blob_content("feature", "f.txt") == "feature\n"
    assert wrapper.get_blob_content("main", "f.txt") == "main\n"
    assert wrapper.get_blob_content("main", "missing.txt") is None
    assert wrapper.get_blob_exists("feature", "f.txt") is True
    assert wrapper.get_blob_exists("feature", "missing.txt") is False


def test_range_diff(tmp_path):
    repo = make_repo(tmp_path)
    commit_file(repo, "f.txt", "base\n", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    commit_file(repo, "f.txt", "feature\n", "feature change")
    git(repo, "checkout", "-q", "main")

    wrapper = GitWrapper(repo)
    diff = wrapper.get_range_diff("main", "feature")
    assert "--- a/f.txt" in diff
    assert "+++ b/f.txt" in diff
    assert "+feature" in diff
