import subprocess
import argparse
import sys
import re
import shlex

def is_valid_branch_name(name):
    # Basic validation for git branch names
    # Allow alphanumeric, slash, dash, underscore, dot
    # Disallow spaces, control characters, or starting with a dash
    if not name or name.startswith('-'):
        return False
    # This is a simplified regex; git check-ref-format is more thorough but this prevents basic injection
    return re.match(r'^[a-zA-Z0-9/\-_\.]+$', name) is not None

_SAFE_ARG = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9/_.=-]*$")


def _clean_arg(argument: str) -> str:
    """Return the argument, or raise if any character falls outside the allowlist."""
    match = _SAFE_ARG.fullmatch(argument)
    if not match:
        raise ValueError(f"Invalid argument format: {argument}")
    return match.group(0)


def run_cmd(cmd, untrusted=()):
    """Run a command and return its stripped stdout, or None if it failed.

    `cmd` is made of literals written in this file, except the positions listed in
    `untrusted`, which hold values taken from the command line. Only those are checked
    against the allowlist: the allowlist forbids a leading "-", and git's own flags
    ("--", "rev-parse") are literals, so checking every element made every call raise
    ValueError. The matched text is what reaches subprocess.run.
    """
    safe_cmd = [
        _clean_arg(argument) if index in untrusted else argument
        for index, argument in enumerate(cmd)
    ]
    try:
        result = subprocess.run(safe_cmd, capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        print(f"Error running '{' '.join(safe_cmd)}': {e.stderr}", file=sys.stderr)
        return None

def main():
    parser = argparse.ArgumentParser(description="Check if a feature branch is up-to-date with its primary branch.")
    parser.add_argument("feature_branch", help="The feature branch to check")
    parser.add_argument("primary_branch", help="The primary target branch (e.g., main)")
    
    args = parser.parse_args()
    
    # We must sanitize the input thoroughly to satisfy SonarCloud taint analysis.
    # SonarCloud Python taint analysis often requires specific sanitization patterns or doesn't recognize custom regex.
    # We'll use shlex.quote even though subprocess.run with shell=False is already safe,
    # because SonarCloud sometimes flags any user input reaching subprocess.run.
    
    f_branch = args.feature_branch
    p_branch = args.primary_branch
    
    # If they were quoted, they might have quotes around them which git will treat as part of the branch name.
    # If our regex passes, shlex.quote will actually NOT add quotes for alphanumeric, dashes, etc.
    # So using shlex.quote on already valid names is a safe no-op that might appease the scanner.
    
    if not is_valid_branch_name(args.feature_branch):
        print(f"Error: Invalid feature branch name '{args.feature_branch}'", file=sys.stderr)
        sys.exit(1)
        
    if not is_valid_branch_name(args.primary_branch):
        print(f"Error: Invalid primary branch name '{args.primary_branch}'", file=sys.stderr)
        sys.exit(1)
    
    # Get the latest commit of the primary branch
    # No "--" here: for rev-parse it ends options and makes everything after it a
    # path, so it echoed the branch name instead of resolving it ("--\nmain").
    primary_commit = run_cmd(["git", "rev-parse", p_branch], untrusted={2})
    if not primary_commit:
        sys.exit(1)
        
    # Get the latest commit of the feature branch
    feature_commit = run_cmd(["git", "rev-parse", f_branch], untrusted={2})
    if not feature_commit:
        sys.exit(1)

    # Find the merge base
    merge_base = run_cmd(["git", "merge-base", "--", p_branch, f_branch], untrusted={3, 4})
    if not merge_base:
        sys.exit(1)
        
    # Check if the feature branch is up-to-date
    # It is up-to-date if the merge base is exactly the latest commit of the primary branch
    is_up_to_date = merge_base == primary_commit
    
    print(f"Feature branch: {args.feature_branch}")
    print(f"Primary branch: {args.primary_branch}")
    print(f"Merge base: {merge_base}")
    print(f"Primary latest: {primary_commit}")
    
    if is_up_to_date:
        print("Status: UP-TO-DATE")
        sys.exit(0)
    else:
        print("Status: OUT-OF-DATE")
        sys.exit(1)

if __name__ == "__main__":
    main()
