"""Directory scanning shared by `ftree` and `fsb`."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from fsbrowse import rules


@dataclass(frozen=True)
class Entry:
    """One directory entry, from `lstat` (symlinks are not followed)."""

    path: Path
    st: os.stat_result
    hidden: str | None  # None, "rule", or "dot"
    collapsed: bool  # a stub: shown but not recursed into
    symlink_target: str | None = None
    outside_root: bool = False

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def type(self) -> str:
        if stat.S_ISLNK(self.st.st_mode):
            return "symlink"
        if stat.S_ISDIR(self.st.st_mode):
            return "dir"
        return "file"

    @property
    def size(self) -> int:
        return self.st.st_size

    @property
    def mtime(self) -> float:
        return self.st.st_mtime

    @property
    def ext(self) -> str:
        return self.path.suffix.lower()

    @property
    def exec(self) -> bool:
        return self.type == "file" and bool(self.st.st_mode & 0o111)


# Public API


def list_dir(path: Path, root: Path | None = None, extra_globs=()) -> list[Entry]:
    """List `path`, sorted case-insensitively by name.

    Entries that vanish or cannot be stat'ed are skipped. An unreadable
    directory yields an empty list. When `root` is given, symlinks are
    checked for pointing outside it.
    """
    try:
        children = sorted(path.iterdir(), key=lambda p: p.name.lower())
    except PermissionError:
        return []
    entries = []
    for child in children:
        entry = make_entry(child, root, extra_globs)
        if entry is not None:
            entries.append(entry)
    return entries


def make_entry(path: Path, root: Path | None = None, extra_globs=()) -> Entry | None:
    """Build an Entry for `path`, or None if it cannot be stat'ed."""
    try:
        st = path.lstat()
    except OSError:
        return None
    target = None
    outside = False
    if stat.S_ISLNK(st.st_mode):
        target = _readlink(path)
        if root is not None:
            outside = not _resolves_inside(path, root)
    return Entry(
        path=path,
        st=st,
        hidden=hidden_reason(path, st, extra_globs),
        collapsed=rules.is_stub(path, st),
        symlink_target=target,
        outside_root=outside,
    )


def hidden_reason(path: Path, st: os.stat_result, extra_globs=()) -> str | None:
    """Why an entry is hidden by default, or None. Rules beat dot-files."""
    if rules.is_rule_hidden(path, st, extra_globs):
        return "rule"
    if path.name.startswith("."):
        return "dot"
    return None


# Helpers


def _readlink(path: Path) -> str | None:
    try:
        return os.readlink(path)
    except OSError:
        return None


def _resolves_inside(path: Path, root: Path) -> bool:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return False
    return resolved.is_relative_to(root.resolve())
