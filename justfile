# Show available recipes when `just` is run with no arguments.
default:
    @just --list

# Run the test suite.
test:
    uv run --group test pytest

# Run static-analysis checks.
lint:
    uv run --group lint typos
    uv run --group lint ruff check
    uv run --group lint ruff format --check
    uv run --group lint pydoclint .
    uv run --group lint mypy
    uv run --group lint deptry src

# Run security checks.
security:
    uv run --group security bandit -r src/ -n 3 -c pyproject.toml
    uv run --group security pip-audit --ignore-vuln PYSEC-2026-2132

# `--fresh-env` re-reads every page so warnings from unchanged pages are not hidden.
#
# Build the HTML documentation, executing every notebook page.
docs:
    uv run --group docs sphinx-build -W --fresh-env -b html docs docs/_build/html

# Build the source distribution and wheel.
build:
    uv build --no-sources

# Run the main local validation suite.
check: lint security test
