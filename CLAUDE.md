# CLAUDE.md

## Overview

`fsbrowse` is one package with two commands:

- `fsb`: a read-only, loopback-only web file browser (Jupyter-style token
  launch). Under construction.
- `ftree`: a terminal directory tree, migrated from `walkerh/ftree`. Until
  milestone 0 finishes, it still lives at the repo root as a standalone
  `uv run` script.

The design is in `docs/SPEC.md`; the milestone checklist is `plan.md`.
Both commands must share one set of hide/stub rules (`rules.py`), so they
agree by construction.

## Security rules are deliberate

The "Security model" and "Untrusted file content" sections of
`docs/SPEC.md` are requirements, not suggestions. Do not loosen them to
simplify code: the hostname-only Host check, the per-port cookie name,
`CSP: sandbox` and `text/plain` for active types on `/api/raw`,
markdown-it `html: false`, the strict app CSP, and path confinement. Each
needs a test that fails if the protection is removed.

## Development

```bash
uv sync
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
uv run pytest
uv run ruff check
```

Run `uv lock` whenever `pyproject.toml` changes and commit `uv.lock` with
it.

## Conventions

- Top-down function ordering: entry points first, helpers later.
- Front end: plain JS and CSS, no build step. Third-party libraries are
  vendored under `src/fsbrowse/static/vendor/` at pinned versions with
  their licenses; nothing is fetched at install or run time.
- macOS and Linux only.
