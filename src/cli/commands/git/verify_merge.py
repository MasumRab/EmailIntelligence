"""
Verify Merge Command Module

Implements the verify-merge command for verifying merged branches against IntentReports.
"""

import json
from argparse import Namespace
from typing import Any, Dict

from ..interface import Command


class VerifyMergeCommand(Command):
    """
    Command for verifying a merged branch against an IntentReport.

    This command wraps the MergeVerifier service to ensure that the actual
    changes made in a rebased branch, once merged, reflect the original intentions.
    """

    def __init__(self):
        self._git_wrapper = None

    @property
    def name(self) -> str:
        return "verify-merge"

    @property
    def description(self) -> str:
        return "Verify a merged branch against an IntentReport"

    def add_arguments(self, parser: Any) -> None:
        """Add command-specific arguments."""
        parser.add_argument(
            "merged_branch", help="Name of the branch that was merged into (e.g., 'main')"
        )
        parser.add_argument(
            "--report", type=str, help="Path to the IntentReport JSON file"
        )
        parser.add_argument(
            "--source-branch", type=str, help="The feature branch that was merged"
        )
        parser.add_argument(
            "--json", action="store_true", help="Output the result as JSON"
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit 1 when the merged changes are not fully consistent",
        )
        parser.add_argument(
            "--verbose", action="store_true", help="Enable verbose output"
        )

    def get_dependencies(self) -> Dict[str, Any]:
        """Return required dependencies."""
        return {}

    def set_dependencies(self, deps: Dict[str, Any]) -> None:
        """Set dependencies for the command."""
        if "git_wrapper" in deps:
            self._git_wrapper = deps["git_wrapper"]

    async def execute(self, args: Namespace) -> int:
        """Execute the verify-merge command."""
        try:
            from src.lib.git_wrapper import GitWrapper
            from src.models.unified_analysis import IntentReport
            from src.services.merge_verifier import MergeVerifier

            report = None
            if args.report:
                with open(args.report, "r", encoding="utf-8") as handle:
                    report = IntentReport.from_dict(json.load(handle))

            git_wrapper = self._git_wrapper or GitWrapper(".")
            verifier = MergeVerifier(git_wrapper)

            result = verifier.verify(
                args.merged_branch,
                report=report,
                source_branch=args.source_branch,
            )

            if args.json:
                print(json.dumps(result.to_dict(), indent=2))
            else:
                print(verifier.format_summary(result))

            if args.strict and not result.is_fully_consistent:
                return 1
            return 0

        except (OSError, json.JSONDecodeError) as e:
            print(f"Error reading report: {e}")
            return 1
        except ImportError as e:
            print(f"Error: Required module not available: {e}")
            print("Install gitpython: pip install gitpython")
            return 1
        except ValueError as e:
            print(f"Error: {e}")
            return 1
        except Exception as e:
            print(f"Error during verification: {e}")
            if getattr(args, "verbose", False):
                import traceback

                traceback.print_exc()
            return 1
