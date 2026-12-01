"""Shared rebase-detection helpers.

The reflog is the only local record that a rebase happened: git writes
``rebase (finish): refs/heads/<branch>`` when a rebase completes.  Both the
``detect-rebased`` command and ``AnalysisService`` use these helpers so the two
paths cannot drift apart.
"""

import calendar
import re
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

REBASE_FINISH_MESSAGE = "rebase (finish)"
BRANCH_IN_MESSAGE = re.compile(r"refs/heads/(\S+)")

_RELATIVE_SINCE = re.compile(
    r"^(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago$",
    re.IGNORECASE,
)

_UNIT_SECONDS = {
    "second": 1,
    "minute": 60,
    "hour": 60 * 60,
    "day": 24 * 60 * 60,
    "week": 7 * 24 * 60 * 60,
    "month": 30 * 24 * 60 * 60,
    "year": 365 * 24 * 60 * 60,
}


def _now_timestamp(now: Optional[Any] = None) -> float:
    if now is None:
        return datetime.now().timestamp()
    if isinstance(now, (int, float)):
        return float(now)
    if isinstance(now, datetime):
        return now.timestamp()
    raise TypeError(f"Unsupported 'now' value: {now!r}")


def parse_since(value: Any, now: Optional[Any] = None) -> float:
    """Parse a ``--since`` value into an epoch timestamp.

    Accepted forms: epoch seconds (only when passed as a number), ISO-8601
    (``2026-12-01``, ``2026-12-01T09:30:00``, ``...Z``), ``today``,
    ``yesterday`` and ``N seconds|minutes|hours|days|weeks|months|years ago``.

    Raises :class:`ValueError` for anything else so the CLI can exit non-zero
    instead of silently treating every branch as recent.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)

    text = str(value).strip()
    if not text:
        raise ValueError("Empty --since value")

    lowered = text.lower()
    if lowered in ("today", "yesterday"):
        day = datetime.now().date()
        if lowered == "yesterday":
            day = day - timedelta(days=1)
        return datetime(day.year, day.month, day.day).timestamp()

    relative = _RELATIVE_SINCE.match(text)
    if relative:
        amount = int(relative.group(1))
        unit = relative.group(2).lower()
        return _now_timestamp(now) - amount * _UNIT_SECONDS[unit]

    if re.fullmatch(r"\d+", text):
        return float(text)

    iso_text = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_text)
    except ValueError as exc:
        raise ValueError(
            f"Invalid --since value {value!r}: use an ISO date, 'today', "
            "'yesterday' or 'N days ago'"
        ) from exc
    return parsed.timestamp()


def _entry_field(entry: Any, name: str, default: Any = None) -> Any:
    if isinstance(entry, dict):
        return entry.get(name, default)
    return getattr(entry, name, default)


def _entry_timestamp(entry: Any) -> Optional[float]:
    """Normalise the several shapes a reflog entry timestamp can take."""
    value = _entry_field(entry, "time")
    if value is None:
        value = _entry_field(entry, "timestamp")
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, (tuple, list)):
        return float(value[0]) if value else None
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
    # time.struct_time and similar sequences
    try:
        return float(calendar.timegm(value))
    except (TypeError, ValueError):
        return None


def find_rebased_branches(
    entries: Iterable[Any],
    since: Optional[Any] = None,
    now: Optional[Any] = None,
) -> List[str]:
    """Return branch names that finish a rebase, newest first, deduplicated.

    ``entries`` may be GitPython ``RefLogEntry`` objects or plain mappings with
    ``message`` and ``time`` keys (useful in tests).  ``since`` is passed to
    :func:`parse_since`; entries without a readable timestamp are excluded when
    a cutoff is requested.
    """
    cutoff = parse_since(since, now) if since is not None else None

    rows: List[Dict[str, Any]] = []
    for entry in entries:
        message = _entry_field(entry, "message", "") or ""
        if REBASE_FINISH_MESSAGE not in message:
            continue
        match = BRANCH_IN_MESSAGE.search(message)
        if not match:
            continue
        timestamp = _entry_timestamp(entry)
        if cutoff is not None and (timestamp is None or timestamp < cutoff):
            continue
        rows.append({"name": match.group(1), "timestamp": timestamp})

    rows.sort(
        key=lambda row: row["timestamp"] if row["timestamp"] is not None else 0.0,
        reverse=True,
    )

    seen = set()
    branches: List[str] = []
    for row in rows:
        if row["name"] in seen:
            continue
        seen.add(row["name"])
        branches.append(row["name"])
    return branches
