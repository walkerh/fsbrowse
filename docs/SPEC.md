# Local File Browser: Spec

A personal, read-only file system browser served from localhost. One
long-running server per user and host serves the home directory; `fsb` in
any directory opens a browser tab there, and you browse with good viewers
and keyboard navigation, up to the root and back down.

Project, repo, and PyPI package: `fsbrowse` (`fsb` on PyPI is taken).
Commands: `fsb` (web browser) and `ftree` (terminal tree, migrated from
`walkerh/ftree`). Install with `uv tool install fsbrowse`.

## Goals

- Start one server and leave it running; open a tab on the current
  directory (or a given path) in the default browser, as often as wanted,
  with no new process each time.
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
fsb [open] [PATH] [--no-browser]       open PATH (default .) in the browser
fsb url [PATH]                         print PATH's URL, with the token
fsb start [--root DIR] [--port N]      start the server in the background
fsb serve [--root DIR] [--port N]      run the server in the foreground
fsb status                             report whether the server is running
fsb stop                               stop the server
fsb write-keys [--force]               write the keymap file
```

Every command and subcommand has its own `--help` (argparse
subparsers). A first argument that names a subcommand is the subcommand,
and any other means `open`; `fsb ./start` opens a directory called
`start`. Running `fsb` once per
directory used to start a server each time; that behaviour is gone, not
kept as an option.

### The server

- One server per user per host. It serves the **root**: `$HOME`, unless
  `--root` or `root` in the config file names another directory (`/` is
  allowed). Nothing outside the root is ever served. The root may not be
  inside `/proc`, `/sys`, or `/dev`.
- The port is fixed: `--port`, else `port` in the config file, else the
  default, 8471 (arbitrary; chosen to avoid common development ports such
  as Jupyter's 8888). A fixed port keeps bookmarks working; the token, not
  the port, is the protection. If the port is taken, `start` fails with a
  message naming it and the config key, rather than picking another.
- `start` is idempotent: if a verified server (see "State file") is
  already running, it says so, with its root and port, and exits 0. Else
  it removes any stale state file, spawns `fsb serve` with the same
  options in a new session (`start_new_session`, stdin from `/dev/null`,
  stdout and stderr to the log file), and waits until the server
  answers verification, or fails after a few seconds and shows the end of
  the log.
- `serve` runs in the foreground (for `start`, for debugging, and for a
  launchd or systemd unit). It writes the state file after binding and
  removes it on SIGTERM, SIGINT, or exit, if the file still names its own
  pid. The bind is the lock: of two servers started at once, the second
  fails to bind and writes nothing.
- `status` reports running (root, port, pid, start time), not running, or
  a stale state file (which it removes). Exit status 0, 1, and 1.
- `stop` verifies the server, sends SIGTERM to its pid, and waits for the
  state file to go. Verifying first means a recycled pid is never
  signalled.
- The keymap and config file are read when the server starts; changes
  take effect on restart. A keymap or config file that cannot be used (bad
  TOML, unknown key or action, a key bound twice) stops `start` and
  `serve` with a message naming the problem, rather than silently falling
  back.
- Stdout is line-buffered so log lines appear at once.
- Python, packaged with `uv`, runnable as `uv tool install fsbrowse` /
  `uvx --from fsbrowse fsb`. Top-down function ordering (main first).

### Opening a tab

- `fsb [PATH]` reads the state file and verifies the server. If none is
  running, it prints `fsb: no server running; start one with: fsb start`
  to stderr and exits 1. It never starts one itself.
- `PATH` (default `.`) may be a directory or a file. It is made absolute
  lexically and expressed relative to the server's root; if that fails
  (e.g. the shell's `$PWD` goes through a symlink), the resolved path is
  tried against the resolved root. A path outside the root, or missing,
  is an error naming the root.
- The URL is `http://127.0.0.1:PORT/?token=TOKEN#/REL`, with each segment
  of `REL` encoded as the front end's hashes are. The hash never reaches
  the server, and the browser keeps it across the token redirect, so the
  tab opens at `REL` with the root still above it. A file opens in its
  viewer.
- `fsb` opens the URL with `webbrowser`, so the current default browser is
  used and gets its own session cookie. With `--no-browser`, or on Linux
  with no `DISPLAY` or `WAYLAND_DISPLAY` (a text browser would take over
  the terminal), it prints the URL and an SSH tunnelling hint
  (`ssh -L PORT:localhost:PORT HOST`) instead. `fsb url` prints the URL
  only, for scripts.

### State file and config file

- State: `$XDG_STATE_HOME/fsb/server-HOSTNAME.json` (default
  `~/.local/state/fsb/`), holding `pid`, `port`, `root`, `token`, and
  `started`. The hostname is in the name because a home directory on a
  cluster is shared by many login nodes, each of which can run its own
  server; `fsb` reads only its own host's file. The directory is created
  `0700` and the file written `0600` (created with that mode, then renamed
  into place, never widened afterwards). The log is `server-HOSTNAME.log`
  beside it, truncated by each `start`.
- Holding the token on disk is acceptable: whoever can read the file can
  already read the files the server serves.
- Config: `$XDG_CONFIG_HOME/fsb/config.toml` (default
  `~/.config/fsb/config.toml`), optional, with `port` (integer) and `root`
  (path, `~` expanded). Command-line options override it. Unknown keys are
  an error.

### Verification

Before `fsb`, `start`, `status`, or `stop` trusts the state file, or sends
the token anywhere, it checks the server:

1. The pid is alive (`os.kill(pid, 0)`). If not, the state file is stale.
2. `GET /api/hello?nonce=N`, with a fresh random nonce, answers with
   `HMAC-SHA256(token, "fsb-hello:" + N)` in hex. The endpoint needs the
   Host check but no session, and reveals nothing about the token.

If the pid is alive but the answer is missing or wrong, something else
holds the port (on a shared host, possibly another user's process waiting
for a token): report that and never open the URL. Without this check, a
process that bound the port while the server was down would receive the
token from the next `fsb`.

## Security model (Jupyter-style)

- Bind to `127.0.0.1` only. Never `0.0.0.0`.
- At startup generate a token with `secrets.token_urlsafe(32)`. It lasts
  for the server's lifetime and is stored only in the state file (see
  "State file and config file").
- Launch URL: `http://127.0.0.1:PORT/?token=TOKEN#/REL`.
- First request with a valid token: set a session cookie named `fsb_PORT`
  for the server's port (`HttpOnly`, `SameSite=Strict`, `Path=/`, and a
  `Max-Age` of 400 days, the most browsers honour, so it survives quitting
  the browser). Cookies are not port-scoped, so the port in the name keeps
  servers on different ports (other hosts tunnelled in) from overwriting
  each other. Then redirect to the same URL with the token stripped, so it
  drops out of the address bar and history.
- In practice the session lasts until the server restarts: one `fsb` per
  browser after a restart, and every bookmark in that browser works again.
- Every request (pages, API, raw files) requires the cookie or the token,
  except `/api/hello` (see "Verification") and `/site/` URLs, which carry
  their own capability (see "Pages in their own tab"). Otherwise 403, whose
  text says to run `fsb` to sign in (a stale bookmark after a restart is
  the usual cause). Compare with `secrets.compare_digest`.
- Check that the `Host` header's hostname is `localhost`, `127.0.0.1`, or
  `[::1]` (defends against DNS rebinding). Ignore the port: through an SSH
  tunnel the browser sends the local forwarded port, not the server's.
- The session secret lives only in memory; a restart invalidates old
  sessions.
- Exposure: a server rooted at `$HOME` and running all day exposes more
  than one rooted at a project for an afternoon (`~/.ssh` among it, read
  only, behind the token). This is the same as running a server on `~`
  continuously; every other protection here is unchanged. `--root` narrows
  it when wanted.
- Response headers: a tight `Content-Security-Policy`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
  `X-Frame-Options: DENY`, `Cross-Origin-Resource-Policy: same-origin`, on
  every response including errors.
- Request logging is off: request lines can carry the token.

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
  So is every other `text/*` type.
- SVG is not displayed as an image. Show it as source. Revisit only if there
  is a safe way to render it.
- HTML files (`.html`, `.htm`, `.xhtml`) show as source, with a "Page" link
  that opens them rendered in their own tab (e.g. a Sphinx docs tree). See
  "Pages in their own tab" below.
- Downloads use `Content-Disposition: attachment`.
- Markdown is rendered with markdown-it `html: false`, so raw HTML in a
  Markdown file shows as text. Link URLs are limited to relative paths,
  `http:`, `https:`, and `mailto:`. No `javascript:` or `data:` URLs.
- The app CSP allows scripts and styles only from `/static/`
  (`default-src 'self'`, no `unsafe-inline`, no `unsafe-eval`).
- Repositories under the root are untrusted too. Git reads each repo's own
  `.git/config`, and settings there can make git run commands (e.g.
  `core.fsmonitor`). Any git invocation must override such settings on the
  command line and drop inherited `GIT_*` variables, with a test that plants
  a hostile config and asserts nothing runs.
- Only regular files are opened. Pipes, sockets, and devices are listed as
  `other` and never read (opening a pipe would block).
- `/proc`, `/sys`, and `/dev` are never opened or listed, even when the root
  contains them (e.g. `fsb start --root /`) or a symlink inside the root
  points there; such entries are listed with `blocked: true` and requests
  get 403. The server refuses to start with a root inside them. Their entries are not real files
  (sizes of 0, endless or side-effecting reads), and `/proc` exposes the
  environment and command lines of the user's processes, fsb's included.
- Viewers insert file content as text (`textContent`), never as HTML,
  except for output from markdown-it and the highlighter, which escape
  their input.

### Pages in their own tab

An HTML page needs path-style URLs so its relative links, stylesheets, and
images resolve, and it must stay out of the app's origin. `/api/page?path=REL`
(session required) redirects to `/site/CAP/REL`, which serves the tree
under these rules:

- `CAP` is a third per-server secret (`secrets.token_urlsafe(32)`, distinct
  from the token and session), compared with `secrets.compare_digest`. It
  grants read access to the whole root, in place of the cookie: the sandbox
  gives the page an opaque origin, so the browser sends its subresource
  requests and link clicks without the `SameSite=Strict` cookie. It lives in
  memory only, so URLs left in history die with the server.
- Host check, path confinement, the pseudo-filesystem refusal, and regular
  files only apply as everywhere else. A directory redirects to a trailing
  slash and serves its `index.html`.
- CSP: `sandbox` (no `allow-scripts`, so nothing runs, and no form submits),
  `default-src 'none'`, and styles (inline allowed), images (`data:`
  allowed), fonts, and media only from this server, named as
  `http://HOSTNAME:PORT` from the validated Host header (a non-numeric port
  is replaced by the server's). No remote loads, so no tracking pixels.
  `base-uri 'none'`, `form-action 'none'`, `frame-ancestors 'none'`.
- `text/html`, `application/xhtml+xml`, `text/css`, and `image/svg+xml` are
  served as themselves; everything else, scripts included, as `/api/raw`
  would serve it.
- `Cross-Origin-Resource-Policy: cross-origin` on `/site/` responses only
  (the page's opaque origin is cross-origin to everything); other headers as
  for every response.
- Pages that need JavaScript (search boxes, widgets) do not work. That is
  the price of never running file content.

## Server API

Keep the server thin. It lists and serves; all rendering happens in the browser.

| Endpoint | Returns |
| --- | --- |
| `GET /` | The single-page app |
| `GET /api/list?path=REL` | JSON: `{"path": REL, "entries": [ENTRY, ...]}` |
| `GET /api/stat?path=REL` | JSON: one ENTRY plus `binary` |
| `GET /api/raw?path=REL[&max_bytes=N][&download=1]` | File bytes |
| `GET /api/page?path=REL` | 302 to the file's `/site/` URL |
| `GET /api/hello?nonce=N` | Hex HMAC proving the token (see "Verification"); no session needed |
| `GET /api/config` | JSON: `{"root": ABS, "keys": [{"key" or "code": K, "action": A}, ...]}` |
| `GET /site/CAP/REL` | A file rendered as a page (see "Pages in their own tab") |
| `GET /static/...` | App JS/CSS and vendored libraries |

Errors are plain text: 400 (bad parameter, wrong kind of path), 403 (no
session, bad Host, outside the root), 404 (missing), 405 (method).

ENTRY fields: `name`, `type` (`dir`, `file`, `symlink`, or `other` for
pipes, sockets, and devices, which are never opened; from `lstat`),
`size`, `mtime` (epoch seconds), `ext` (lowercased, with dot), `hidden`
(null, or the reason: `rule`, `gitignore`, `dot`, in that precedence),
`collapsed` (a stub per the shared rules: shown but not recursed into),
`exec` (executable bit, files only), `lang` (highlight.js id from name,
extension, or shebang; see below), `outside_root`, `blocked` (cannot be
opened: outside the root or in a system pseudo-filesystem), `target`
(symlink text), `target_type` (`dir`, `file`, or null for broken and blocked
links, which are never inspected). For a symlink to a file, `lang` comes from
the target.

`/api/config` is fetched once at startup. `root` is the root's absolute
path as configured (made absolute and normalized lexically, symlinks not
resolved), so a copied path reads as browsed; it is the only absolute path
the API exposes, and every other path stays root-relative. `keys` is the
keymap (see "Keyboard").

`/api/stat` returns the same ENTRY `/api/list` would, including the
gitignore reason. Paths are normalized lexically (`docs/..` is the root)
before confinement.

The server returns every entry with its `hidden` reason; the show-hidden
toggle filters in the browser. Children of a gitignored directory are
themselves gitignored, so a directory reached with show-hidden off may list
nothing visible; the view says how many entries are hidden.

- Large files: `/api/raw` caps the body at `max_bytes` (default 2 MiB;
  `0` means no cap; `download=1` is never capped). Headers `X-Fsb-Size`
  (full size) and `X-Fsb-Truncated` (`1`/`0`) let viewers show a "file
  truncated, load all?" notice.
- Binary detection (`/api/stat`): a NUL byte, or over 30% control bytes, in
  the first 8 KiB; binaries get a metadata panel instead of a viewer.
- `/api/raw` serves images with their own type (shown via `<img>`), every
  `text/*` and active type as `text/plain; charset=utf-8`, and any other
  file that does not sniff as binary (`LICENSE`, `.toml`, `.lock`, `.json`)
  as plain text too, since browsers download rather than show
  `application/octet-stream`. Remaining binaries keep their guessed type,
  or `application/octet-stream` if unknown.
- Vendor all front-end libraries locally so it works offline and the CSP can
  stay strict (no CDNs).

## Directory views

All three use the same `/api/list` data; switching is purely front-end.
The view is a preference (`fsb_pref_view` cookie), not part of the URL, so
a link opens in the reader's own view.

1. **List view**: one directory, rows with name, type, size, modified date;
   sortable columns. Type is a short kind ("Folder", "Python", "Markdown",
   "PDF", "File"): from `lang`, else the extension; a symlink shows its
   target's kind. `#/dir` lists the directory; `#/dir/file` opens the
   file's viewer full-page.
2. **Column view** (Miller columns, like Finder): one column per directory
   from the root down to the selection, then the selected folder's
   contents or, for a file, a preview pane holding the file viewer. The
   hash names the selected entry. Moving up and down replaces the history
   entry; moving between columns adds one, so back and forward step
   through folders rather than every row passed. Columns show names only,
   folders first, then by name; the selected entry stays shown even when
   hidden. Enter, D, or → on a file moves the keys into the preview, where
   they scroll as in the viewer; A, ←, Backspace, or Esc return to the
   columns. Only the deepest columns that fit are shown (the selection's,
   and a selected folder's own, always), leaving the preview 60% of the
   width; the breadcrumbs show the whole path. `f` (or the preview's Full
   button) toggles maximize: while the preview has the keys it fills the
   view, and the setting stays on (an `fsb_pref_maximize` cookie) as you
   move between files. The preview loads a moment after the selection settles, so
   holding a key down does not fetch every file passed. Listings are
   reused while the selection moves up and down; any other navigation, or
   `r`, fetches them again.
3. **Tree view**: expandable outline from the root, folders load lazily,
   beside the same preview pane as the column view (same keys into and
   out of it, same `f`). The hash names the selected entry, and the
   folders holding it open on load; nothing else opens by itself, so a
   stub opens only when asked. W/S move by rows and replace the history
   entry; D on a closed folder opens it, on an open one steps to its first
   entry; A on an open folder closes it, otherwise selects the folder
   holding the selection. Stepping between levels adds a history entry;
   opening and closing folders does not. Closing a folder keeps its open
   subfolders for when it reopens. The tree keeps 40% of the width.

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
  or if `git` is missing. Git runs with `-c core.fsmonitor=false` and
  without inherited `GIT_*` variables (see "Untrusted file content").
- Folders first, then files, by name (natural sort).
- The current path is reflected in the URL (`#/path/to/dir`) so back/forward
  and bookmarks work.
- Breadcrumb bar at the top.
- **Copy path** (`c`, or the Copy button by the breadcrumbs) puts an
  absolute path on the clipboard with `navigator.clipboard` (loopback,
  even through an SSH tunnel, is a secure context). It copies what is
  selected: in the list view the selected entry, or the directory itself
  when empty; in the viewer, column, and tree views, the entry the hash
  names. The path is `root` from `/api/config` joined with the browsed
  segments, as typed rather than resolved, with no trailing slash and no
  shell quoting, so it pastes into Chrome's address bar (opening a local
  file with the browser's own handling, scripts included) or into an SSH
  session. A brief status line shows what was copied.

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
  in the browser's viewer. Remote images are not loaded (the app CSP allows
  only `'self'`, so no tracking pixels); they become links instead.
- **TSV (and CSV)**: interactive table built on Tabulator, with column sort
  (numbers numerically, else natural order) and per-column filter plus a
  global filter. `.tsv` and `.tab` split on tabs with no quoting; `.csv`
  follows RFC 4180. The first row is taken as a header if its values are
  non-empty, non-numeric, and distinct, and none recurs below in its own
  column; a Header button overrides that, and Source shows the text.
  Tabulator inserts cell values and column titles as HTML by default, so
  every column has formatters that return text nodes, and features that
  render HTML (tooltips, header menus) stay off. Its script loads on first
  use.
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
| 1 / 2 / 3 | | List / column / tree view |
| `/` | | Filter by name (the header's filter box) |
| `.` | | Toggle show-hidden (dot, rule-hidden, gitignored) |
| `r` | | Reload the current view from disk |
| `f` | | Maximize the column view's preview (toggle) |
| `c` | | Copy the selection's absolute path |
| `?` | | Show key help overlay (also a `?` button); Esc, Q, or a help key closes it |

- Plain number and letter keys are ignored while a text input (the filter
  box, the TSV filters) has focus; Esc leaves the input first. The view
  keys take no modifier: Ctrl, Cmd, and Alt plus a digit already switch
  desktops (a common macOS setting for Ctrl) or browser tabs (Cmd on macOS,
  Ctrl and Alt on Linux).
- The filter box matches a case-insensitive substring of the name, live,
  after the show-hidden toggle. Its scope is the listed folder (list
  view), the selection's column (column view), or every open folder (tree
  view, where a folder stays while a row inside it shows). It clears
  itself when its scope changes (opening another folder, moving to another
  column), but not on opening a file and coming back. If the selection
  stops matching, the first match is selected; with no match, the
  selection stays shown, as a hidden selection does. In the box, ↑/↓ move
  the selection, Enter returns the keys to the listing with the filter
  kept, Esc clears it and returns them, and `/` selects the text (no name
  holds a `/`). In a listing, Esc clears an active filter. Hidden while a
  file is shown full-page.
- Inside a viewer (or the column view's focused preview), W/S and arrows
  scroll; A or Esc returns to the listing (or the columns).
- Sane defaults: the keymap above lives in one config object
  (`keymap.py`), and a missing user file means exactly those bindings. The
  optional `$XDG_CONFIG_HOME/fsb/keys.toml` (default
  `~/.config/fsb/keys.toml`) maps action names to a key or a list of keys;
  each action it names replaces that action's defaults, every other action
  keeps them, and `[]` unbinds. One character is a mnemonic key
  (`KeyboardEvent.key`); a longer name is positional (`KeyboardEvent.code`).
  Esc stays bound to close and cannot be bound elsewhere. The server merges
  and checks the file at startup and serves the result in `/api/config`;
  the front end has no keymap of its own.

## Suggested stack

- Server: Python 3.12+, standard library `http.server` (`ThreadingHTTPServer`)
  is enough; a small framework like Starlette is fine if preferred.
- Front end: plain JS and CSS, no build step. Vendored highlight.js,
  markdown-it, Tabulator: pinned release files committed under `static/vendor/`
  with their licenses, fetched by `scripts/vendor.py`, which pins each npm
  tarball by its registry integrity hash and records `SHA256SUMS` that the
  tests check. Nothing is downloaded at install or run time.
- Theme: light, dark, or system (default), chosen in the UI and remembered in
  an `fsb_pref_theme` cookie (other preferences use the same prefix). Not
  `localStorage`: that is per origin, and a server on another port (another
  host tunnelled in, or a changed `port`) is a new origin, while cookies
  ignore the port. CSS custom properties with
  `light-dark()`; the highlight.js token colours are defined the same way in
  `app.css` rather than as separate vendored theme files.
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
  lang.py       # shebang/extension detection, binary sniffing
  gitignore.py  # `git check-ignore` per directory
  keymap.py     # default keys, merged with the user's keys.toml
  tree_cli.py   # `ftree` entry point (rich)
  cli.py        # `fsb` entry point: subcommands, opening tabs
  daemon.py     # state file, config file, verification, start/stop
  server.py     # the HTTP server (`fsb serve`)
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
7. More viewers: SVG (image and source), PDF, and Mermaid diagrams, once
   each has a design that keeps file content from running on the app's
   origin.
8. One long-running server per user and host, and `fsb` opening tabs on
   it (see "Launch and CLI").
9. Later: interactive Textual TUI sharing `scan.py`, `rules.py`, and
   `lang.py`, with the same keymap.

## Open questions

None currently.
