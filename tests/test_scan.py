import os
import shutil
import subprocess

import pytest

from fsbrowse.scan import list_dir, make_entry


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    r.mkdir()
    (r / "B.txt").write_text("hello\n")
    (r / "a_dir").mkdir()
    (r / ".hidden").write_text("")
    (r / ".DS_Store").write_text("")
    (r / ".venv").mkdir()
    script = r / "run"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    os.symlink("a_dir", r / "inside")
    os.symlink(str(tmp_path), r / "outside")
    os.symlink("nowhere", r / "broken")
    return r


def test_list_dir_sorts_case_insensitively(root):
    names = [e.name for e in list_dir(root)]
    assert names == sorted(names, key=str.lower)


def test_list_dir_unreadable_is_empty(tmp_path):
    d = tmp_path / "locked"
    d.mkdir()
    d.chmod(0)
    try:
        assert list_dir(d) == []
    finally:
        d.chmod(0o755)


def test_entry_types_and_fields(root):
    by_name = {e.name: e for e in list_dir(root)}
    assert by_name["B.txt"].type == "file"
    assert by_name["B.txt"].size == 6
    assert by_name["B.txt"].ext == ".txt"
    assert by_name["a_dir"].type == "dir"
    assert by_name["inside"].type == "symlink"
    assert by_name["inside"].symlink_target == "a_dir"


def test_fifo_is_other(root):
    os.mkfifo(root / "pipe")
    entry = make_entry(root / "pipe")
    assert entry.type == "other"
    assert not entry.exec


def test_exec_bit_only_for_files(root):
    by_name = {e.name: e for e in list_dir(root)}
    assert by_name["run"].exec
    assert not by_name["B.txt"].exec
    assert not by_name["a_dir"].exec  # directories have x bits too


def test_hidden_reasons(root):
    by_name = {e.name: e for e in list_dir(root)}
    assert by_name["B.txt"].hidden is None
    assert by_name[".hidden"].hidden == "dot"
    assert by_name[".DS_Store"].hidden == "rule"  # rule beats dot
    assert by_name[".venv"].hidden == "dot"


def test_collapsed_marks_stubs(root):
    by_name = {e.name: e for e in list_dir(root)}
    assert by_name[".venv"].collapsed
    assert not by_name["a_dir"].collapsed


def test_outside_root_only_checked_with_root(root):
    without = {e.name: e for e in list_dir(root)}
    assert not without["outside"].outside_root
    with_root = {e.name: e for e in list_dir(root, root=root)}
    assert not with_root["inside"].outside_root
    assert with_root["outside"].outside_root


def test_broken_symlink_inside_root_is_not_outside(root):
    entry = make_entry(root / "broken", root=root)
    assert entry.type == "symlink"
    assert not entry.outside_root


def test_symlink_escaping_via_dotdot_is_outside(root):
    os.symlink("../..", root / "up")
    assert make_entry(root / "up", root=root).outside_root


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_gitignore_reason_and_precedence(root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("B.txt\n.hidden\n.DS_Store\n")
    plain = {e.name: e.hidden for e in list_dir(root)}
    assert plain["B.txt"] is None  # off unless asked for
    by_name = {e.name: e.hidden for e in list_dir(root, gitignore=True)}
    assert by_name["B.txt"] == "gitignore"
    assert by_name[".hidden"] == "gitignore"  # gitignore beats dot
    assert by_name[".DS_Store"] == "rule"  # rule beats gitignore
    assert by_name["a_dir"] is None


def test_make_entry_missing_is_none(tmp_path):
    assert make_entry(tmp_path / "nope") is None
