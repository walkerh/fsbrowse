"""Directory scanning shared by `ftree` and `fsb`."""

import os
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from fsbrowse import rules
from fsbrowse.gitignore import ignored_names


@dataclass(frozen=True)
class Entry:
    """One directory entry, from `lstat` (symlinks are not followed)."""

    path: Path
    st: os.stat_result
    hidden: str | None  # None, "rule", "gitignore", or "dot"
    collapsed: bool  # a stub: shown but not recursed into
    symlink_target: str | None = None
    outside_root: bool = False

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def type(self) -> str:
        """ "file" means a regular file; pipes, sockets, and devices are
        "other" and are never opened."""
        mode = self.st.st_mode
        if stat.S_ISLNK(mode):
            return "symlink"
        if stat.S_ISDIR(mode):
            return "dir"
        if stat.S_ISREG(mode):
            return "file"
        return "other"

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


def list_dir(
    path: Path,
    root: Path | None = None,
    extra_globs=(),
    gitignore: bool = False,
    strict: bool = False,
) -> list[Entry]:
    """List `path`, sorted case-insensitively by name.

    Entries that vanish or cannot be stat'ed are skipped. An unreadable
    directory yields an empty list, or with `strict` raises the OSError.
    When `root` is given, symlinks are checked for pointing outside it.
    With `gitignore`, entries git ignores get the hidden reason "gitignore".
    """
    try:
        children = sorted(path.iterdir(), key=lambda p: p.name.lower())
    except PermissionError:
        if strict:
            raise
        return []
    entries = []
    for child in children:
        entry = make_entry(child, root, extra_globs)
        if entry is not None:
            entries.append(entry)
    if gitignore:
        entries = mark_gitignored(path, entries)
    return entries


def make_entry(path: Path, root: Path | None = None, extra_globs=()) -> Entry | None:
    """Build an Entry for `path`, or None if it cannot be stat'ed.

    The hidden reason covers the rules and dot-files, not gitignore.
    """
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


def mark_gitignored(directory: Path, entries: list[Entry]) -> list[Entry]:
    """Set hidden="gitignore" on entries of `directory` that git ignores.
    Precedence: rule, gitignore, dot."""
    candidates = {e.name: e.type == "dir" for e in entries if e.hidden != "rule"}
    ignored = ignored_names(directory, candidates)
    return [replace(e, hidden="gitignore") if e.name in ignored else e for e in entries]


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
