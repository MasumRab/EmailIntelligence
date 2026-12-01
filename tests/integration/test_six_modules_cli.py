"""End-to-end command tests for the six completed CLI modules.

These drive the real Command classes against throwaway repositories.  They do
not import the CLI entry point (whose dependency bootstrap is unrelated and
slow); command registration is verified separately by ``--help``.
"""

import json
import subprocess
from argparse import Namespace

import pytest

from src.cli.commands.git.branch_health import BranchHealthCommand
from src.cli.commands.git.detect_rebased import DetectRebasedCommand
from src.cli.commands.git.resolve import ResolveCommand
from src.cli.commands.git.verify_merge import VerifyMergeCommand


def run(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=check,
        capture_output=True,
        text=True,
    )


def init_repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    run(path, "config", "user.email", "t@example.com")
    run(path, "config", "user.name", "T")


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", message)


def uu_conflict(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "f.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "f.txt", "theirs\n", "theirs")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "f.txt", "ours\n", "ours")
    run(tmp_path, "merge", "feature", check=False)
    return tmp_path


@pytest.mark.asyncio
async def test_git_resolve_end_to_end(tmp_path, monkeypatch):
    repo = uu_conflict(tmp_path)
    monkeypatch.chdir(repo)

    command = ResolveCommand()
    args = Namespace(conflict_id="f.txt", strategy_id="take_ours", json=True)

    assert await command.execute(args) == 0
    assert run(repo, "ls-files", "-u").stdout == ""
    assert run(repo, "show", ":f.txt").stdout == "ours\n"

    # Idempotent second run.
    assert await command.execute(args) == 0


@pytest.mark.asyncio
async def test_git_resolve_union_and_failure(tmp_path, monkeypatch, capsys):
    repo = uu_conflict(tmp_path)
    monkeypatch.chdir(repo)

    assert await ResolveCommand().execute(
        Namespace(conflict_id="f.txt", strategy_id="union", json=False)
    ) == 0
    merged = run(repo, "show", ":f.txt").stdout
    assert "ours" in merged and "theirs" in merged

    capsys.readouterr()
    assert await ResolveCommand().execute(
        Namespace(conflict_id="missing.txt", strategy_id="union", json=False)
    ) == 1
    assert "Error" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_detect_rebased_command(tmp_path, monkeypatch, capsys):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "checkout", "-q", "feature")
    run(tmp_path, "rebase", "main")
    monkeypatch.chdir(tmp_path)

    command = DetectRebasedCommand()
    rc = await command.execute(
        Namespace(since=None, json=True, verbose=False)
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["rebased_branches"] == ["feature"]
    assert payload["count"] == 1

    rc = await command.execute(
        Namespace(since="definitely-not-a-date", json=True, verbose=False)
    )
    assert rc == 1


@pytest.mark.asyncio
async def test_verify_merge_command(tmp_path, monkeypatch, capsys):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "merge", "--no-ff", "-m", "merge feature", "feature")
    monkeypatch.chdir(tmp_path)

    command = VerifyMergeCommand()
    args = Namespace(
        merged_branch="main",
        report=None,
        source_branch="feature",
        json=True,
        strict=True,
        verbose=False,
    )
    rc = await command.execute(args)
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["is_fully_consistent"] is True


@pytest.mark.asyncio
async def test_verify_merge_strict_flags_a_dropped_change(
    tmp_path, monkeypatch, capsys
):
    init_repo(tmp_path)
    commit_file(tmp_path, "f.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "f.txt", "base\nfeature\n", "feature line")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "f.txt", "base\nmain\n", "main line")
    run(tmp_path, "merge", "--no-ff", "feature", check=False)
    (tmp_path / "f.txt").write_text("base\nmain\n")
    run(tmp_path, "add", "f.txt")
    run(tmp_path, "commit", "-q", "--no-edit")
    monkeypatch.chdir(tmp_path)

    rc = await VerifyMergeCommand().execute(
        Namespace(
            merged_branch="main",
            report=None,
            source_branch="feature",
            json=True,
            strict=True,
            verbose=False,
        )
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["is_fully_consistent"] is False
    assert payload["missing_changes"]


@pytest.mark.asyncio
async def test_branch_health_still_emits_json(tmp_path, monkeypatch, capsys):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    monkeypatch.chdir(tmp_path)

    rc = await BranchHealthCommand().execute(
        Namespace(
            branch="feature",
            target="main",
            json=True,
            verbose=False,
            risks_only=False,
            output=None,
            format="json",
        )
    )
    output = capsys.readouterr().out
    payload = json.loads(output[output.index("{"):])
    assert rc == 0
    assert payload["branch"] == "feature"
    assert 0 <= payload["health_score"] <= 100
