#!/bin/bash
set -uo pipefail

if ! command -v uv &> /dev/null; then
    echo "Requires 'uv' but it's not installed. Defaulting to python if installed"
    PYTHON_CMD="python3"
    PYTHONPATH=.:src $PYTHON_CMD -m pytest tests/ src/ modules/ -q -p no:cacheprovider -c pyproject.toml -o addopts="" --continue-on-collection-errors || true
else
    PYTHON_CMD="uv run --with pytest"
    PYTHONPATH=.:src $PYTHON_CMD -m pytest tests/ src/ modules/ -q -p no:cacheprovider -c pyproject.toml -o addopts="" --continue-on-collection-errors || true
fi


echo "Running ruff..."
if command -v ruff &> /dev/null; then
    ruff format --check src/ modules/ || true
else
    uv run ruff format --check src/ modules/ || true
fi
