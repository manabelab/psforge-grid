# Development

## Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) (recommended) or pip

## Install Development Dependencies

```bash
# Using uv (recommended)
uv pip install -e ".[dev]"

# Or using pip
pip install -e ".[dev]"
```

## Pre-commit Hooks

Pre-commit hooks automatically run ruff (lint + format) and mypy (type check) before each commit.

### Option 1: Global Install with pipx (Recommended)

Using [pipx](https://github.com/pypa/pipx) for global installation is recommended, especially when using **git worktree** for parallel development. This ensures `pre-commit` is available across all worktrees without additional setup.

```bash
# Install pipx if not already installed
brew install pipx  # macOS
# or: pip install --user pipx

# Install pre-commit globally
pipx install pre-commit

# Install hooks (only needed once per repository)
pre-commit install

# Run hooks manually on all files
pre-commit run --all-files
```

**Why pipx?**
- Works across all git worktrees without per-worktree setup
- Isolated environment prevents dependency conflicts
- Single installation, works everywhere

### Option 2: Local Install in Virtual Environment

```bash
# Install pre-commit in your virtual environment
pip install pre-commit

# Install hooks
pre-commit install

# Run hooks manually on all files
pre-commit run --all-files
```

> **Note:** CI runs ruff and mypy checks via GitHub Actions (`.github/workflows/test.yml`), so code quality is enforced on push/PR even if local hooks are skipped.

## Manual Code Quality Checks

```bash
# Lint with ruff
ruff check src/ tests/

# Format with ruff
ruff format src/ tests/

# Type check with mypy
mypy src/
```

## Run Tests

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest --cov=src tests/

# Run specific test file
pytest tests/test_json_io.py -v

# Run the examples in the docstrings (CI runs these too)
pytest --doctest-modules src/
```

## Editor Setup (VSCode / Cursor)

This project includes `.vscode/` configuration for seamless development:

- **Format on Save**: Automatically formats code with ruff
- **Organize Imports**: Automatically sorts imports
- **Type Checking**: Mypy extension provides real-time type checking

**Recommended Extensions:**

| Extension | Purpose |
|-----------|---------|
| `charliermarsh.ruff` | Ruff linter and formatter |
| `ms-python.mypy-type-checker` | Mypy type checker |
| `ms-python.python` | Python language support |

## Project Structure

See [Architecture](Architecture#module-structure) for the complete module structure.

## Contributing

To maintain the ability to offer commercial licenses and ensure the long-term sustainability of this project, we do not accept external code contributions (Pull Requests) at this time.

We still highly value your feedback — please feel free to open [Issues](https://github.com/manabelab/psforge-grid/issues) for bug reports and feature suggestions.

### Branch Strategy

```
main ────────●─────────────●───→ Releases (tagged: v0.5.0, v1.0.0...)
             ↑             ↑
develop ──●──●──●──●──●──●─●───→ Development mainline
           \   /   \     /
            ───     ─────
       feature/x  feature/y
```

| Branch | Purpose |
|--------|---------|
| `main` | Stable releases only (tagged) |
| `develop` | Development mainline |
| `feature/*` | Individual features (branch from develop, merge back) |

### Git Worktree for Parallel Development

```bash
# Add a worktree for a feature branch
git worktree add ../psforge-grid-wt/feature-name feature/feature-name

# List all worktrees
git worktree list

# Remove after merging
git worktree remove ../psforge-grid-wt/feature-name
```
