#!/bin/bash
set -uo pipefail

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <pr_number>"
else
    PR=$1
    echo "Probing PR $PR..."
    INFO=$(gh pr view $PR --json baseRefName,headRefOid,headRefName,state -q '"\(.baseRefName) \(.headRefOid) \(.headRefName) \(.state)"' || true)
    if [ -z "$INFO" ]; then
        echo "ERROR: Could not fetch PR $PR"
    else
        read BASE SHA HEAD STATE <<< "$INFO"
        echo "BASE: $BASE, SHA: $SHA, HEAD: $HEAD, STATE: $STATE"

        if [ "$STATE" != "OPEN" ]; then
            echo "PR is not OPEN ($STATE)."
        else
            git fetch origin $BASE 2>/dev/null || true
            git fetch origin $HEAD 2>/dev/null || true

            if ! git merge-tree --write-tree origin/$BASE $SHA >/dev/null; then
                echo "MERGE_PROBE: EXIT_CODE=1 (CONFLICT)"
            else
                echo "MERGE_PROBE: EXIT_CODE=0 (CLEAN)"
            fi
        fi
    fi
fi
