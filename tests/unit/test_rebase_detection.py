from datetime import datetime

import pytest

from src.lib.rebase_detection import find_rebased_branches, parse_since


NOW = datetime(2026, 12, 2, 12, 0, 0)
NOW_TS = NOW.timestamp()
HOUR = 60 * 60
DAY = 24 * HOUR


def entry(message, timestamp):
    return {"message": message, "time": timestamp}


def test_parse_since_epoch_and_numeric_string():
    assert parse_since(1700000000) == 1700000000.0
    assert parse_since("1700000000") == 1700000000.0


def test_parse_since_relative_units():
    assert parse_since("2 hours ago", now=NOW) == NOW_TS - 2 * HOUR
    assert parse_since("3 days ago", now=NOW) == NOW_TS - 3 * DAY
    assert parse_since("1 week ago", now=NOW) == NOW_TS - 7 * DAY
    assert parse_since("2 months ago", now=NOW) == NOW_TS - 60 * DAY
    assert parse_since("1 year ago", now=NOW) == NOW_TS - 365 * DAY


def test_parse_since_today_and_yesterday():
    today = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp()
    yesterday = today - DAY
    assert parse_since("today") == today
    assert parse_since("yesterday") == yesterday


def test_parse_since_iso():
    assert parse_since("2026-12-01") == datetime(2026, 12, 1).timestamp()
    assert parse_since("2026-12-01T09:30:00Z") == datetime.fromisoformat(
        "2026-12-01T09:30:00+00:00"
    ).timestamp()


def test_parse_since_rejects_garbage():
    with pytest.raises(ValueError):
        parse_since("last tuesday-ish")
    with pytest.raises(ValueError):
        parse_since("")


def test_find_rebased_branches_extracts_names_and_dedupes():
    entries = [
        entry("rebase (finish): refs/heads/feature-a onto 123", NOW_TS - HOUR),
        entry("rebase (finish): refs/heads/feature-a onto 123", NOW_TS - 2 * HOUR),
        entry("rebase (finish): refs/heads/feature-b onto 123", NOW_TS - 3 * HOUR),
        entry("commit: fix typo", NOW_TS - 4 * HOUR),
        entry("rebase (start): checkout main", NOW_TS - 5 * HOUR),
        entry("rebase (finish): no branch here", NOW_TS - 6 * HOUR),
    ]

    assert find_rebased_branches(entries) == ["feature-a", "feature-b"]


def test_find_rebased_branches_newest_first():
    entries = [
        entry("rebase (finish): refs/heads/old", NOW_TS - 10 * HOUR),
        entry("rebase (finish): refs/heads/new", NOW_TS - HOUR),
    ]
    assert find_rebased_branches(entries) == ["new", "old"]


def test_find_rebased_branches_since_cutoff():
    entries = [
        entry("rebase (finish): refs/heads/old", NOW_TS - 40 * DAY),
        entry("rebase (finish): refs/heads/new", NOW_TS - HOUR),
        entry("rebase (finish): refs/heads/unknown", None),
    ]

    assert find_rebased_branches(entries, since="7 days ago", now=NOW) == ["new"]


def test_find_rebased_branches_accepts_reflog_like_objects():
    class Entry:
        def __init__(self, message, time):
            self.message = message
            self.time = time

    entries = [
        Entry("rebase (finish): refs/heads/x onto y", (int(NOW_TS), 0)),
    ]
    assert find_rebased_branches(entries) == ["x"]
