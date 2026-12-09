#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Check that every security protection has a test that catches its removal.

Each mutation removes or weakens one protection in the source, runs the
test suite, and restores the file. A mutation that leaves the suite
passing ("SURVIVED") means a protection has no effective test. Exits 1 if
any mutation survives.

When adding or changing a protection (see CLAUDE.md), add a mutation here.
Each `old` string must occur exactly once in its file.
"""

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVER = "src/fsbrowse/server.py"
GITIGNORE = "src/fsbrowse/gitignore.py"
SCAN = "src/fsbrowse/scan.py"
DAEMON = "src/fsbrowse/daemon.py"
CLI = "src/fsbrowse/cli.py"
PYTEST_TIMEOUT_SECONDS = 120

# name: (file, old, new)
MUTATIONS = {
    "loopback bind": (SERVER, 'BIND_HOST = "127.0.0.1"', 'BIND_HOST = "0.0.0.0"'),
    "host check": (
        SERVER,
        "return len(hosts) == 1 and hostname_of(hosts[0]) in ALLOWED_HOSTNAMES",
        "return True",
    ),
    "token compare": (
        SERVER,
        "if not all(same_secret(t, self.server.token) for t in tokens):",
        "if False:",
    ),
    "token stripped": (
        SERVER,
        'tokens = query.pop("token")',
        'tokens = query["token"]',
    ),
    "session required": (SERVER, "if not self.has_session():", "if False:"),
    "cookie per port": (SERVER, 'f"fsb_{self.port}"', '"fsb"'),
    "cookie HttpOnly": (SERVER, '"HttpOnly; SameSite=Strict; Path=/; "', '"Path=/; "'),
    "405 for others": (
        SERVER,
        "return self.reject_method",
        "raise AttributeError(name)",
    ),
    "app CSP strict": (
        SERVER,
        "\"script-src 'self'\",",
        "\"script-src 'self' 'unsafe-inline'\",",
    ),
    "nosniff": (
        SERVER,
        'self.send_header("X-Content-Type-Options", "nosniff")',
        "pass",
    ),
    "frame options": (SERVER, 'self.send_header("X-Frame-Options", "DENY")', "pass"),
    "CORP": (
        SERVER,
        'self.send_header("Cross-Origin-Resource-Policy", self.corp)',
        "pass",
    ),
    "CORP same-origin": (
        SERVER,
        'corp = "same-origin"',
        'corp = "cross-origin"',
    ),
    "site cap compare": (
        SERVER,
        "if not same_secret(cap, self.server.site_cap):",
        "if False:",
    ),
    "site cap own secret": (
        SERVER,
        "self.site_cap = secrets.token_urlsafe(32)",
        "self.site_cap = self.session",
    ),
    "site CSP": (SERVER, "self.csp = SITE_CSP.format(origin=self.origin())", "pass"),
    "site sandbox": (SERVER, '        "sandbox",\n', ""),
    "site no remote loads": (
        SERVER,
        "\"default-src 'none'\",",
        '"default-src *",',
    ),
    "site origin port digits": (
        SERVER,
        "if not (port.isascii() and port.isdigit()):",
        "if False:",
    ),
    "site scripts as text": (SERVER, "if ctype in SITE_TYPES:", "if True:"),
    "raw sandbox": (SERVER, "self.csp = RAW_CSP", "pass"),
    "active as text": (
        SERVER,
        'if ctype in ACTIVE_TYPES or ctype.startswith("text/"):',
        "if False:",
    ),
    "confinement": (SERVER, "if not resolved.is_relative_to(root):", "if False:"),
    "no target lang outside": (
        SERVER,
        "blocked = e.outside_root or is_pseudo_fs(e.path)",
        "blocked = is_pseudo_fs(e.path)",
    ),
    "stat gitignore": (SERVER, "if rel:  # the root", "if False:  # the root"),
    "git fsmonitor off": (GITIGNORE, '"-c",\n    "core.fsmonitor=false",\n', ""),
    "git env cleaned": (GITIGNORE, 'if not k.startswith("GIT_")}', "}"),
    "fifo is other": (SCAN, "if stat.S_ISREG(mode):", "if True:"),
    "pseudo-fs confine": (
        SERVER,
        "    if is_pseudo_fs(resolved):\n",
        "    if False:\n",
    ),
    "pseudo-fs link target": (
        SERVER,
        "if target is not None and is_pseudo_fs(target):",
        "if False:",
    ),
    "pseudo-fs root refused": (
        DAEMON,
        "if is_pseudo_fs(path.resolve()):",
        "if False:",
    ),
    "cookie outlives browser": (SERVER, 'f"Max-Age={COOKIE_MAX_AGE}"', '""'),
    "hello hides token": (
        SERVER,
        'body = (hello_digest(self.server.token, nonce) + "\\n").encode()',
        'body = (self.server.token + "\\n").encode()',
    ),
    "hello after host check": (
        SERVER,
        "        try:\n            if not self.host_ok():\n",
        "        try:\n"
        "            if self.path.startswith('/api/hello'):\n"
        "                return self.api_hello(parse_qs(urlsplit(self.path).query))\n"
        "            if not self.host_ok():\n",
    ),
    "client checks hello": (
        DAEMON,
        'if not same_secret(answer, hello_digest(state["token"], nonce)):',
        "if False:",
    ),
    "open needs verified server": (
        CLI,
        "    if status == RUNNING:\n        return state\n",
        "    if status in (RUNNING, FOREIGN):\n        return state\n",
    ),
    "stop needs verified server": (
        CLI,
        "    if status == FOREIGN:\n"
        "        raise DaemonError(daemon.foreign_message(state))\n"
        "    if status in (ABSENT, STALE):\n",
        "    if status in (ABSENT, STALE):\n",
    ),
    "state file private": (
        DAEMON,
        "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)",
        "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)",
    ),
    "state dir private": (DAEMON, "    path.chmod(0o700)\n", ""),
    "state pid sane": (DAEMON, 'and state["pid"] > 1\n', ""),
}


def main():
    originals = {}
    survivors = []
    try:
        for name, (rel, old, new) in MUTATIONS.items():
            target = REPO / rel
            original = originals.setdefault(rel, target.read_text())
            if original.count(old) != 1:
                print(f"ERROR    {name}: pattern not found exactly once in {rel}")
                survivors.append(name)
                continue
            target.write_text(original.replace(old, new))
            try:
                caught = suite_fails()
            finally:
                target.write_text(original)
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}")
            if not caught:
                survivors.append(name)
    finally:
        for rel, text in originals.items():
            (REPO / rel).write_text(text)
    sys.exit(1 if survivors else 0)


def suite_fails() -> bool:
    """True if the test suite fails or hangs (a hang counts as caught)."""
    try:
        result = subprocess.run(
            ["uv", "run", "pytest", "-x", "-q"],
            cwd=REPO,
            capture_output=True,
            timeout=PYTEST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return True
    return result.returncode != 0


if __name__ == "__main__":
    main()
