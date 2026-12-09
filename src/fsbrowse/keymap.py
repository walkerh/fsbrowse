"""The `fsb` keymap: built-in defaults, optionally overridden per action by
`$XDG_CONFIG_HOME/fsb/keys.toml` (default `~/.config/fsb/keys.toml`).

No file means the defaults. Each action the file names replaces that
action's default keys; every other action keeps its defaults. An empty
list unbinds an action. A key is either one character, matched against
`KeyboardEvent.key` (mnemonic: the character typed, whatever the layout),
or a `KeyboardEvent.code` name such as "KeyW" or "ArrowUp" (positional:
the key's place on the keyboard).

Esc always closes (it also leaves text inputs and dialogs), so it can be
neither rebound nor taken from `close`.
"""

import json
import os
import re
import tomllib
from pathlib import Path

ESCAPE = "Escape"

# Action -> keys, in help order.
DEFAULT_KEYS: dict[str, list[str]] = {
    "up": ["KeyW", "ArrowUp"],
    "down": ["KeyS", "ArrowDown"],
    "first": ["Home"],
    "last": ["End"],
    "pageUp": ["PageUp"],
    "pageDown": ["PageDown"],
    "open": ["KeyD", "ArrowRight", "Enter", "NumpadEnter"],
    "parent": ["KeyA", "ArrowLeft", "Backspace"],
    "close": [ESCAPE],
    "toggleHidden": ["."],
    "reload": ["r"],
    "maximize": ["f"],
    "filter": ["/"],
    "copyPath": ["c"],
    # No modifier: Ctrl, Cmd, and Alt plus a digit already switch desktops
    # or tabs.
    "viewList": ["1"],
    "viewColumns": ["2"],
    "viewTree": ["3"],
    "help": ["?"],
}

# KeyboardEvent.code names, to catch typos such as "Arrowup".
CODE_PATTERN = re.compile(
    r"Key[A-Z]|Digit[0-9]|Numpad[0-9]|F([1-9]|1[0-9]|2[0-4])"
    r"|Arrow(Up|Down|Left|Right)"
)
CODE_NAMES = {
    "Backquote", "Backslash", "Backspace", "BracketLeft", "BracketRight",
    "Comma", "Delete", "End", "Enter", "Equal", "Home", "Insert",
    "IntlBackslash", "Minus", "NumpadAdd", "NumpadDecimal", "NumpadDivide",
    "NumpadEnter", "NumpadEqual", "NumpadMultiply", "NumpadSubtract",
    "PageDown", "PageUp", "Period", "Quote", "Semicolon", "Slash", "Space",
    "Tab",
}  # fmt: skip

# Top of the file `fsb write-keys` writes.
CONFIG_HEADER = """\
# fsb keymap. Uncomment a line and edit it to change that action's keys;
# actions left commented out keep their defaults. An empty list unbinds.
#
# A single character matches the character typed, whatever the layout
# (KeyboardEvent.key). A longer name such as "KeyW" or "ArrowUp" matches
# the key's place on the keyboard (KeyboardEvent.code). Esc always closes.
#
# Remove this file, or regenerate it with `fsb write-keys --force`, to
# get the defaults back.
"""


class KeymapError(Exception):
    pass


# Public API


def load_keymap(path: Path | None = None) -> list[dict]:
    """The bindings the front end uses: defaults merged with the user's
    file, if it exists. Raises KeymapError for a file that cannot be used."""
    path = path or config_path()
    try:
        with path.open("rb") as f:
            overrides = tomllib.load(f)
    except FileNotFoundError:
        overrides = {}
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise KeymapError(f"{path}: {e}") from None
    try:
        return bindings(merge(overrides))
    except KeymapError as e:
        raise KeymapError(f"{path}: {e}") from None


def write_config(path: Path | None = None, force: bool = False) -> Path:
    """Write a keys.toml listing every action's defaults, commented out.
    Raises FileExistsError if the file exists, unless `force`."""
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if force else "x") as f:
        f.write(config_text())
    return path


def config_text() -> str:
    lines = CONFIG_HEADER.splitlines()
    for action, keys in DEFAULT_KEYS.items():
        lines.append(f"# {action} = {json.dumps(keys)}")
    return "\n".join(lines) + "\n"


def default_keymap() -> list[dict]:
    return bindings(merge({}))


def config_path() -> Path:
    return config_dir() / "keys.toml"


def config_dir() -> Path:
    """`$XDG_CONFIG_HOME/fsb`, default `~/.config/fsb`."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "fsb"


def merge(overrides: dict) -> dict[str, list[str]]:
    """Defaults with each named action's keys replaced; checked."""
    keys = {action: list(default) for action, default in DEFAULT_KEYS.items()}
    for action, value in overrides.items():
        if action not in DEFAULT_KEYS:
            raise KeymapError(f"unknown action {action!r}")
        keys[action] = key_list(action, value)
    if ESCAPE not in keys["close"]:
        keys["close"].insert(0, ESCAPE)
    check_conflicts(keys)
    return keys


def bindings(keys: dict[str, list[str]]) -> list[dict]:
    """[{"key" or "code": ..., "action": ...}], in help order."""
    return [
        {kind_of(key): key, "action": action}
        for action, action_keys in keys.items()
        for key in action_keys
    ]


# Helpers


def key_list(action: str, value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
        raise KeymapError(f"{action}: expected a key or a list of keys")
    for key in value:
        if not valid_key(key):
            raise KeymapError(f"{action}: unknown key {key!r}")
        if key == ESCAPE and action != "close":
            raise KeymapError(f"{action}: Escape is reserved for close")
    return list(dict.fromkeys(value))  # drop repeats, keep order


def valid_key(key: str) -> bool:
    if len(key) == 1:
        return key.isprintable() and not key.isspace()
    return key == ESCAPE or key in CODE_NAMES or bool(CODE_PATTERN.fullmatch(key))


def check_conflicts(keys: dict[str, list[str]]):
    owner = {}
    for action, action_keys in keys.items():
        for key in action_keys:
            if key in owner:
                raise KeymapError(f"{key!r} is bound to both {owner[key]} and {action}")
            owner[key] = action


def kind_of(key: str) -> str:
    return "key" if len(key) == 1 else "code"
