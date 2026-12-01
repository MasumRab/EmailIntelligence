#!/bin/bash
set -uo pipefail

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <branch_name>"
else
    BRANCH=$1
    echo "Classifying $BRANCH..."
    ahead=$(git rev-list origin/main..origin/$BRANCH --count 2>/dev/null || echo 0)
    behind=$(git rev-list origin/$BRANCH..origin/main --count 2>/dev/null || echo 0)
    
    if [[ "$BRANCH" == *"taskmaster"* ]]; then
        class="Taskmaster"
    elif [[ "$BRANCH" == *"scientific"* ]]; then
        class="Scientific"
    elif [[ "$BRANCH" == *"orchestration"* ]]; then
        class="Orchestration"
    elif [[ "$BRANCH" == *"consolidate"* ]]; then
        class="Consolidation"
    else
        class="Main/Other"
    fi
    echo "Branch: $BRANCH, Class: $class, Ahead: $ahead, Behind: $behind"
fi
