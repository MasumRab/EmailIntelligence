import subprocess

import pytest

from src.core.resolution.engine import (
    ConflictType,
    IndexResolver,
    ResolutionStrategy,
    merge_union,
    read_conflict,
)


def run(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=check,
        capture_output=True,
    )


def text(value):
    return value.decode("utf-8", errors="replace")


def init_repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    run(path, "config", "user.email", "t@example.com")
    run(path, "config", "user.name", "T")


def commit_file(repo, name, content, message, mode=None):
    (repo / name).write_bytes(content if isinstance(content, bytes) else content.encode())
    if mode:
        (repo / name).chmod(mode)
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", message)


def modify_conflict(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "f.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "f.txt", "theirs\n", "theirs")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "f.txt", "ours\n", "ours")
    run(tmp_path, "merge", "feature", check=False)
    return tmp_path


def test_read_conflict_model(tmp_path):
    repo = modify_conflict(tmp_path)
    conflict = read_conflict(repo, "f.txt")

    assert conflict is not None
    assert conflict.conflict_type is ConflictType.CONTENT
    assert conflict.base_content == b"base\n"
    assert conflict.ours_content == b"ours\n"
    assert conflict.theirs_content == b"theirs\n"
    assert conflict.is_binary is False


def test_take_ours_writes_stage_zero_and_leaves_worktree(tmp_path):
    repo = modify_conflict(tmp_path)
    resolver = IndexResolver(repo)

    outcome = resolver.resolve_path("f.txt", "take_ours")

    assert outcome.success is True
    assert outcome.method == "take_ours"
    assert outcome.index_updated is True
    assert outcome.resolved_oid
    assert text(run(repo, "show", ":f.txt").stdout) == "ours\n"
    assert run(repo, "ls-files", "-u").stdout == b""
    assert "<<<<<<<" in text((repo / "f.txt").read_bytes())

    again = resolver.resolve_path("f.txt", "take_ours")
    assert again.success is True
    assert again.method == "already_resolved"
    assert again.index_updated is False


def test_take_theirs(tmp_path):
    repo = modify_conflict(tmp_path)
    outcome = IndexResolver(repo).resolve_path("f.txt", "theirs")

    assert outcome.success is True
    assert outcome.method == "take_theirs"
    assert text(run(repo, "show", ":f.txt").stdout) == "theirs\n"


def test_union_keeps_both_sides(tmp_path):
    repo = modify_conflict(tmp_path)
    outcome = IndexResolver(repo).resolve_path("f.txt", ResolutionStrategy.UNION)

    assert outcome.success is True
    assert outcome.method == "union"
    merged = text(run(repo, "show", ":f.txt").stdout)
    assert "ours" in merged
    assert "theirs" in merged
    assert run(repo, "ls-files", "-u").stdout == b""


def test_add_add_conflict_union(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "new.txt", "theirs\n", "theirs adds")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "new.txt", "ours\n", "ours adds")
    run(tmp_path, "merge", "feature", check=False)

    conflict = read_conflict(tmp_path, "new.txt")
    assert conflict.conflict_type is ConflictType.ADD_ADD
    assert conflict.base_oid is None

    outcome = IndexResolver(tmp_path).resolve_path("new.txt", "union")
    assert outcome.success is True
    merged = text(run(tmp_path, "show", ":new.txt").stdout)
    assert "ours" in merged and "theirs" in merged


def test_modify_delete_is_manual_for_union(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "f.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    run(tmp_path, "rm", "-q", "f.txt")
    run(tmp_path, "commit", "-q", "-m", "delete f")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "f.txt", "ours\n", "modify f")
    run(tmp_path, "merge", "feature", check=False)

    conflict = read_conflict(tmp_path, "f.txt")
    assert conflict.conflict_type is ConflictType.MODIFY_DELETE

    outcome = IndexResolver(tmp_path).resolve_path("f.txt", "union")
    assert outcome.success is False
    assert outcome.requires_manual_review is True
    assert outcome.method == "union_modify_delete"

    deleted = IndexResolver(tmp_path).resolve_path("f.txt", "take_theirs")
    assert deleted.success is True
    assert deleted.index_updated is True
    assert deleted.resolved_oid is None
    assert run(tmp_path, "ls-files", "--", "f.txt").stdout == b""


def test_binary_conflict(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "blob.bin", b"\x00base", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "blob.bin", b"\x00theirs", "theirs")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "blob.bin", b"\x00ours", "ours")
    run(tmp_path, "merge", "feature", check=False)

    conflict = read_conflict(tmp_path, "blob.bin")
    assert conflict.is_binary is True
    assert conflict.conflict_type is ConflictType.BINARY

    union = IndexResolver(tmp_path).resolve_path("blob.bin", "union")
    assert union.success is False
    assert union.method == "union_binary"

    ours = IndexResolver(tmp_path).resolve_path("blob.bin", "take_ours")
    assert ours.success is True
    assert run(tmp_path, "show", ":blob.bin").stdout == b"\x00ours"


def test_executable_mode_is_preserved(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "script.sh", "#!/bin/sh\necho base\n", "base", mode=0o755)
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "script.sh", "#!/bin/sh\necho theirs\n", "theirs", mode=0o755)
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "script.sh", "#!/bin/sh\necho ours\n", "ours", mode=0o755)
    run(tmp_path, "merge", "feature", check=False)

    outcome = IndexResolver(tmp_path).resolve_path("script.sh", "take_ours")
    assert outcome.success is True

    listing = text(run(tmp_path, "ls-files", "-s", "--", "script.sh").stdout)
    assert listing.startswith("100755 ")


def test_semantic_is_advisory_only(tmp_path):
    repo = modify_conflict(tmp_path)
    outcome = IndexResolver(repo).resolve_path("f.txt", "semantic")

    assert outcome.success is False
    assert outcome.method == "semantic_advisory"
    assert outcome.requires_manual_review is True
    assert outcome.index_updated is False
    assert run(repo, "ls-files", "-u").stdout != b""


def test_missing_path_is_an_error(tmp_path):
    repo = modify_conflict(tmp_path)
    outcome = IndexResolver(repo).resolve_path("no-such-file.txt", "union")

    assert outcome.success is False
    assert outcome.method == "not_a_conflict"


def test_invalid_strategy(tmp_path):
    repo = modify_conflict(tmp_path)
    outcome = IndexResolver(repo).resolve_path("f.txt", "magic")
    assert outcome.success is False
    assert outcome.method == "invalid_strategy"


def test_resolve_all(tmp_path):
    repo = modify_conflict(tmp_path)
    outcomes = IndexResolver(repo).resolve_all("take_ours")
    assert [outcome.path for outcome in outcomes] == ["f.txt"]
    assert all(outcome.success for outcome in outcomes)


def test_merge_union_helper():
    merged, error = merge_union(b"base\n", b"ours\n", b"theirs\n")
    assert error is None
    text_value = text(merged)
    assert "ours" in text_value and "theirs" in text_value


def test_strategy_aliases():
    assert ResolutionStrategy.from_id("ours") is ResolutionStrategy.TAKE_OURS
    assert ResolutionStrategy.from_id("both") is ResolutionStrategy.UNION
    assert ResolutionStrategy.from_id("take-theirs") is ResolutionStrategy.TAKE_THEIRS
    with pytest.raises(ValueError):
        ResolutionStrategy.from_id("nonsense")
