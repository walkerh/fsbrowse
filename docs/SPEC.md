# Local File Browser: Spec

A personal, read-only file system browser served from localhost. Launched from a
directory the way `jupyter notebook` is: start it, a browser tab opens, and you
browse that directory tree with good viewers and keyboard navigation.

Project, repo, and PyPI package: `fsbrowse` (`fsb` on PyPI is taken).
Commands: `fsb` (web browser) and `ftree` (terminal tree, migrated from
`walkerh/ftree`). Install with `uv tool install fsbrowse`.

## Goals

- Launch in the current directory (or a given path); open the default browser.
- Read-only. No create, rename, move, delete, or upload, ever.
- Finder-style directory views: list, columns, tree.
- Good viewers for source code, Markdown, and TSV/CSV.
- Keyboard-first navigation that works on a Dvorak keyboard.

## Non-goals

- Editing files, running code, terminals, notebooks.
- Direct remote access. It binds to loopback only. Remote use (e.g. on the
  cluster) is supported through SSH port forwarding, which needs no extra
  exposure.
- Multi-user anything.
- Live file watching. Views refresh on demand (`r`).
- Windows. macOS and Linux only (`ftree` uses `pwd` and `grp`).

## Launch and CLI

```
fsb [PATH] [--port N] [--no-browser] [--help]
```

- `PATH` defaults to the current directory. It becomes the **root**; nothing
  outside it is ever served.
- `--port` defaults to an OS-assigned free port (bind to port 0, read it back).
- On start, print the full URL (with token) to the terminal, then open it in
  the default browser unless `--no-browser`.
- With `--no-browser`, also print an SSH tunnelling hint, e.g.
  `ssh -L PORT:localhost:PORT HOST`.
- Ctrl-C shuts down cleanly.
- Python, packaged with `uv`, runnable as `uv tool install fsbrowse` /
  `uvx --from fsbrowse fsb`.
- Proper `--help` via argparse. Top-down function ordering (main first).

## Security model (Jupyter-style)

- Bind to `127.0.0.1` only. Never `0.0.0.0`.
- At startup generate a token with `secrets.token_urlsafe(32)`.
- Launch URL: `http://127.0.0.1:PORT/?token=TOKEN`.
- First request with a valid token: set a session cookie named `fsb_PORT`
  for the server's port (`HttpOnly`, `SameSite=Strict`, `Path=/`). Cookies
  are not port-scoped, so the port in the name keeps concurrent instances
  from overwriting each other. Then redirect to the same URL with
  the token stripped, so it drops out of the address bar and history.
- Every request (pages, API, raw files) requires the cookie or the token.
  Otherwise 403. Compare with `secrets.compare_digest`.
- Check that the `Host` header's hostname is `localhost`, `127.0.0.1`, or
  `[::1]` (defends against DNS rebinding). Ignore the port: through an SSH
  tunnel the browser sends the local forwarded port, not the server's.
- Token lives only in memory; a restart invalidates old sessions.
- Response headers: a tight `Content-Security-Policy`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

### Path confinement

- All file paths in the API are relative to the root.
- Resolve with `Path.resolve()` and reject anything whose resolved path is not
  inside the resolved root (covers `..` and symlinks that escape).
- Symlinks pointing inside the root are followed; those pointing outside are
  listed but marked and not openable.
- Only GET (and HEAD). Any other method returns 405.

### Untrusted file content

Files under the root are untrusted. Anything that runs script on the app's
origin can use the session to read the whole tree, so file content must
never be executed as part of the app.

- Every `/api/raw` response carries `Content-Security-Policy: sandbox` (the
  browser treats it as a unique, script-less origin even if opened directly)
  and `X-Content-Type-Options: nosniff`.
- Active types (`text/html`, `image/svg+xml`, `application/xhtml+xml`,
  JavaScript, XML) are served as `text/plain`. They are shown as source.
- SVG is not displayed as an image. Show it as source. Revisit only if there
  is a safe way to render it.
- Downloads use `Content-Disposition: attachment`.
- Markdown is rendered with markdown-it `html: false`, so raw HTML in a
  Markdown file shows as text. Link URLs are limited to relative paths,
  `http:`, `https:`, and `mailto:`. No `javascript:` or `data:` URLs.
- The app CSP allows scripts and styles only from `/static/`
  (`default-src 'self'`, no `unsafe-inline`, no `unsafe-eval`).
- Viewers insert file content as text (`textContent`), never as HTML,
  except for output from markdown-it and the highlighter, which escape
  their input.

## Server API

Keep the server thin. It lists and serves; all rendering happens in the browser.

| Endpoint | Returns |
| --- | --- |
| `GET /` | The single-page app |
| `GET /api/list?path=REL` | JSON directory listing |
| `GET /api/raw?path=REL` | File bytes, with a guessed `Content-Type` |
| `GET /static/...` | App JS/CSS and vendored libraries |

Listing entry fields: `name`, `type` (`dir`, `file`, `symlink`), `size`,
`mtime`, `ext`, `hidden` (null, or the reason: `dot`, `rule`, `gitignore`),
`outside_root` (for symlinks), `exec` (executable bit), `lang` (from
extension or shebang, see below), `collapsed` (a stub per the shared rules:
shown but not recursed into).

The server returns every entry with its `hidden` reason; the show-hidden
toggle filters in the browser.

- Large files: `/api/raw` supports a `max_bytes` cap for previews (default
  2 MB), and viewers show a "file truncated, load all?" notice.
- Binary detection: sniff the first few KB; binaries get a metadata panel
  instead of a viewer.
- Vendor all front-end libraries locally so it works offline and the CSP can
  stay strict (no CDNs).

## Directory views

All three use the same `/api/list` data; switching is purely front-end.

1. **List view**: one directory, rows with name, size, modified date; sortable
   columns.
2. **Column view** (Miller columns, like Finder): parent directories left,
   current selection right; selecting a file shows a preview in the last pane.
3. **Tree view**: expandable outline from the root, folders load lazily.

Common to all:

- **Directory collapsing rules come from `ftree`, which moves into this
  package.** Its rules decide when an entry is hidden entirely versus shown
  but not recursed into (stubbed: `.git`, `.venv`, ...). They live in one
  shared module (`rules.py`) used by both `ftree` and `fsb`, so the two tools
  agree by construction. Add `node_modules` to the stub rules.
- **Stubs and hidden entries are always navigable.** A stub is never
  auto-expanded (in tree view, or by any "expand all"), but you can open it
  and browse inside, e.g. `.claude` to read settings. Inside a stub or a
  hidden directory, the ordinary rules apply to its children.
- **One show-hidden toggle**, off by default, covers three kinds of entry:
  dot-files, entries the shared rules hide (`.DS_Store`, `__pycache__`, ...),
  and `.gitignore`d entries. Hidden entries are shown dimmed when revealed.
- `.gitignore` detection: per directory, ask `git check-ignore --stdin` with
  that directory as the working directory, so nested repos (a root holding
  many repos) each use their own ignore rules. Skip silently outside a repo
  or if `git` is missing.
- Folders first, then files, by name (natural sort).
- The current path is reflected in the URL (`#/path/to/dir`) so back/forward
  and bookmarks work.
- Breadcrumb bar at the top.

## File viewers

Choose by extension, falling back to content sniffing.

### File type detection and shebangs

Many scripts have no extension because they're meant to be run directly. For
any text file without a recognized extension, read the first line and, if it
starts with `#!`, detect the language from the interpreter:

- Direct interpreter: `#!/bin/bash`, `#!/usr/bin/python3`, `#!/bin/sh`, etc.
- Via env: `#!/usr/bin/env python3`, `#!/usr/bin/env bash`.
- Via `env -S` with arguments: skip flags and take the first program name.
- **Python has two interpreters to recognize:** `python`/`python3`/`pythonX.Y`
  and `uv`, as in `#!/usr/bin/env -S uv run --script` (PEP 723 inline-metadata
  scripts). Both map to Python highlighting.
- Others to map: `bash`, `sh`, `zsh`, `perl`, `ruby`, `node`, `Rscript`, `awk`.
- Do the detection server-side and add a `lang` field to listing entries, so
  the listing can show a script's type and the viewer picks the right
  highlighter. Also mark files with the executable bit (`exec` field).
- Unit-test the shebang parser with the cases above.

- **Source code**: syntax highlighting (highlight.js or Shiki), line numbers,
  monospace, soft-wrap toggle. Plain text for unknown text types.
- **Markdown**: rendered with markdown-it, GitHub-flavored (tables, task lists,
  fenced code with highlighting). Toggle between rendered and source.
  Relative links and images resolve within the root; links to other files open
  in the browser's viewer.
- **TSV (and CSV)**: interactive table built on Tabulator, with column sort
  and per-column filter plus a global filter. Header row detected.
- **Images**: displayed inline.
- **Everything else**: metadata panel (size, mtime, type) and a raw download
  link.

## Keyboard

Each binding is either **positional** or **mnemonic**, and the keymap
records which:

- Positional bindings match `KeyboardEvent.code` (physical key position), so
  the WASD cluster sits in the same place on any layout. On Dvorak those
  physical keys are `,` `A` `O` `E`. Use these where the geometry is the
  point: movement.
- Mnemonic bindings match `KeyboardEvent.key` (the character typed), so `/`,
  `.`, `?`, and digits mean what their label says on any layout. Use these
  where the meaning of the character is the point.
- The help overlay shows each binding as it appears on the user's own
  keyboard (via `navigator.keyboard.getLayoutMap()` where available).

| Physical key | Arrow | Action |
| --- | --- | --- |
| W | ↑ | Move selection up |
| S | ↓ | Move selection down |
| A | ← | Go to parent / collapse folder (tree) / previous column |
| D | → | Open folder or file / expand folder (tree) / next column |
| Enter | | Open selection |
| Backspace | | Go to parent |
| Esc | | Close viewer, clear filter |
| Ctrl+1 / Ctrl+2 / Ctrl+3 (and plain 1/2/3) | | List / column / tree view |
| `/` | | Filter current listing (type-to-filter) |
| `.` | | Toggle show-hidden (dot, rule-hidden, gitignored) |
| `r` | | Reload the current view from disk |
| `?` | | Show key help overlay |

- Plain number and letter keys are ignored while a text input (the filter
  box, the TSV filters) has focus.
- Inside a viewer, W/S and arrows scroll; A or Esc returns to the listing.
- The keymap lives in one config object (and optionally a user file such as
  `~/.config/fsb/keys.toml`) so bindings can be changed without editing code.

## Suggested stack

- Server: Python 3.12+, standard library `http.server` (`ThreadingHTTPServer`)
  is enough; a small framework like Starlette is fine if preferred.
- Front end: plain JS and CSS, no build step. Vendored highlight.js,
  markdown-it, Tabulator: pinned release files committed under `static/vendor/`
  with their licenses, fetched by a small update script that checks
  checksums. Nothing is downloaded at install or run time.
- Theme: light, dark, or system (default), chosen in the UI and remembered in
  `localStorage`. CSS custom properties, with matching highlight.js themes.
- Tests: pytest for the server (token flow, cookie swap, Host check, path
  escape attempts, 405s). Front-end tests (Playwright smoke tests) are
  deferred; add them once the views stabilize.
- Repo hygiene: pre-commit with gitlint; short descriptive branch names.
- License: MIT. Public on GitHub (`walkerh/fsbrowse`) from the first commit.

## Package layout

```
src/fsbrowse/
  rules.py      # hide/stub rules (from ftree's constants)
  scan.py       # directory listing: stat, hidden, collapsed, symlinks, exec
  lang.py       # shebang/extension detection
  tree_cli.py   # `ftree` entry point (rich)
  server.py     # `fsb` entry point (web)
  static/       # SPA + vendored JS
```

`ftree` keeps its current behaviour (stdin mode, pager, `-I`, `-u`, `-d`,
`-w`) but becomes a package entry point rather than a `uv run` script. Its
git history is imported into this repo, and `walkerh/ftree` is archived with
a README pointing here.

## First milestones

0. Port `ftree` into the package: `rules.py`, `scan.py`, `tree_cli.py`,
   entry points, tests, history import.
1. Server with token/cookie auth, Host check, `/api/list`, `/api/raw`, path
   confinement, and tests for each.
2. List view with WASD/arrow navigation, breadcrumbs, URL hash routing.
3. Source code and Markdown viewers.
4. TSV table viewer.
5. Column view, then tree view, and view switching.
6. Configurable keymap and the `?` help overlay.
7. Later: interactive Textual TUI sharing `scan.py`, `rules.py`, and
   `lang.py`, with the same keymap.

## Open questions

None currently.
