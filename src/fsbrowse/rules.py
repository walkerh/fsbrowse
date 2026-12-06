"""Shared rules for hiding entries and stubbing directories.

Both `ftree` and `fsb` use these, so they agree on what to show.

- Hidden: not shown by default (ftree omits them entirely).
- Stub: a directory that is shown but never recursed into automatically.

Patterns are matched with `PurePath.match`, which anchors at the right: a
single-component pattern matches the entry's name, and a pattern such as
`docs/*.md` matches the end of its path.
"""

import os
import stat
from pathlib import PurePath

HIDE_PATTERNS = [
    ".DS_Store",
    "__pycache__",
    "*.egg-info",
    "*.pyc",
    "*.pyo",
    ".*_cache",
    ".cache",
    ".*_checkpoints",
    "*~",
    ".tmp*",
]
STUB_NAMES = [
    ".claude",
    ".local",
    ".venv",
    "node_modules",
    "trash",
    ".trash",
    "_to_delete",
]
STUB_PATTERNS = ["*.git", "*tmp"]


def is_rule_hidden(path: PurePath, st: os.stat_result, extra_globs=()) -> bool:
    """Return True if the shared rules (or extra globs) hide this entry."""
    if any(path.match(p) for p in [*HIDE_PATTERNS, *extra_globs]):
        return True
    return is_icon_file(path.name, st)


def is_stub(path: PurePath, st: os.stat_result) -> bool:
    """Return True if this entry is a directory to show but not recurse into.

    `st` must come from `lstat`, so symlinks are never stubs.
    """
    if not stat.S_ISDIR(st.st_mode):
        return False
    if path.name in STUB_NAMES:
        return True
    return any(path.match(p) for p in STUB_PATTERNS)


def is_icon_file(name: str, st: os.stat_result) -> bool:
    """macOS custom folder icon resource: a zero-byte file named `Icon\\r`."""
    return name.rstrip("\r") == "Icon" and st.st_size == 0
