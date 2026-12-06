# fsbrowse

A personal, read-only file system browser served from localhost, plus
`ftree`, a terminal directory tree. Both share the same rules for which
entries to hide and which directories to show without recursing into.

- `fsb [PATH]`: start a loopback-only web server on `PATH` and open it in
  the browser, Jupyter-style. Works over SSH port forwarding.
- `ftree [PATH]`: print a directory tree with permissions and sizes.

**Status:** under construction. `ftree` works today as a standalone script
(`./ftree`); see [docs/ftree.md](docs/ftree.md). The design is in
[docs/SPEC.md](docs/SPEC.md).

macOS and Linux only. MIT licensed.
