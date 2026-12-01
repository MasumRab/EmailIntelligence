"""Deterministic git conflict-resolution engine."""

from .engine import (  # noqa: F401
    AutoResolver,
    ConflictModel,
    ConflictType,
    IndexResolver,
    ResolutionOutcome,
    ResolutionStrategy,
    merge_union,
    read_conflict_stages,
    remove_index_entry,
    write_index_entry,
)

__all__ = [
    "AutoResolver",
    "ConflictModel",
    "ConflictType",
    "IndexResolver",
    "ResolutionOutcome",
    "ResolutionStrategy",
    "merge_union",
    "read_conflict_stages",
    "remove_index_entry",
    "write_index_entry",
]
