"""Deterministic conflict-resolution engine for the ``git-resolve`` command.

The engine works directly on the git index: it reads the three conflict stages,
resolves them with a deterministic strategy, and writes the result back with
``git update-index``.  It never edits the worktree, so an operator can still
inspect the conflict markers until they choose to check the file out.

Only the standard library is used.  The optional semantic backend is imported
lazily and is advisory-only: it never writes the index.
"""

import os
import subprocess
import tempfile
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

REGULAR_MODES = ("100644", "100755")


class ResolutionStrategy(str, Enum):
    TAKE_OURS = "take_ours"
    TAKE_THEIRS = "take_theirs"
    UNION = "union"
    SEMANTIC = "semantic"

    @classmethod
    def from_id(cls, value: Any) -> "ResolutionStrategy":
        """Accept the enum, its value, or the CLI aliases.

        ``ours``/``theirs``/``both`` are kept for compatibility with the older
        command help text.
        """
        if isinstance(value, cls):
            return value
        text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "ours": cls.TAKE_OURS,
            "take_ours": cls.TAKE_OURS,
            "theirs": cls.TAKE_THEIRS,
            "take_theirs": cls.TAKE_THEIRS,
            "both": cls.UNION,
            "union": cls.UNION,
            "semantic": cls.SEMANTIC,
        }
        if text not in aliases:
            choices = ", ".join(sorted(aliases))
            raise ValueError(f"Unknown strategy {value!r}; choose one of: {choices}")
        return aliases[text]


class ConflictType(str, Enum):
    CONTENT = "content"
    BINARY = "binary"
    MODIFY_DELETE = "modify_delete"
    ADD_ADD = "add_add"


@dataclass
class ConflictModel:
    path: str
    conflict_type: ConflictType
    base_oid: Optional[str] = None
    ours_oid: Optional[str] = None
    theirs_oid: Optional[str] = None
    base_mode: Optional[str] = None
    ours_mode: Optional[str] = None
    theirs_mode: Optional[str] = None
    base_content: Optional[bytes] = None
    ours_content: Optional[bytes] = None
    theirs_content: Optional[bytes] = None
    is_binary: bool = False


@dataclass
class ResolutionOutcome:
    path: str
    strategy: str
    success: bool
    method: str
    resolved_oid: Optional[str] = None
    resolved_content: Optional[bytes] = None
    error: Optional[str] = None
    requires_manual_review: bool = False
    index_updated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "strategy": self.strategy,
            "success": self.success,
            "method": self.method,
            "resolved_oid": self.resolved_oid,
            "error": self.error,
            "requires_manual_review": self.requires_manual_review,
            "index_updated": self.index_updated,
        }


# -- git plumbing -------------------------------------------------------------


def _git(repo_path, *args, input_bytes=None, check=False):
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        input=input_bytes,
        capture_output=True,
    )


def _validate_path(path: str) -> None:
    if not path:
        raise ValueError("Conflict path must not be empty")
    if os.path.isabs(path):
        raise ValueError(f"Conflict path must be relative: {path}")
    if ".." in path.replace("\\", "/").split("/"):
        raise ValueError(f"Conflict path must not escape the repository: {path}")


def _parse_ls_files(output: bytes) -> List[Dict[str, Any]]:
    entries = []
    for chunk in output.split(b"\0"):
        if not chunk:
            continue
        try:
            meta, raw_path = chunk.split(b"\t", 1)
            mode, oid, stage = meta.decode("ascii").split()
        except (ValueError, UnicodeDecodeError):
            continue
        entries.append(
            {
                "mode": mode,
                "oid": oid,
                "stage": int(stage),
                "path": raw_path.decode("utf-8", errors="replace"),
            }
        )
    return entries


def read_conflict_stages(repo_path, path: str) -> List[Dict[str, Any]]:
    """Return the unmerged index entries for ``path`` (stages 1/2/3)."""
    _validate_path(path)
    proc = _git(repo_path, "ls-files", "-u", "-z", "--", path)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="replace").strip())
    return [entry for entry in _parse_ls_files(proc.stdout) if entry["path"] == path]


def _read_stage_zero(repo_path, path: str) -> Optional[Dict[str, Any]]:
    proc = _git(repo_path, "ls-files", "-s", "-z", "--", path)
    if proc.returncode != 0:
        return None
    for entry in _parse_ls_files(proc.stdout):
        if entry["path"] == path and entry["stage"] == 0:
            return entry
    return None


def _blob_bytes(repo_path, oid: Optional[str]) -> Optional[bytes]:
    if not oid:
        return None
    proc = _git(repo_path, "cat-file", "blob", oid)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Cannot read blob {oid}: "
            f"{proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    return proc.stdout


def write_index_entry(repo_path, path: str, content: bytes, mode: str) -> str:
    """Write ``content`` as ``path``'s stage-0 index entry; return the new oid."""
    _validate_path(path)
    if mode not in REGULAR_MODES:
        raise ValueError(f"Refusing to write non-regular mode {mode} for {path}")

    hashed = _git(repo_path, "hash-object", "-w", "--stdin", input_bytes=content)
    if hashed.returncode != 0:
        raise RuntimeError(
            hashed.stderr.decode("utf-8", errors="replace").strip()
        )
    oid = hashed.stdout.decode("ascii").strip()

    info = f"{mode} {oid}\t{path}".encode("utf-8") + b"\0"
    updated = _git(
        repo_path, "update-index", "-z", "--index-info", input_bytes=info
    )
    if updated.returncode != 0:
        raise RuntimeError(
            updated.stderr.decode("utf-8", errors="replace").strip()
        )
    return oid


def remove_index_entry(repo_path, path: str) -> None:
    """Remove ``path`` from the index (all stages), leaving the worktree alone."""
    _validate_path(path)
    proc = _git(repo_path, "update-index", "--force-remove", "--", path)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="replace").strip())


def merge_union(base: bytes, ours: bytes, theirs: bytes) -> Tuple[Optional[bytes], Optional[str]]:
    """Three-way merge with git's ``--union`` policy.

    Returns ``(merged_bytes, None)`` or ``(None, error)``.
    """
    with tempfile.TemporaryDirectory(prefix="ei-merge-") as tmp:
        our_path = os.path.join(tmp, "ours")
        base_path = os.path.join(tmp, "base")
        their_path = os.path.join(tmp, "theirs")
        for target, data in (
            (our_path, ours),
            (base_path, base),
            (their_path, theirs),
        ):
            with open(target, "wb") as handle:
                handle.write(data)

        proc = subprocess.run(
            [
                "git",
                "merge-file",
                "-p",
                "--union",
                our_path,
                base_path,
                their_path,
            ],
            capture_output=True,
        )
        if proc.returncode != 0:
            return None, (
                "git merge-file failed with exit "
                f"{proc.returncode}: "
                f"{proc.stderr.decode('utf-8', errors='replace').strip()}"
            )
        return proc.stdout, None


def read_conflict(repo_path, path: str) -> Optional[ConflictModel]:
    """Read a path's conflict stages into a :class:`ConflictModel`."""
    entries = read_conflict_stages(repo_path, path)
    if not entries:
        return None

    by_stage = {entry["stage"]: entry for entry in entries}
    base = by_stage.get(1)
    ours = by_stage.get(2)
    theirs = by_stage.get(3)

    base_content = _blob_bytes(repo_path, base["oid"] if base else None)
    ours_content = _blob_bytes(repo_path, ours["oid"] if ours else None)
    theirs_content = _blob_bytes(repo_path, theirs["oid"] if theirs else None)

    contents = [
        content
        for content in (base_content, ours_content, theirs_content)
        if content is not None
    ]
    is_binary = any(b"\0" in content for content in contents)

    if base is None:
        conflict_type = ConflictType.ADD_ADD
    elif ours is None or theirs is None:
        conflict_type = ConflictType.MODIFY_DELETE
    elif is_binary:
        conflict_type = ConflictType.BINARY
    else:
        conflict_type = ConflictType.CONTENT

    return ConflictModel(
        path=path,
        conflict_type=conflict_type,
        base_oid=base["oid"] if base else None,
        ours_oid=ours["oid"] if ours else None,
        theirs_oid=theirs["oid"] if theirs else None,
        base_mode=base["mode"] if base else None,
        ours_mode=ours["mode"] if ours else None,
        theirs_mode=theirs["mode"] if theirs else None,
        base_content=base_content,
        ours_content=ours_content,
        theirs_content=theirs_content,
        is_binary=is_binary,
    )


# -- resolver -----------------------------------------------------------------


class IndexResolver:
    """Resolve index conflicts without touching the worktree."""

    def __init__(self, repo_path="."):
        self.repo_path = str(repo_path)

    # -- public ------------------------------------------------------------

    def read_conflict(self, path: str) -> Optional[ConflictModel]:
        return read_conflict(self.repo_path, path)

    def resolve_path(
        self, path: str, strategy: Any = ResolutionStrategy.UNION
    ) -> ResolutionOutcome:
        try:
            normalized = ResolutionStrategy.from_id(strategy)
        except ValueError as exc:
            return ResolutionOutcome(
                path=path,
                strategy=str(strategy),
                success=False,
                method="invalid_strategy",
                error=str(exc),
                requires_manual_review=True,
            )

        try:
            _validate_path(path)
        except ValueError as exc:
            return ResolutionOutcome(
                path=path,
                strategy=normalized.value,
                success=False,
                method="invalid_path",
                error=str(exc),
                requires_manual_review=True,
            )

        entries = read_conflict_stages(self.repo_path, path)
        if not entries:
            stage_zero = _read_stage_zero(self.repo_path, path)
            if stage_zero is not None:
                return ResolutionOutcome(
                    path=path,
                    strategy=normalized.value,
                    success=True,
                    method="already_resolved",
                    resolved_oid=stage_zero["oid"],
                    index_updated=False,
                )
            return ResolutionOutcome(
                path=path,
                strategy=normalized.value,
                success=False,
                method="not_a_conflict",
                error=f"No index entry for {path}",
                requires_manual_review=False,
            )

        conflict = read_conflict(self.repo_path, path)
        if conflict is None:  # pragma: no cover - race with another process
            return ResolutionOutcome(
                path=path,
                strategy=normalized.value,
                success=False,
                method="not_a_conflict",
                error=f"No unmerged stages for {path}",
            )
        return self.resolve(conflict, normalized)

    def resolve(
        self, conflict: ConflictModel, strategy: Any = ResolutionStrategy.UNION
    ) -> ResolutionOutcome:
        normalized = ResolutionStrategy.from_id(strategy)
        path = conflict.path

        if normalized is ResolutionStrategy.SEMANTIC:
            return ResolutionOutcome(
                path=path,
                strategy=normalized.value,
                success=False,
                method="semantic_advisory",
                error=(
                    "Semantic resolution is advisory only; it never writes the "
                    "index. Choose take_ours, take_theirs or union, or resolve "
                    "manually."
                ),
                requires_manual_review=True,
            )

        if normalized in (
            ResolutionStrategy.TAKE_OURS,
            ResolutionStrategy.TAKE_THEIRS,
        ):
            return self._take_side(conflict, normalized)

        return self._union(conflict)

    def resolve_all(self, strategy: Any = ResolutionStrategy.UNION) -> List[ResolutionOutcome]:
        proc = _git(self.repo_path, "ls-files", "-u", "-z")
        if proc.returncode != 0:
            raise RuntimeError(
                proc.stderr.decode("utf-8", errors="replace").strip()
            )
        paths = []
        seen = set()
        for entry in _parse_ls_files(proc.stdout):
            if entry["path"] in seen:
                continue
            seen.add(entry["path"])
            paths.append(entry["path"])
        return [self.resolve_path(path, strategy) for path in paths]

    async def semantic_advisory(self, conflict: ConflictModel) -> Dict[str, Any]:
        """Report whether an optional semantic backend is importable.

        This method is advisory-only and never modifies the index.
        """
        try:
            import src.resolution.auto_resolver  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on the branch
            return {
                "available": False,
                "reason": f"semantic backend unavailable: {exc}",
            }
        return {
            "available": True,
            "path": conflict.path,
            "conflict_type": conflict.conflict_type.value,
            "advisory": (
                "A semantic resolver module is present, but semantic resolution "
                "is advisory only in this engine; it never writes the index."
            ),
        }

    # -- strategies --------------------------------------------------------

    def _take_side(
        self, conflict: ConflictModel, strategy: ResolutionStrategy
    ) -> ResolutionOutcome:
        if strategy is ResolutionStrategy.TAKE_OURS:
            oid = conflict.ours_oid
            content = conflict.ours_content
            mode = conflict.ours_mode
            method = "take_ours"
        else:
            oid = conflict.theirs_oid
            content = conflict.theirs_content
            mode = conflict.theirs_mode
            method = "take_theirs"

        try:
            if oid is None:
                remove_index_entry(self.repo_path, conflict.path)
                return ResolutionOutcome(
                    path=conflict.path,
                    strategy=strategy.value,
                    success=True,
                    method=method,
                    resolved_oid=None,
                    resolved_content=None,
                    index_updated=True,
                )

            mode = mode or "100644"
            if mode not in REGULAR_MODES:
                return ResolutionOutcome(
                    path=conflict.path,
                    strategy=strategy.value,
                    success=False,
                    method=method,
                    error=f"Unsupported file mode {mode}",
                    requires_manual_review=True,
                )

            new_oid = write_index_entry(
                self.repo_path, conflict.path, content or b"", mode
            )
            return ResolutionOutcome(
                path=conflict.path,
                strategy=strategy.value,
                success=True,
                method=method,
                resolved_oid=new_oid,
                resolved_content=content or b"",
                index_updated=True,
            )
        except (RuntimeError, ValueError) as exc:
            return ResolutionOutcome(
                path=conflict.path,
                strategy=strategy.value,
                success=False,
                method=method,
                error=str(exc),
                requires_manual_review=True,
            )

    def _union(self, conflict: ConflictModel) -> ResolutionOutcome:
        path = conflict.path
        strategy = ResolutionStrategy.UNION

        def manual(error: str, method: str = "union") -> ResolutionOutcome:
            return ResolutionOutcome(
                path=path,
                strategy=strategy.value,
                success=False,
                method=method,
                error=error,
                requires_manual_review=True,
            )

        if conflict.conflict_type is ConflictType.MODIFY_DELETE:
            return manual(
                "A delete/modify conflict has no union; choose a side or "
                "resolve manually.",
                method="union_modify_delete",
            )
        if conflict.is_binary or conflict.conflict_type is ConflictType.BINARY:
            return manual(
                "Binary conflicts cannot be merged with union.",
                method="union_binary",
            )
        if conflict.ours_content is None or conflict.theirs_content is None:
            return manual("Both sides are required for a union merge.")

        modes = {conflict.ours_mode, conflict.theirs_mode}
        if any(mode not in REGULAR_MODES for mode in modes if mode):
            return manual(
                "Only regular text files can be union-merged.",
                method="union_mode",
            )

        merged, error = merge_union(
            conflict.base_content or b"",
            conflict.ours_content,
            conflict.theirs_content,
        )
        if merged is None:
            return manual(error or "git merge-file failed")

        try:
            new_oid = write_index_entry(
                self.repo_path,
                path,
                merged,
                conflict.ours_mode or conflict.theirs_mode or "100644",
            )
        except (RuntimeError, ValueError) as exc:
            return manual(str(exc))

        return ResolutionOutcome(
            path=path,
            strategy=strategy.value,
            success=True,
            method="union",
            resolved_oid=new_oid,
            resolved_content=merged,
            index_updated=True,
        )


# The command was written against an ``AutoResolver`` name; keep it as an alias
# while the underlying implementation is deterministic and index-based.
AutoResolver = IndexResolver
