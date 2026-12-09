import threading

import pytest

from fsbrowse import daemon
from fsbrowse.server import make_server


def pytest_addoption(parser):
    parser.addoption(
        "--run-integration",
        action="store_true",
        default=False,
        help="Run tests marked as integration",
    )


@pytest.fixture(autouse=True)
def config_home(tmp_path_factory, monkeypatch):
    """Keep tests away from the user's own ~/.config/fsb."""
    home = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def state_home(tmp_path_factory, monkeypatch):
    """Keep tests away from the user's own server state."""
    home = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("XDG_STATE_HOME", str(home))
    return home


@pytest.fixture
def served_root(tmp_path):
    root = tmp_path / "home"
    (root / "projects" / "a b%c").mkdir(parents=True)
    (root / "projects" / "notes.md").write_text("# Notes\n")
    return root


@pytest.fixture
def running(served_root):
    """A server on `served_root`, in a thread, with this host's state file
    naming it (the pid is this test process's)."""
    httpd = make_server(served_root, 0)
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    daemon.write_state(httpd)
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-integration"):
        return
    skip = pytest.mark.skip(reason="needs --run-integration")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
