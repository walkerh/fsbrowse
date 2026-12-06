"""Ask git which entries of a directory are ignored.

Directories under the root are untrusted, and git reads each repo's own
`.git/config`. Some settings there make git run commands (notably
`core.fsmonitor`), so every such setting git might consult here is
overridden on the command line, and inherited `GIT_*` variables are
dropped so they cannot redirect git to another repo or config.
"""

import os
import subprocess
from pathlib import Path

GIT_TIMEOUT_SECONDS = 10
GIT_COMMAND = [
    "git",
    "-c",
    "core.fsmonitor=false",
    "check-ignore",
    "--stdin",
    "-z",
]


def ignored_names(directory: Path, names: dict[str, bool]) -> set[str]:
    """Names in `directory` that git ignores.

    `names` maps each entry name to whether it is a directory. Runs
    `git check-ignore` in `directory`, so nested repos each use their own
    rules. Returns an empty set outside a work tree, if git is missing, or
    on any git error. Tracked files are never reported as ignored.
    """
    if not names:
        return set()
    # A trailing slash lets directory-only patterns such as `build/` match.
    paths = [name + "/" if is_dir else name for name, is_dir in names.items()]
    try:
        result = subprocess.run(
            GIT_COMMAND,
            cwd=directory,
            env=git_environment(),
            input=b"\0".join(os.fsencode(p) for p in paths),
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if result.returncode != 0:  # 1: nothing ignored; 128: not a work tree
        return set()
    return {os.fsdecode(p).rstrip("/") for p in result.stdout.split(b"\0") if p}


def git_environment() -> dict[str, str]:
    """The current environment without any `GIT_*` variables."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
