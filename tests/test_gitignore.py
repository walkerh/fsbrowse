import shutil
import subprocess

import pytest

from fsbrowse.gitignore import ignored_names

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    (r / ".gitignore").write_text("*.log\nbuild/\nsecret.txt\n")
    (r / "app.log").write_text("")
    (r / "build").mkdir()
    (r / "main.py").write_text("")
    (r / "secret.txt").write_text("")
    return r


def test_repo_fsmonitor_command_never_runs(repo, tmp_path):
    """A hostile repo config must not run code when its directory is listed."""
    marker = tmp_path / "PWNED"
    subprocess.run(
        ["git", "config", "core.fsmonitor", f"touch {marker}; false"],
        cwd=repo,
        check=True,
    )
    ignored_names(repo, {"app.log": False, "main.py": False})
    assert not marker.exists()


def test_inherited_git_variables_are_ignored(repo, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert ignored_names(repo, {"app.log": False}) == {"app.log"}


def test_ignored_files_and_directory_patterns(repo):
    names = {"app.log": False, "build": True, "main.py": False, ".gitignore": False}
    assert ignored_names(repo, names) == {"app.log", "build"}


def test_tracked_files_are_not_ignored(repo):
    subprocess.run(["git", "add", "-f", "secret.txt"], cwd=repo, check=True)
    assert ignored_names(repo, {"secret.txt": False}) == set()


def test_nested_repo_uses_its_own_rules(repo):
    inner = repo / "inner"
    inner.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=inner, check=True)
    (inner / "app.log").write_text("")
    assert ignored_names(inner, {"app.log": False}) == set()


def test_outside_work_tree_is_empty(tmp_path):
    (tmp_path / "x.log").write_text("")
    assert ignored_names(tmp_path, {"x.log": False}) == set()


def test_inside_git_dir_is_empty(repo):
    assert ignored_names(repo / ".git", {"HEAD": False}) == set()


def test_git_missing_is_empty(repo, monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert ignored_names(repo, {"app.log": False}) == set()
