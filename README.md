# fsbrowse

A personal, read-only file system browser served from localhost, plus
`ftree`, a terminal directory tree. Both share the same rules for which
entries to hide and which directories to show without recursing into.

- `fsb [PATH]`: open `PATH` in the browser, through one loopback-only web
  server that serves your home directory and stays running. Works over SSH
  port forwarding. The design is in [docs/SPEC.md](docs/SPEC.md).
- `ftree [PATH]`: print a directory tree with permissions and sizes.

macOS and Linux only. MIT licensed.

## Installation

You need [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/walkerh/fsbrowse
```

## fsb

List, column, and tree views of a directory, with source, Markdown, TSV
and CSV table, and image viewers, and HTML pages opened in their own tab.

```bash
fsb start            # start the server (once; says so if already running)
fsb                  # open the current directory in a browser tab
fsb ~/projects/x.md  # open another directory, or a file in its viewer
fsb url docs         # print the URL instead
fsb status           # is it running? (exit 1 if not)
fsb stop
```

The server serves your home directory on port 8471, and a tab opened on a
directory can go up from there to the top. `fsb start --root DIR --port N`,
or `root` and `port` in `~/.config/fsb/config.toml`, choose others:

```toml
root = "~"
port = 8471
```

`fsb serve` runs the server in the foreground instead (for debugging, or a
launchd or systemd unit). There is one server per user per host. `fsb`
never starts it: with no server running it says so and exits 1.

The server's secret token is in `~/.local/state/fsb/server-HOST.json`
(under `$XDG_STATE_HOME` if set), readable only by you, with its log
beside it. `fsb` puts the token in each URL it opens; opening one swaps it
for a session cookie, so it drops out of the address bar. The cookie lasts
until the server restarts, so bookmarks keep working; after a restart, run
`fsb` once in each browser. Before sending the token, `fsb` checks that the
server on the port proves it holds the token, so nothing else that grabbed
the port can collect it. The server listens on 127.0.0.1 only and writes
nothing but its state file and log. It never opens anything in `/proc`,
`/sys`, or `/dev`, which hold pseudo-files rather than files.

On a remote machine (e.g. a cluster login node), run `fsb start` there,
then `fsb --no-browser`, and forward the port from your laptop; it prints
the exact `ssh -L` command. On Linux without a display `fsb` does this on
its own.

### Keys

Movement keys are positional: W/A/S/D means those physical keys on any
layout (`,` `A` `O` `E` on Dvorak). `/`, `.`, `r`, `f`, `c`, `?`, and the
digits are the characters typed.

| Key | Action |
| --- | --- |
| W, ↑ / S, ↓ | Move selection up / down |
| Home / End, PgUp / PgDn | First / last, page up / down |
| D, →, Enter | Open folder or file |
| A, ←, Backspace | Go to parent |
| `/` | Filter by name; Enter keeps the filter, Esc clears it |
| `.` | Toggle hidden entries (dot-files, rule-hidden, gitignored) |
| `r` | Reload the listing from disk |
| `f` | Maximize the column or tree view's preview (toggle) |
| `c` | Copy the selection's absolute path (also the Copy path button) |
| `1` / `2` / `3` | List / column / tree view |
| `?` | Show the keys (also the `?` button); Esc, Q, or `?` closes |

To change them, run `fsb write-keys`. It writes
`~/.config/fsb/keys.toml` (under `$XDG_CONFIG_HOME` if set) listing every
action with its default keys, commented out; it will not overwrite an
existing file unless you add `--force`. Uncomment and edit the actions you
want to change; the rest keep their defaults, and with no file at all you
get the defaults above. For example:

```toml
up = ["KeyK", "ArrowUp"]     # positional: the K key's place
down = ["KeyJ", "ArrowDown"]
help = "h"                   # one character: the character typed
```

A one-character key is the character typed; a longer name is a
[`KeyboardEvent.code`](https://developer.mozilla.org/en-US/docs/Web/API/UI_Events/Keyboard_event_code_values)
(a key's place on the keyboard). `[]` unbinds an action. Esc always
closes. The server reads the file when it starts (so restart it after a
change), and refuses to start if the file names an unknown action or key,
or binds one key to two actions.

Click a column heading to sort by it; folders always come first.

The filter matches any part of a name, ignoring case, as you type; ↑ and
↓ move the selection without leaving the box. It filters the current
folder in the list view, the selection's column in the column view, and
every open folder in the tree view (keeping the folders that hold a
match). Opening another folder clears it.

Copy path copies the selected entry's path (in the list view, the folder
itself when it is empty) as you browsed to it, symlinks not resolved.
Paste it into Chrome's address bar to open a page with JavaScript working,
which `fsb`'s own Page tab cannot run, or into an SSH session on a
cluster.

In a file viewer, W/S, the arrows, and PgUp/PgDn scroll; A, ←, Backspace,
or Esc goes back to the listing; `r` reloads the file. Files over 2 MiB
show their first 2 MiB with a "Load all" button. Markdown renders without
raw HTML and never loads remote images.

The View menu, or `1`, `2`, `3`, switches between the list, column, and
tree views (remembered across launches). In the column view, W/S move within a column and A/D
between columns; selecting a file previews it on the right. D, →, or
Enter on a file moves the keys into the preview to scroll it; A, ←, or
Esc returns to the columns. Only the deepest columns that fit are shown,
so the preview keeps most of the width. `f` (or the Full button)
maximizes the preview whenever it has the keys, until pressed again.

The tree view has the same preview. D or → opens a folder, and on an
open folder steps into it; A or ← closes an open folder, else goes to
the folder above. Clicking a folder's arrow opens or closes it. Stubs
(`.git`, `.venv`, `node_modules`, ...) open only when asked.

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
