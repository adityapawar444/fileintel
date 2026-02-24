# FileIntel

FileIntel is a cross-platform, read-only CLI for filesystem analysis. It scans metadata only and never modifies files.

## Requirements

- Python 3.12+

## Setup (uv)

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -U pip
uv pip install -e ".[dev]"
```

## Setup (pip)

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

## Run

```bash
fileintel --help
```

Common commands:

```bash
fileintel env
fileintel doctor
fileintel tui
fileintel scan /path/to/scan --sort reclaimable --limit 15
fileintel show 1 /path/to/scan
fileintel large /path/to/scan --min-size 104857600 --limit 15
fileintel orphans /path/to/scan --not-modified-days 180 --min-size 0 --limit 15
fileintel types /path/to/scan --limit 15
```

Output defaults to text. Use `--json` (or `--output json`) for structured JSON output.

Progress UX:
- `fileintel scan` shows live multi-phase progress (Metadata Scan, Partial Hashing, Full Hashing).
- Progress updates in place every ~0.4s and clears on completion.
- Use `--quiet` or `--no-progress` to suppress progress.
- `--verbose` expands output details (full paths/hashes where applicable).
- Set `NO_COLOR=1` to force plain rendering.

Output conventions:
- Text output uses consistent titled sections.
- Default mode is compact and action-focused (basename display in list views).
- Severity labels are size-based:
  - `CRITICAL` >= 1 GB
  - `HIGH` >= 500 MB
  - `MEDIUM` >= 100 MB
  - `LOW` < 100 MB
- List-oriented commands support `--limit`.

Command notes:
- `scan`: duplicate summary + top duplicate groups (default sort: reclaimable).
- `show <group_id>`: deep dive for one duplicate group with full file locations.
- `large`: largest files (default sort: size desc).
- `orphans`: stale-file candidates (default sort: size desc).
- `types`: file category distribution and largest category highlight.

The terminal GUI (`fileintel tui` or `fileintel-tui`) is a thin wrapper over the CLI. Use `Ctrl+R` to run, `Ctrl+L` to clear, and `Ctrl+Q` to quit.
Quick TUI workflow:
- Choose a command from the dropdown.
- Set the path and flags (only the relevant fields are enabled).
- Press Run or use `Ctrl+R` to execute and stream output in the log pane.

## Safety flags

- `--allow-host-access`: required when scanning host paths from restricted environments (for example, container mounts).
- `--include-system`: include system paths that are excluded by default.
- `--follow-symlinks`: follow symlinks for `scan` only.

## Test

```bash
pytest
```

Optional checks:

```bash
ruff check .
mypy
```

## Build Standalone Windows Executable

Local-only packaging for Windows testing (no publish step):

1. Install PyInstaller in your Windows environment.
2. Run the build script from repo root:

```bat
build_windows.bat
```

This generates:

- `dist\fileintel.exe`

You can then run from any directory, for example:

```bat
dist\fileintel.exe scan C:\Users\%USERNAME%\Downloads --allow-host-access
```

Manual build equivalent:

```bat
pyinstaller --onefile ^
            --name fileintel ^
            --clean ^
            --hidden-import send2trash ^
            --hidden-import rich ^
            --hidden-import fileintel.tui ^
            --paths src ^
            src\fileintel\cli.py
```

If you need a spec-driven build, `fileintel.spec` is included:

```bat
pyinstaller --clean fileintel.spec
```
