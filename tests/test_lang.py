import pytest

from fsbrowse.lang import detect, is_binary, lang_from_name, lang_from_shebang


@pytest.mark.parametrize(
    ("line", "lang"),
    [
        # Direct interpreters
        ("#!/bin/bash", "bash"),
        ("#!/bin/sh", "bash"),
        ("#! /bin/sh -e", "bash"),
        ("#!/usr/bin/python3", "python"),
        ("#!/usr/bin/python", "python"),
        ("#!/usr/local/bin/python3.12", "python"),
        ("#!/bin/zsh", "bash"),
        ("#!/usr/bin/perl -w", "perl"),
        ("#!/usr/bin/awk -f", "awk"),
        # Via env
        ("#!/usr/bin/env python3", "python"),
        ("#!/usr/bin/env bash", "bash"),
        ("#!/usr/bin/env ruby", "ruby"),
        ("#!/usr/bin/env node", "javascript"),
        ("#!/usr/bin/env Rscript", "r"),
        ("#!/usr/bin/env zsh", "bash"),
        # Via env -S with arguments
        ("#!/usr/bin/env -S python3 -u", "python"),
        ("#!/usr/bin/env -S uv run --script", "python"),
        ("#!/usr/bin/env -S uv run --quiet --script", "python"),
        ("#!/usr/bin/env -S PYTHONPATH=. python3", "python"),
        ("#!/usr/bin/env -i perl", "perl"),
        ("#!/usr/bin/env -u PYTHONPATH python3", "python"),
        ("#!/usr/bin/env -uPYTHONPATH python3", "python"),
        ("#!/usr/bin/env -C /tmp -S python3 -u", "python"),
        ("#!/usr/bin/env -P /opt/bin bash", "bash"),
        # uv without run is not a Python script
        ("#!/usr/bin/env uv", None),
        # Not shebangs, or unknown interpreters
        ("#!/usr/bin/env", None),
        ("#!", None),
        ("#!/usr/bin/env tclsh", None),
        ("# comment", None),
        ("", None),
        (None, None),
    ],
)
def test_shebang(line, lang):
    assert lang_from_shebang(line) == lang


@pytest.mark.parametrize(
    ("name", "lang"),
    [
        ("a.py", "python"),
        ("A.PY", "python"),
        ("README.md", "markdown"),
        ("pyproject.toml", "ini"),
        ("Makefile", "makefile"),
        (".zshrc", "bash"),
        ("data.tsv", None),
        ("notes.txt", None),
        ("noext", None),
    ],
)
def test_lang_from_name(name, lang):
    assert lang_from_name(name) == lang


def test_detect_prefers_extension_over_shebang(tmp_path):
    p = tmp_path / "tool.sh"
    p.write_text("#!/usr/bin/env python3\n")
    assert detect(p) == "bash"


def test_detect_uses_shebang_without_extension(tmp_path):
    p = tmp_path / "tool"
    p.write_text("#!/usr/bin/env -S uv run --script\n# /// script\n")
    assert detect(p) == "python"


def test_detect_skips_shebang_for_directories(tmp_path):
    assert detect(tmp_path, is_file=False) is None


@pytest.mark.parametrize(
    ("data", "binary"),
    [
        (b"", False),
        (b"hello\n", False),
        ("naïve café\n".encode(), False),
        ("latin-1 café\n".encode("latin-1"), False),
        (b"\x1b[31mred\x1b[0m\n", False),
        (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", True),
        (bytes(range(1, 32)) * 4, True),
    ],
)
def test_is_binary(tmp_path, data, binary):
    p = tmp_path / "f"
    p.write_bytes(data)
    assert is_binary(p) is binary


def test_detect_binary_file_is_none(tmp_path):
    p = tmp_path / "blob"
    p.write_bytes(b"\xff\xfe\x00\x01")
    assert detect(p) is None
