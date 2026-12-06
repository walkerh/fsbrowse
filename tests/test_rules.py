import os
import stat
from pathlib import PurePath

import pytest

from fsbrowse.rules import is_rule_hidden, is_stub


@pytest.mark.parametrize(
    "name",
    [
        ".DS_Store",
        "__pycache__",
        "fsbrowse.egg-info",
        "mod.pyc",
        "mod.pyo",
        ".ruff_cache",
        ".pytest_cache",
        ".cache",
        ".ipynb_checkpoints",
        "notes.txt~",
        ".tmp123",
    ],
)
def test_hidden_by_rule(name):
    assert is_rule_hidden(PurePath("a", name), fake_stat(size=10))


@pytest.mark.parametrize("name", ["README.md", ".env", "cache", "tmp.txt"])
def test_not_hidden(name):
    assert not is_rule_hidden(PurePath("a", name), fake_stat(size=10))


def test_zero_byte_icon_hidden_but_not_nonempty():
    assert is_rule_hidden(PurePath("Icon\r"), fake_stat(size=0))
    assert not is_rule_hidden(PurePath("Icon\r"), fake_stat(size=5))


def test_extra_globs_by_name_and_path_tail():
    st = fake_stat(size=1)
    assert is_rule_hidden(PurePath("x/build"), st, ["build"])
    assert is_rule_hidden(PurePath("x/docs/a.md"), st, ["docs/*.md"])
    assert not is_rule_hidden(PurePath("x/src/a.md"), st, ["docs/*.md"])


@pytest.mark.parametrize(
    "name",
    [
        ".claude",
        ".local",
        ".venv",
        "node_modules",
        "trash",
        ".trash",
        "_to_delete",
        ".git",
        "project.git",
        "tmp",
        "scratch_tmp",
    ],
)
def test_stub_dirs(name):
    assert is_stub(PurePath("a", name), fake_stat(mode=stat.S_IFDIR | 0o755))


def test_stub_rules_apply_only_to_directories():
    assert not is_stub(PurePath(".git"), fake_stat(mode=stat.S_IFREG | 0o644))
    assert not is_stub(PurePath(".venv"), fake_stat(mode=stat.S_IFLNK | 0o777))


def test_ordinary_dir_not_stub():
    assert not is_stub(PurePath("src"), fake_stat(mode=stat.S_IFDIR | 0o755))


# Helpers


def fake_stat(mode=stat.S_IFREG | 0o644, size=0):
    return os.stat_result((mode, 0, 0, 1, 0, 0, size, 0, 0, 0))
