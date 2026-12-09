# CLAUDE.md

## Overview

`fsbrowse` is one package with two commands:

- `fsb`: a read-only, loopback-only web file browser. One long-running
  server per user and host serves `$HOME`; `fsb [PATH]` opens a tab on it
  with the token in the URL and the path in the hash. `cli.py` has the
  subcommands (`start`, `serve`, `status`, `stop`, `url`, `write-keys`;
  a first argument that is not one of them means `open`), `daemon.py` the
  config file, the private state file holding the token (per host), and
  verification (`/api/hello`: an HMAC proving the token, checked before
  the token is sent anywhere), and `server.py` the HTTP server. The front end in
  `static/` has the list view, routing, and the filter (`app.js`), the column and tree
  views (`columns.js`, `tree.js`) and the preview pane they share, which
  hosts the viewer (`preview.js`), the key help
  dialog (`help.js`, built from the keymap), the source, Markdown,
  table (TSV/CSV, Tabulator loaded on first use), image, and metadata
  viewers (`viewer.js`), a "Page" link that opens
  HTML files in their own sandboxed tab via `/site/`, and preferences in cookies
  (`prefs.js`, which also sets the theme before first paint).
- `ftree`: a terminal directory tree, migrated from `walkerh/ftree`
  (`tree_cli.py`).

The design is in `docs/SPEC.md`; the milestone checklist is `plan.md`.
Both commands must share one set of hide/stub rules (`rules.py`), so they
agree by construction. `scan.py` builds directory entries (from `lstat`,
never following symlinks) with a `hidden` reason and a `collapsed` (stub)
flag; `ftree` omits `hidden == "rule"` entries and shows dot-files.
`lang.py` maps names, extensions, and shebangs to highlight.js ids and
sniffs binaries; `gitignore.py` asks `git check-ignore` per directory.
`keymap.py` holds the default keys and merges the optional
`~/.config/fsb/keys.toml` over them; the front end gets the result from
`/api/config` and has no keymap of its own. A new action needs an entry in
`DEFAULT_KEYS`, a handler in `app.js`, and a line in `help.js`'s
`ACTION_HELP` (`tests/test_keymap.py` checks all three).

When changing the rules, update the tables in `README.md` to match.

## Security rules are deliberate

The "Security model" and "Untrusted file content" sections of
`docs/SPEC.md` are requirements, not suggestions. Do not loosen them to
simplify code: the hostname-only Host check, the per-port cookie name,
`CSP: sandbox` and `text/plain` for active types on `/api/raw`,
markdown-it `html: false`, the strict app CSP, the `/site/`
capability, sandbox, and own-origin-only CSP, path confinement, refusing
`/proc`, `/sys`, and `/dev`, opening regular files only, and running git with `core.fsmonitor=false` and no
inherited `GIT_*` variables (repos under the root are untrusted), and on
the client side the `0600` state file in a `0700` directory and verifying
the server (`daemon.check`) before `open`, `url`, or `stop` acts on it.
Each needs a test that fails if the protection is removed;
`tests/test_server.py`, `tests/test_daemon.py`, and `tests/test_cli.py`
hold them. `scripts/mutation_check.py` removes each protection in turn and
confirms a test fails; run it after changing security code, and when adding
or changing a protection, add or update its mutation there.

## Development

```bash
uv sync
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
uv run pytest
uv run ruff check
scripts/mutation_check.py   # slow (~1 min): every protection is tested
```

Run `uv lock` whenever `pyproject.toml` changes and commit `uv.lock` with
it.

## Conventions

- Top-down function ordering: entry points first, helpers later.
- Front end: plain JS and CSS, no build step. Third-party libraries are
  vendored under `src/fsbrowse/static/vendor/` at pinned versions with
  their licenses; nothing is fetched at install or run time. Change them
  only through `scripts/vendor.py` (see its docstring to bump a version);
  `tests/test_vendor.py` checks the files against `SHA256SUMS`, and
  pre-commit leaves that directory alone.
- macOS and Linux only.
