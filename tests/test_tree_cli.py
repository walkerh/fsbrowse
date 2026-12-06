import io
import os
import re

import pytest
from rich.console import Console

from fsbrowse import tree_cli


@pytest.fixture
def project(tmp_path):
    """A small tree exercising hide, stub, symlink, and recursion rules."""
    root = tmp_path / "proj"
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "mod.py").write_text("x = 1\n")
    (root / "src" / "pkg" / "__pycache__").mkdir()
    (root / "src" / "pkg" / "__pycache__" / "mod.pyc").write_bytes(b"\0")
    (root / ".git" / "objects").mkdir(parents=True)
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "build.log").write_text("log\n")
    (root / ".env").write_text("A=1\n")
    (root / ".DS_Store").write_bytes(b"\0")
    (root / "Icon\r").write_bytes(b"")
    os.symlink("src", root / "link")
    return root


def test_main_reports_missing_path(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        tree_cli.main([str(tmp_path / "nope"), "-n"])
    assert exc.value.code == 1
    assert "Error" in capsys.readouterr().out


def test_tree_shows_entries_and_stubs_without_recursing(project):
    out = render(tree_cli.build_tree(project, args()))
    assert "mod.py" in out
    assert ".env" in out  # ftree shows dot-files
    assert ".git/" in out
    assert "node_modules/" in out
    assert "objects" not in out  # inside the .git stub
    assert "left-pad" not in out  # inside the node_modules stub


def test_tree_omits_rule_hidden_entries(project):
    out = render(tree_cli.build_tree(project, args()))
    assert "__pycache__" not in out
    assert ".DS_Store" not in out
    assert "Icon" not in out


def test_tree_shows_symlink_target_without_following(project):
    out = render(tree_cli.build_tree(project, args()))
    assert "link -> src" in out
    assert out.count("mod.py") == 1


def test_ignore_globs_hide_by_name_and_by_path_tail(project):
    tree = tree_cli.build_tree(project, args("-I", "*.log", "-I", "pkg/*.py"))
    out = render(tree)
    assert "build.log" not in out
    assert "mod.py" not in out
    assert "pkg/" in out


def test_date_and_weekday_columns(project):
    out = render(tree_cli.build_tree(project, args("-d", "-w")))
    line = next(x for x in out.splitlines() if "build.log" in x)
    assert re.search(r"\b[A-Z][a-z]{2} \d{4}-\d\d-\d\dT\d\d:\d\d", line)


def test_user_group_columns(project):
    out = render(tree_cli.build_tree(project, args("-u")))
    line = next(x for x in out.splitlines() if "build.log" in x)
    st = (project / "build.log").stat()
    assert tree_cli._user_name(st.st_uid) in line
    assert tree_cli._group_name(st.st_gid) in line


def test_missing_root_raises(tmp_path):
    with pytest.raises(OSError):
        tree_cli.build_tree(tmp_path / "nope", args())


def test_stdin_tree_single_root(project, monkeypatch):
    monkeypatch.chdir(project.parent)
    lines = ["proj/src/pkg/mod.py", "proj/.env", "", "proj/missing/x.txt"]
    out = render(tree_cli.build_stdin_tree(lines, args()))
    assert out.splitlines()[0].endswith("proj/")
    assert "mod.py" in out
    assert "missing/" in out
    assert "x.txt" in out


def test_stdin_tree_multiple_roots(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = render(tree_cli.build_stdin_tree(["a/one", "b/two"], args()))
    assert out.splitlines()[0] == "."
    assert "one" in out
    assert "two" in out


def test_stdin_tree_empty_is_none():
    assert tree_cli.build_stdin_tree(["", "  "], args()) is None


def test_find_pager_adds_raw_flag_to_less(monkeypatch):
    monkeypatch.setenv("PAGER", "less")
    monkeypatch.setattr(tree_cli.shutil, "which", lambda name: "/usr/bin/" + name)
    assert tree_cli.find_pager() == "less -R"


def test_find_pager_empty_env_disables_paging(monkeypatch):
    monkeypatch.setenv("PAGER", " ")
    assert tree_cli.find_pager() is None


def test_find_pager_falls_back_to_less(monkeypatch):
    monkeypatch.delenv("PAGER", raising=False)
    monkeypatch.setattr(tree_cli.shutil, "which", lambda name: "/usr/bin/" + name)
    assert tree_cli.find_pager() == "less -R"


# Helpers


def args(*argv):
    return tree_cli.parse_args(list(argv))


def render(tree) -> str:
    buf = io.StringIO()
    Console(file=buf, width=200, color_system=None).print(tree)
    return buf.getvalue()
