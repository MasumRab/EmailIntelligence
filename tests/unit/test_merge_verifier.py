import subprocess
from datetime import datetime

from src.lib.git_wrapper import GitWrapper
from src.models.unified_analysis import ActionNarrative, IntentReport
from src.services.analysis_service import AnalysisService
from src.services.merge_verifier import MergeVerifier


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


def make_clean_merge(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "merge", "--no-ff", "-m", "merge feature", "feature")
    return tmp_path


def test_clean_merge_is_consistent(tmp_path):
    repo = make_clean_merge(tmp_path)
    verifier = MergeVerifier(GitWrapper(repo))

    result = verifier.verify("main", source_branch="feature")

    assert result.is_fully_consistent is True
    assert result.missing_changes == []
    assert result.unexpected_changes == []


def test_auto_detected_merge_source(tmp_path):
    repo = make_clean_merge(tmp_path)
    verifier = MergeVerifier(GitWrapper(repo))

    result = verifier.verify("main")

    assert result.is_fully_consistent is True


def test_conflict_resolution_that_drops_a_change_is_missing(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "f.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "f.txt", "base\nfeature\n", "feature line")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "f.txt", "base\nmain\n", "main line")

    run(tmp_path, "merge", "--no-ff", "feature", check=False)
    (tmp_path / "f.txt").write_text("base\nmain\n")  # drops the feature line
    run(tmp_path, "add", "f.txt")
    run(tmp_path, "commit", "-q", "--no-edit")

    verifier = MergeVerifier(GitWrapper(tmp_path))
    result = verifier.verify("main", source_branch="feature")

    assert result.is_fully_consistent is False
    assert result.missing_changes
    assert result.missing_changes[0]["file_path"] == "f.txt"
    assert any(
        "feature" in line for line in result.missing_changes[0]["missing_lines"]
    )


def test_unexpected_file_in_merge_commit(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")

    run(tmp_path, "merge", "--no-ff", "--no-commit", "feature")
    (tmp_path / "extra.txt").write_text("extra\n")
    run(tmp_path, "add", "extra.txt")
    run(tmp_path, "commit", "-q", "-m", "merge feature with extras")

    result = MergeVerifier(GitWrapper(tmp_path)).verify(
        "main", source_branch="feature"
    )

    assert result.is_fully_consistent is False
    assert [change["file_path"] for change in result.unexpected_changes] == [
        "extra.txt"
    ]


def test_report_drives_expected_changes(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    base_sha = run(tmp_path, "rev-parse", "HEAD")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")

    import asyncio

    intent = asyncio.run(
        AnalysisService(tmp_path).generate_intent_report(
            "feature", revision_range=f"{base_sha}..feature"
        )
    )

    run(tmp_path, "checkout", "-q", "main")
    commit_file(tmp_path, "main.txt", "main\n", "main work")
    run(tmp_path, "merge", "--no-ff", "-m", "merge feature", "feature")

    result = MergeVerifier(GitWrapper(tmp_path)).verify("main", report=intent)

    assert result.is_fully_consistent is True


def test_report_with_unknown_commit_is_missing(tmp_path):
    repo = make_clean_merge(tmp_path)
    report = IntentReport(
        branch_name="feature",
        generated_at=datetime.now(),
        commit_narratives=[
            ActionNarrative(
                commit_hexsha="0" * 40,
                author_name="T",
                authored_date=0,
                commit_message="ghost",
                synthesized_narrative="ghost",
                is_consistent=True,
                discrepancy_notes="",
            )
        ],
    )

    result = MergeVerifier(GitWrapper(repo)).verify("main", report=report)

    assert result.is_fully_consistent is False
    assert result.missing_changes[0]["change_type"] == "missing-commit"


def test_fast_forward_merge_is_consistent(tmp_path):
    init_repo(tmp_path)
    commit_file(tmp_path, "base.txt", "base\n", "base")
    run(tmp_path, "checkout", "-q", "-b", "feature")
    commit_file(tmp_path, "feature.txt", "feature\n", "feature work")
    run(tmp_path, "checkout", "-q", "main")
    run(tmp_path, "merge", "--ff-only", "feature")

    result = MergeVerifier(GitWrapper(tmp_path)).verify(
        "main", source_branch="feature"
    )

    assert result.is_fully_consistent is True


def test_format_summary_mentions_problems(tmp_path):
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

    verifier = MergeVerifier(GitWrapper(tmp_path))
    result = verifier.verify("main", source_branch="feature")
    summary = verifier.format_summary(result)

    assert "Consistent: no" in summary
    assert "Missing changes" in summary
    assert "f.txt" in summary
