"""
Resolve Command Module

Resolves an individual index conflict with a deterministic strategy.
"""

import json
from argparse import Namespace
from typing import Any, Dict

from ..interface import Command


class ResolveCommand(Command):
    """
    Command for resolving specific conflicts using strategies.

    The conflict id is the conflicted path.  Supported strategies are
    ``take_ours``/``ours``, ``take_theirs``/``theirs``, ``union``/``both`` and
    ``semantic``.  ``semantic`` is advisory only: it reports what an optional
    semantic backend could do and exits non-zero without touching the index.
    """

    @property
    def name(self) -> str:
        return "git-resolve"

    @property
    def description(self) -> str:
        return "Resolve a specific conflict using a strategy"

    def add_arguments(self, parser: Any) -> None:
        """Add command-specific arguments."""
        parser.add_argument(
            "conflict_id", help="Path of the conflicted file to resolve"
        )
        parser.add_argument(
            "strategy_id",
            help=(
                "Resolution strategy: take_ours|ours, take_theirs|theirs, "
                "union|both, semantic"
            ),
        )
        parser.add_argument("--json", action="store_true", help="Output as JSON")

    def get_dependencies(self) -> Dict[str, Any]:
        """The engine is imported lazily; no global dependencies are required."""
        return {}

    def set_dependencies(self, dependencies: Dict[str, Any]) -> None:
        """No injectable dependencies are used."""
        self._injected_dependencies = dependencies

    async def execute(self, args: Namespace) -> int:
        """Execute the resolve command."""
        try:
            from src.core.resolution.engine import IndexResolver

            resolver = IndexResolver(".")
            outcome = resolver.resolve_path(args.conflict_id, args.strategy_id)

            if args.json:
                print(json.dumps(outcome.to_dict(), indent=2))
            else:
                print(f"Resolving {outcome.path} with {outcome.method}...")
                if outcome.success:
                    if outcome.resolved_oid:
                        print(f"Resolved entry: {outcome.resolved_oid}")
                    elif outcome.index_updated:
                        print("Removed the path from the index.")
                    else:
                        print("Already resolved; nothing to do.")
                else:
                    print(f"Error: {outcome.error}")

            return 0 if outcome.success else 1

        except ValueError as exc:
            print(f"Error: {exc}")
            return 1
        except ImportError as exc:
            print(f"Error: Required module not available: {exc}")
            return 1
        except Exception as exc:
            print(f"Error during resolution: {exc}")
            return 1
