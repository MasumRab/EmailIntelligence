import re
import subprocess
import sys

_SAFE_REF = re.compile(r'^[A-Za-z0-9][A-Za-z0-9/_.-]*$')

def _is_safe_ref(name: str) -> bool:
    return bool(name) and bool(_SAFE_REF.match(name))

def check_branch_status(branch):
    if not _is_safe_ref(branch):
        return "error"
    try:
        # Try to merge main into branch in memory without modifying working tree
        base = subprocess.run(['git', 'merge-base', 'main', '--', branch], capture_output=True, text=True, check=True).stdout.strip()
        # The three-argument form of merge-tree does not accept a "--" separator: it
        # exits 129 with a usage message, which the surrounding except would report as
        # "error" for every branch. merge-base above keeps its separator; merge-tree
        # must not have one.
        result = subprocess.run(['git', 'merge-tree', base, 'main', branch], capture_output=True, text=True, check=True)
        if '<<<<<<<' in result.stdout:
            return "conflicting"
        return "clean"
    except subprocess.CalledProcessError:
        return "error"

def process_branches(branches):
    results = {}
    for branch in branches:
        results[branch] = check_branch_status(branch)
        print(f"{branch}: {results[branch]}")
    return results

if __name__ == '__main__':
    process_branches(sys.argv[1:])
