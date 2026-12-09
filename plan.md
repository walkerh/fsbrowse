# Plan

Milestones from [docs/SPEC.md](docs/SPEC.md). Delete this file when all
milestones are done; move lasting rationale into `docs/DESIGN.md`.

Sections 0 to 6 and Copy path make up the MVP, released as 0.1.0. The
unchecked items in sections 7 to 9 are post-MVP.

## 0. Port ftree into the package

- [x] Seed repo from `walkerh/ftree` history
- [x] Scaffold: README, LICENSE, pyproject, pre-commit, gitlint, CLAUDE.md
- [x] `rules.py`: hide and stub rules from ftree, plus `node_modules` stub
- [x] `scan.py`: directory listing entries (stat, hidden reason, collapsed,
      symlink target and `outside_root`, exec bit)
- [x] `tree_cli.py`: `ftree` entry point with unchanged behaviour (stdin
      mode, pager, `-I`, `-u`, `-d`, `-w`, `-n`)
- [x] `[project.scripts]` entry for `ftree`
- [x] Tests for rules, scan, and ftree output; `--run-integration` conftest
- [x] Remove the root `ftree` script; fold `docs/ftree.md` into README
- [x] Archive `walkerh/ftree` with a README pointing here; tag
      `ftree-final` marks its last standalone commit

## 1. Server

- [x] CLI: `fsb [PATH] [--port N] [--no-browser]`, URL and tunnel hint;
      `[project.scripts]` entry for `fsb`
- [x] Token, cookie swap (`fsb_PORT`), redirect stripping the token
- [x] Host check (hostname only), 405 for non-GET/HEAD
- [x] Security headers and app CSP
- [x] `/api/list` with `hidden` reasons, `.gitignore` via `git check-ignore`
- [x] `lang.py`: shebang and extension detection, with unit tests
- [x] `/api/raw` with `max_bytes`, untrusted-content rules; `/api/stat`
      with binary sniffing
- [x] Path confinement and symlink handling
- [x] Tests for each of the above; every protection mutation-checked
- [x] Placeholder page so the token flow can be tried by hand

## 2. List view

- [x] SPA shell, theme (light/dark/system), breadcrumbs, `#/path` routing;
      encode each path segment with `encodeURIComponent` in hashes and API
      URLs, so names containing `%`, `#`, or `?` round-trip
- [x] List view, natural sort, folders first, show-hidden toggle, count of
      hidden entries (a gitignored directory may show nothing otherwise)
- [x] Keyboard navigation (positional and mnemonic bindings), `r` reload
- [x] Type column: Name | Type | Size | Modified, front-end only (every
      field needed is already in the entry). Short kinds: "Folder" for
      directories; for files a label map over `lang` ("Python", "Shell",
      "Markdown", "JSON", ...), else the uppercased extension ("TSV",
      "PDF", "TOML"), else "File". The `xml` and `ini` ids defer to the
      extension, since they also cover `.html`, `.svg`, `.toml`. Kind only, no trait suffixes:
      executable and stub keep their row styles, and a symlink shows its
      target's kind (Name already shows `→ target`); a broken or blocked
      link is "Link", and a pipe, socket, or device is "Other". Not
      "binary": that needs a sniff per file, which only `/api/stat` does.
      Sortable by type then name, still folders-first. The column and tree
      views reuse the same kind function
- [x] Filter (`/`): substring of the name in the list view's folder, the
      column view's selected column, and the tree's open folders; Esc
      clears it, and it clears itself when its scope changes

## 3. Source and Markdown viewers

- [x] Vendor script with pinned versions and checksums
- [x] highlight.js viewer: line numbers, soft-wrap toggle
- [x] markdown-it viewer: GFM, `html: false`, link rules, source toggle
- [x] Truncation notice and load-all; images; metadata panel

## 4. TSV table viewer

- [x] Tabulator viewer: sort, per-column and global filters, header detection

## 5. Column and tree views

- [x] Column view with preview pane (a View menu for now; the keys come
      with view switching)
- [x] Tree view, lazy loading, stubs never auto-expanded (with the
      column view's preview pane, now shared in `preview.js`)
- [x] View switching (1/2/3 and the View menu; no modifier variant, since
      Ctrl, Cmd, and Alt plus a digit switch desktops or tabs)

## 6. Keymap and help

- [x] Keymap config object (`keymap.py`, served in `/api/config`); optional
      `~/.config/fsb/keys.toml` overriding it per action, and
      `fsb --write-keys [--force]` to write one with the defaults
      commented out
- [x] `?` overlay showing keys as labelled on the user's layout (also a
      header button; Esc, Q, or `?` closes it)

## 7. More viewers

Each loosens something in the SPEC's "Untrusted file content" section, so
settle the design (and update the SPEC, tests, and mutation check) before
coding.

- [x] HTML: a "Page" link opens the file in its own tab under `/site/CAP/`
      (whole-root capability in the path, `sandbox` with no scripts, loads
      only from this server). See the SPEC's "Pages in their own tab"
- [ ] SVG: both code and image, so an Image/Source toggle like Markdown's.
      An SVG loaded through `<img>` runs no script and fetches nothing, so
      the risk is only a direct visit to `/api/raw`. Candidate: serve
      `image/svg+xml` only when `Sec-Fetch-Dest: image`, otherwise keep
      `text/plain`; the `sandbox` CSP stays either way.
- [ ] PDF: open in a separate tab with the browser's own viewer (not
      embedded: the app CSP has `frame-src 'none'` and `object-src 'none'`).
      Check whether that viewer runs under `CSP: sandbox` on `/api/raw`; if
      not, decide how narrow an exemption for `application/pdf` can be
- [ ] Mermaid: fenced ` ```mermaid ` blocks in Markdown, and `.mmd` files
      (with a source toggle). mermaid.js is large, and its SVG output relies
      on inline `<style>`, which the app CSP blocks. Candidate: render with
      `securityLevel: "strict"` and show the SVG through `<img>` from a
      `blob:` URL (adds `blob:` to `img-src`); check whether it needs
      `unsafe-eval`
- [x] Copy path: a button (and the `c` key) that copies an absolute path
      with `navigator.clipboard` (available: loopback is a secure context).
      In the viewer it copies the file's path; in a directory view, the
      selected entry's path, or the current directory's when nothing is
      selected (a button by the breadcrumbs). Directories copy without a
      trailing slash. Shown always, local or remote: pasted into Chrome it
      opens a local file with the browser's own handling, so pages that
      need JavaScript (e.g. Sphinx search, which `/site/` cannot run) work;
      on a cluster it is a path to paste into an SSH session. The API was
      root-relative, so this exposes the root's absolute path to the
      front end for the first time: settled as `root` in the new `/api/config`
      (which also carries the keymap that `/api/keys` did).
      A lexical path (root joined with the browsed path), not the resolved
      one, so symlinked directories copy as browsed

## 8. Long-running server

One server per user and host, rooted at `$HOME`; `fsb [PATH]` opens tabs
on it. See the SPEC's "Launch and CLI". A breaking CLI change, released as
0.2.0.

- [x] Split the CLI: `cli.py` (entry point, argparse subparsers, `--help`
      on each), `daemon.py` (state, config, verification, start/stop),
      `server.py` keeps the HTTP server; `[project.scripts]` points at
      `cli.py`. `--write-keys` becomes `fsb write-keys`
- [x] Config file `~/.config/fsb/config.toml` (`port`, `root`); unknown
      keys and bad values are errors; options override it
- [x] `fsb serve`: root `$HOME` by default, fixed port (default 8471),
      clear message when the port is taken; writes the state file
      (`0700` dir, `0600` file, write-then-rename) after binding; removes
      it on SIGTERM/SIGINT/exit only if it names its own pid
- [x] `/api/hello?nonce=N`: HMAC of the token, no session, Host check
- [x] Verification in the client: pid alive, then the HMAC; a live pid
      with a wrong answer is reported and the token never sent
- [x] `fsb start` (idempotent; spawn `serve` detached, log file, wait for
      verification, show the log tail on failure), `fsb status`,
      `fsb stop` (verify before signalling)
- [x] `fsb [PATH]` and `fsb url [PATH]`: path to root-relative hash
      (lexical, then resolved), files open in the viewer, error outside
      the root or with no server; `--no-browser` and the no-display rule
      print the URL and the SSH hint
- [x] Session cookie gets `Max-Age=34560000`; the 403 text says to run
      `fsb`
- [x] Smoke test: the hash survives the token redirect in Chromium
- [x] Tests: state-file modes, stale and foreign state files, hostname in
      the state file name, the HMAC endpoint, path-to-hash cases, CLI
      dispatch (`fsb ./start`); spawn tests marked integration
- [x] Mutations in `scripts/mutation_check.py`: client skips the HMAC
      check; state file written with default permissions; `/api/hello`
      returns the token or requires no Host check
- [x] README and CLAUDE.md updated for the new workflow

## 9. Later

- [ ] Textual TUI sharing `scan.py`, `rules.py`, `lang.py`
- [ ] Playwright smoke tests. Include a TSV whose header and cells hold
      markup with an `onerror` handler, asserting it shows as text and runs
      nothing (the text-node formatters are untested until then)
- [ ] Rewrite `docs/SPEC.md` as `docs/DESIGN.md`
