"""Language detection from file name, extension, or shebang.

Language names are highlight.js language ids, so the viewer can use them
directly. `None` means plain text or not a source file.
"""

import re
from pathlib import Path

EXT_LANGS = {
    ".awk": "awk",
    ".bash": "bash",
    ".c": "c",
    ".cc": "cpp",
    ".cfg": "ini",
    ".cjs": "javascript",
    ".cpp": "cpp",
    ".css": "css",
    ".diff": "diff",
    ".go": "go",
    ".h": "c",
    ".hpp": "cpp",
    ".htm": "xml",
    ".html": "xml",
    ".ini": "ini",
    ".java": "java",
    ".js": "javascript",
    ".json": "json",
    ".jsonl": "json",
    ".ksh": "bash",
    ".markdown": "markdown",
    ".md": "markdown",
    ".mjs": "javascript",
    ".patch": "diff",
    ".pl": "perl",
    ".pm": "perl",
    ".py": "python",
    ".pyi": "python",
    ".r": "r",
    ".rb": "ruby",
    ".rs": "rust",
    ".sh": "bash",
    ".sql": "sql",
    ".svg": "xml",
    ".toml": "ini",
    ".ts": "typescript",
    ".xml": "xml",
    ".xsl": "xml",
    ".xslt": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".zsh": "bash",
}
NAME_LANGS = {
    "Dockerfile": "dockerfile",
    "GNUmakefile": "makefile",
    "Makefile": "makefile",
    "makefile": "makefile",
    ".bashrc": "bash",
    ".bash_profile": "bash",
    ".profile": "bash",
    ".zshrc": "bash",
    ".zprofile": "bash",
    ".zshenv": "bash",
}
INTERPRETER_LANGS = {
    "awk": "awk",
    "bash": "bash",
    "dash": "bash",
    "gawk": "awk",
    "ksh": "bash",
    "nawk": "awk",
    "node": "javascript",
    "perl": "perl",
    "Rscript": "r",
    "ruby": "ruby",
    "sh": "bash",
    "zsh": "bash",
}
PYTHON_RE = re.compile(r"python(\d+(\.\d+)*)?")
# env options whose value can be the next word (GNU and BSD env).
ENV_OPTIONS_WITH_VALUE = {"-u", "--unset", "-C", "--chdir", "-P"}
SHEBANG_READ_BYTES = 256
SNIFF_BYTES = 8192
# Bytes that do not occur in text: C0 controls other than tab, newlines,
# form feed, backspace, and escape (used by ANSI colour codes).
_NON_TEXT = bytes(set(range(32)) - {8, 9, 10, 12, 13, 27}) + b"\x7f"


# Public API


def detect(path: Path, is_file: bool = True) -> str | None:
    """Language for `path`: by name, then extension, then shebang."""
    lang = lang_from_name(path.name)
    if lang is not None or not is_file:
        return lang
    return lang_from_shebang(read_first_line(path))


def lang_from_name(name: str) -> str | None:
    if name in NAME_LANGS:
        return NAME_LANGS[name]
    suffix = Path(name).suffix
    return EXT_LANGS.get(suffix.lower()) if suffix else None


def lang_from_shebang(line: str | None) -> str | None:
    """Language for a first line such as `#!/usr/bin/env python3`."""
    if not line or not line.startswith("#!"):
        return None
    words = line[2:].split()
    if not words:
        return None
    program, args = _basename(words[0]), words[1:]
    if program == "env":
        program, args = _env_program(args)
        if program is None:
            return None
    return lang_for_interpreter(program, args)


def lang_for_interpreter(program: str, args=()) -> str | None:
    if PYTHON_RE.fullmatch(program):
        return "python"
    if program == "uv":
        return "python" if "run" in args else None
    return INTERPRETER_LANGS.get(program)


def is_binary(path: Path) -> bool:
    """Sniff the start of a file: a NUL byte, or over 30% control bytes."""
    try:
        with path.open("rb") as f:
            chunk = f.read(SNIFF_BYTES)
    except OSError:
        return False
    return looks_binary(chunk)


def looks_binary(chunk: bytes) -> bool:
    """A NUL byte, or over 30% control bytes, in the start of a file."""
    if not chunk:
        return False
    if b"\0" in chunk:
        return True
    controls = len(chunk) - len(chunk.translate(None, _NON_TEXT))
    return controls / len(chunk) > 0.30


def read_first_line(path: Path) -> str | None:
    """First line of a file, or None if unreadable or not text-like."""
    try:
        with path.open("rb") as f:
            head = f.read(SHEBANG_READ_BYTES)
    except OSError:
        return None
    line = head.split(b"\n", 1)[0]
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return None


# Helpers


def _env_program(args):
    """Program and its arguments from `env`'s arguments.

    Skips options (including `-S`, which splits the rest into words), the
    separate values of options that take one, and `NAME=value` assignments.
    """
    skip_next = False
    for i, arg in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if arg in ENV_OPTIONS_WITH_VALUE:
            skip_next = True
            continue
        if arg.startswith("-") or "=" in arg:
            continue
        return _basename(arg), args[i + 1 :]
    return None, []


def _basename(word: str) -> str:
    return word.rsplit("/", 1)[-1]
