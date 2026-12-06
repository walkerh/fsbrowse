# fsbrowse

A personal, read-only file system browser served from localhost, plus
`ftree`, a terminal directory tree. Both share the same rules for which
entries to hide and which directories to show without recursing into.

- `fsb [PATH]`: start a loopback-only web server on `PATH` and open it in
  the browser, Jupyter-style. Works over SSH port forwarding. **Under
  construction**; the design is in [docs/SPEC.md](docs/SPEC.md).
- `ftree [PATH]`: print a directory tree with permissions and sizes.

macOS and Linux only. MIT licensed.

## Installation

You need [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/walkerh/fsbrowse
```

## ftree

### Basic usage

```bash
ftree          # Show tree of current directory
ftree /path    # Show tree of specific directory
```

Output longer than the terminal is paged through `$PAGER` (default
`less -R`). Set `PAGER` to an empty string, or pass `-n`, to disable
paging.

### Stdin mode

When no path argument is given and stdin is a pipe, `ftree` reads paths from
stdin (one per line) and displays them as a tree. Stat info (permissions, size)
is shown for paths that exist on disk.

```bash
find . -name "*.py" | ftree
fd --type f | ftree
git ls-files | ftree
```

### Options

- `-u, --user-group` — Include user and group columns
- `-d, --date` — Show ISO date and time before each name
- `-w, --weekday` — Show weekday abbreviation (alone or with `-d`)
- `-I, --ignore GLOB` — Add additional glob pattern to hide (repeatable)
- `-n, --no-pager` — Disable automatic paging
- `-h, --help` — Show help message

Globs match from the right: `-I build` hides any entry named `build`, and
`-I "docs/*.md"` hides Markdown files directly inside any `docs` directory.

### Examples

```bash
ftree -u /tmp                       # with user/group columns
ftree -I "*.egg-info" -I "build"    # hide more entries
ftree -u -I "*.log" /path/to/project
find . -name "*.md" | ftree         # only Markdown files
```

### Output format

1. **Permissions** — Unix file mode (e.g., `-rw-r--r--`, `drwxr-xr-x`)
2. **User/Group** (with `-u`) — File owner and group
3. **Size** — Human-readable file size (— for directories)
4. **Date** (with `-d` and/or `-w`) — Modification time
5. **Name** — Directories shown with a trailing `/`
6. **Symlink target** (if applicable) — What the symlink points to

Directories are bold blue, stubbed directories dim bold blue, symlinks
italic. `ftree` never follows symlinks.

## Hide and stub rules

`ftree` and `fsb` share these rules (`src/fsbrowse/rules.py`). `ftree`
omits hidden entries entirely; `fsb` hides them behind a show-hidden
toggle.

### Hidden

| Pattern | What it hides |
|---|---|
| `.DS_Store` | macOS metadata files |
| `__pycache__` | Python bytecode cache directories |
| `*.egg-info` | Python packaging metadata |
| `*.pyc`, `*.pyo` | Legacy Python bytecode files |
| `.*_cache` | Tool caches (`.mypy_cache`, `.ruff_cache`, `.pytest_cache`, …) |
| `.cache` | Generic hidden cache directory |
| `.*_checkpoints` | Notebook and model checkpoints (`.ipynb_checkpoints`, …) |
| `*~` | Emacs backup files |
| `.tmp*` | Temporary hidden files and directories |
| `Icon` (0 bytes) | macOS custom folder icon resource file (`Icon\r`) |

### Stubbed

Stubbed directories are shown but not expanded. This confirms they exist
without cluttering the output.

| Entry | Type | What it stubs |
|---|---|---|
| `.claude` | exact name | Claude Code project settings |
| `.local` | exact name | Local tool state |
| `.venv` | exact name | Python virtual environment |
| `node_modules` | exact name | npm dependencies |
| `trash`, `.trash` | exact name | Trash directories |
| `_to_delete` | exact name | Directories staged for deletion |
| `*.git` | glob | Git metadata (`.git`) and bare repos (`project.git`) |
| `*tmp` | glob | Any directory whose name ends in `tmp` |

## Development

```bash
uv sync
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
uv run pytest
```

`ftree` was previously a standalone script in
[walkerh/ftree](https://github.com/walkerh/ftree); its history continues
here.
