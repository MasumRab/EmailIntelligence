import subprocess

import pytest

from src.lib.git_wrapper import GitWrapper
from src.services.analysis_service import (
    AnalysisService,
    DiffParser,
    LocalNarrativeGenerator,
)


MODIFY_DIFF = """diff --git a/src/foo.py b/src/foo.py
index 1111111..2222222 100644
--- a/src/foo.py
+++ b/src/foo.py
@@ -1,2 +1,2 @@
-old value
+new value
 context
"""

ADD_DIFF = """diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+alpha
+beta
"""

DELETE_DIFF = """diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
"""

RENAME_DIFF = """diff --git a/old_name.py b/new_name.py
similarity index 100%
rename from old_name.py
rename to new_name.py
"""

BINARY_DIFF = """diff --git a/image.png b/image.png
index 1111111..2222222 100644
Binary files a/image.png and b/image.png differ
"""


def test_parse_modify():
    records = DiffParser().parse_diff_for_changes(MODIFY_DIFF)
    assert len(records) == 1
    record = records[0]
    assert record["file_path"] == "src/foo.py"
    assert record["old_path"] == "src/foo.py"
    assert record["change_type"] == "modify"
    assert record["added_lines"] == 1
    assert record["removed_lines"] == 1
    assert record["added_content"] == ["new value"]
    assert record["removed_content"] == ["old value"]
    assert record["hunks"][0]["header"].startswith("@@ -1,2 +1,2 @@")


def test_parse_add_delete():
    parser = DiffParser()
    add = parser.parse_diff_for_changes(ADD_DIFF)[0]
    assert add["change_type"] == "add"
    assert add["file_path"] == "new.txt"
    assert add["added_lines"] == 2
    assert add["removed_lines"] == 0

    delete = parser.parse_diff_for_changes(DELETE_DIFF)[0]
    assert delete["change_type"] == "delete"
    assert delete["file_path"] == "gone.txt"
    assert delete["removed_lines"] == 1


def test_parse_rename():
    record = DiffParser().parse_diff_for_changes(RENAME_DIFF)[0]
    assert record["change_type"] == "rename"
    assert record["file_path"] == "new_name.py"
    assert record["old_path"] == "old_name.py"


def test_parse_binary():
    record = DiffParser().parse_diff_for_changes(BINARY_DIFF)[0]
    assert record["is_binary"] is True
    assert record["file_path"] == "image.png"
    assert record["added_lines"] == 0
    assert record["removed_lines"] == 0


def test_parse_multiple_files():
    records = DiffParser().parse_diff_for_changes(MODIFY_DIFF + ADD_DIFF)
    assert [record["file_path"] for record in records] == ["src/foo.py", "new.txt"]


def test_parse_from_gitpython_diffindex(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "t@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True
    )
    (tmp_path / "a.txt").write_text("one\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-q", "-m", "first"], check=True
    )
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-q", "-m", "second"], check=True
    )

    wrapper = GitWrapper(tmp_path)
    diff_index = wrapper.get_commit_diff(wrapper.get_commit_by_hexsha("HEAD"))
    records = DiffParser().parse_diff_for_changes(diff_index)
    assert len(records) == 1
    assert records[0]["file_path"] == "a.txt"
    assert records[0]["change_type"] == "modify"
    assert records[0]["added_content"] == ["two"]


def test_prioritize_production_before_tests():
    parser = DiffParser()
    records = [
        {
            "file_path": "tests/test_big.py",
            "change_type": "modify",
            "added_lines": 500,
            "removed_lines": 500,
        },
        {
            "file_path": "src/small.py",
            "change_type": "modify",
            "added_lines": 1,
            "removed_lines": 1,
        },
        {
            "file_path": "src/big.py",
            "change_type": "modify",
            "added_lines": 20,
            "removed_lines": 20,
        },
    ]
    ordered = parser.prioritize_code_changes(records)
    assert [record["file_path"] for record in ordered] == [
        "src/big.py",
        "src/small.py",
        "tests/test_big.py",
    ]


@pytest.mark.asyncio
async def test_local_narrative_is_deterministic_and_offline():
    generator = LocalNarrativeGenerator()
    changes = DiffParser().parse_diff_for_changes(MODIFY_DIFF)
    text = "Commit Message: fix the parser\nPrioritized Diff:\n" + DiffParser.format_changes(changes)

    first = await generator.generate_summary(text, changes=changes)
    second = await generator.generate_summary(text, changes=changes)
    assert first == second
    assert first.startswith("fix the parser:")
    assert "src/foo.py" in first
    assert "LLM Summary" not in first


@pytest.mark.asyncio
async def test_analysis_service_uses_real_diffs(tmp_path):
    def run(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "T")
    (tmp_path / "feature.py").write_text("value = 1\n")
    run("add", "feature.py")
    run("commit", "-q", "-m", "add feature")

    service = AnalysisService(tmp_path)
    commit = service.git_wrapper.get_commit_by_hexsha("HEAD")
    narrative = await service.generate_action_narrative(commit)

    assert narrative.commit_hexsha == commit.hexsha
    assert "add feature" in narrative.synthesized_narrative
    assert "feature.py" in narrative.synthesized_narrative
    assert narrative.is_consistent is True

    report = await service.generate_intent_report("main")
    assert len(report.commit_narratives) == 1

    result = await service.verify_integrity(report, "main")
    assert result.is_fully_consistent is True
    assert result.missing_changes == []


@pytest.mark.asyncio
async def test_analysis_service_flags_empty_commit(tmp_path):
    def run(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "T")
    run("commit", "-q", "--allow-empty", "-m", "empty")

    service = AnalysisService(tmp_path)
    commit = service.git_wrapper.get_commit_by_hexsha("HEAD")
    narrative = await service.generate_action_narrative(commit)
    assert narrative.is_consistent is False
    assert "no file changes" in narrative.discrepancy_notes.lower()
