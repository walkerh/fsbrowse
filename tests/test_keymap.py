"""Tests for keymap.py: defaults, merging keys.toml, and validation."""

import re
import tomllib
from pathlib import Path

import pytest

from fsbrowse.keymap import (
    DEFAULT_KEYS,
    KeymapError,
    config_path,
    config_text,
    default_keymap,
    load_keymap,
    write_config,
)

STATIC = Path(__file__).parent.parent / "src" / "fsbrowse" / "static"


@pytest.fixture
def keys_file(config_home):
    """Write keys.toml under the test's XDG_CONFIG_HOME."""
    path = config_home / "fsb" / "keys.toml"

    def write(text):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        return path

    return write


def test_no_file_gives_defaults():
    assert load_keymap() == default_keymap()


def test_config_path_follows_xdg(config_home):
    assert config_path() == config_home / "fsb" / "keys.toml"


def test_config_path_defaults_to_dot_config(monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert config_path() == Path.home() / ".config" / "fsb" / "keys.toml"


def test_override_replaces_only_named_action(keys_file):
    keys_file('up = ["KeyK", "ArrowUp"]\ndown = "KeyJ"\n')
    keymap = load_keymap()
    assert keys_of(keymap, "up") == ["KeyK", "ArrowUp"]
    assert keys_of(keymap, "down") == ["KeyJ"]
    assert keys_of(keymap, "open") == DEFAULT_KEYS["open"]


def test_empty_list_unbinds(keys_file):
    keys_file("help = []\n")
    assert keys_of(load_keymap(), "help") == []


def test_single_characters_are_keys_and_names_are_codes():
    keymap = default_keymap()
    assert {"code": "KeyW", "action": "up"} in keymap
    assert {"key": "?", "action": "help"} in keymap


def test_escape_always_closes(keys_file):
    keys_file('close = ["q"]\n')
    assert keys_of(load_keymap(), "close") == ["Escape", "q"]


def test_escape_cannot_be_rebound(keys_file):
    keys_file('up = ["Escape"]\n')
    with pytest.raises(KeymapError, match="reserved"):
        load_keymap()


def test_repeated_key_is_dropped(keys_file):
    keys_file('up = ["KeyK", "KeyK"]\n')
    assert keys_of(load_keymap(), "up") == ["KeyK"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('nope = ["x"]\n', "unknown action 'nope'"),
        ('up = ["Arrowup"]\n', "unknown key 'Arrowup'"),
        ('up = [" "]\n', "unknown key"),
        ("up = 1\n", "expected a key"),
        ("up = [1]\n", "expected a key"),
        ('up = ["r"]\n', "'r' is bound to both up and reload"),
        ("up = [\n", "keys.toml"),  # TOML syntax error
    ],
)
def test_bad_file_fails_naming_the_problem(keys_file, text, message):
    path = keys_file(text)
    with pytest.raises(KeymapError, match=re.escape(message)) as exc:
        load_keymap()
    assert str(path) in str(exc.value)


def test_written_config_is_all_commented_out(config_home):
    path = write_config()
    assert tomllib.loads(path.read_text()) == {}
    assert load_keymap() == default_keymap()


def test_uncommented_config_is_the_defaults():
    text = re.sub(r"^# (\w+ = )", r"\1", config_text(), flags=re.MULTILINE)
    assert tomllib.loads(text) == DEFAULT_KEYS


def test_write_config_refuses_existing_file(keys_file):
    keys_file("mine\n")
    with pytest.raises(FileExistsError):
        write_config()


def test_front_end_knows_every_action():
    """help.js describes each action, and app.js handles it."""
    help_js = (STATIC / "help.js").read_text()
    app_js = (STATIC / "app.js").read_text()
    for action in DEFAULT_KEYS:
        assert f'["{action}",' in help_js
        assert re.search(rf"^\s+{action}:", app_js, re.MULTILINE), action


# Helpers


def keys_of(keymap, action):
    return [b.get("key") or b["code"] for b in keymap if b["action"] == action]
