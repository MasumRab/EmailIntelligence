# Runbook

Instructions for continuing work manually.

1.  **Checking out branches:**
    `git fetch origin <branch>`
    `git checkout <branch>`
2.  **Probing PRs:**
    Run `docs/jules/sunset/scripts/merge_probe.sh <pr_number>`
    If output is `EXIT_CODE=0 (CLEAN)`, it's safe to merge.
    If `EXIT_CODE=1 (CONFLICT)`, there are merge conflicts.
3.  **Running tests:**
    Run `docs/jules/sunset/scripts/suite.sh`
    Or manually:
    `PYTHONPATH=.:src uv run --with pytest python3 -m pytest tests/ src/ modules/ -q -p no:cacheprovider -c pyproject.toml -o addopts="" --continue-on-collection-errors`
    `uv run ruff format --check src/ modules/`
4.  **Merging PRs:**
    First confirm head commit: `gh pr view <pr_number> --json headRefOid`
    Merge with: `gh pr merge <pr_number> --squash --match-head-commit <sha>`
    If tests fail after merge: `git revert -m 1 <merge_sha>`, push, and record.
