"""`fsb`: a read-only file browser served on localhost.

Security model (see docs/SPEC.md, "Security model" and "Untrusted file
content"): loopback bind, a startup token exchanged for a per-port session
cookie, a hostname-only Host check against DNS rebinding, GET/HEAD only,
path confinement to the root, and file bytes served so the browser never
runs them as part of the app.
"""

import argparse
import json
import mimetypes
import os
import posixpath
import secrets
import sys
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit, urlunsplit

from fsbrowse.keymap import (
    KeymapError,
    config_path,
    default_keymap,
    load_keymap,
    write_config,
)
from fsbrowse.lang import SNIFF_BYTES, detect, is_binary, looks_binary
from fsbrowse.scan import Entry, list_dir, make_entry, mark_gitignored

BIND_HOST = "127.0.0.1"
ALLOWED_HOSTNAMES = {"localhost", "127.0.0.1", "[::1]"}
PSEUDO_FS_ROOTS = (Path("/proc"), Path("/sys"), Path("/dev"))
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
STATIC_DIR = Path(__file__).parent / "static"

APP_CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "frame-src 'none'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)
# File bytes get a unique, script-less origin even if opened directly.
RAW_CSP = "sandbox"
# Types a browser could execute or render as a document. Served as text.
ACTIVE_TYPES = {
    "application/ecmascript",
    "application/javascript",
    "application/x-javascript",
    "application/xhtml+xml",
    "application/xml",
    "image/svg+xml",
    "text/ecmascript",
    "text/html",
    "text/javascript",
    "text/xml",
    "text/xsl",
}
# Pages opened in their own tab (an HTML tree such as Sphinx docs), served
# under /site/CAP/. Sandboxed, so no script runs and the page has an opaque
# origin; loads only from this server ({origin}), so no tracking pixels.
SITE_CSP = "; ".join(
    [
        "sandbox",
        "default-src 'none'",
        "style-src {origin} 'unsafe-inline'",
        "img-src {origin} data:",
        "font-src {origin}",
        "media-src {origin}",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)
# Types /site/ serves as themselves; everything else as /api/raw would.
SITE_TYPES = {"text/html", "application/xhtml+xml", "text/css", "image/svg+xml"}
STATIC_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


# Entry point


def main(argv=None):
    args = parse_args(argv)
    # Show the URL promptly even when stdout is a pipe or log file.
    sys.stdout.reconfigure(line_buffering=True)
    if args.write_keys:
        return write_keys(args.force)
    root = Path(args.path)
    if not root.is_dir():
        print(f"fsb: not a directory: {root}", file=sys.stderr)
        raise SystemExit(2)
    if is_pseudo_fs(root.resolve()):
        print(
            f"fsb: refusing to serve a system pseudo-filesystem: {root}",
            file=sys.stderr,
        )
        raise SystemExit(2)
    try:
        keymap = load_keymap()
    except KeymapError as e:
        print(f"fsb: bad keymap: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    httpd = make_server(root, args.port, keymap)
    url = launch_url(httpd)
    print(f"Serving {httpd.root}")
    print(f"    {url}")
    if args.no_browser or not can_open_browser():
        print_tunnel_hint(httpd)
    else:
        webbrowser.open(url)
    print("Press Ctrl-C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        httpd.server_close()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="fsb",
        description="Browse a directory tree, read-only, in your web browser.",
        epilog=(
            "The server binds to 127.0.0.1 only. To use it on a remote host, "
            "run with --no-browser there and forward the port over SSH."
        ),
    )
    parser.add_argument(
        "path", nargs="?", default=".", help="Root directory (default: .)"
    )
    parser.add_argument(
        "--port", type=int, default=0, help="Port to listen on (default: any free)"
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not open a web browser"
    )
    parser.add_argument(
        "--write-keys",
        action="store_true",
        help=f"Write {config_path()} with the default keys, commented out, and exit",
    )
    parser.add_argument(
        "--force", action="store_true", help="With --write-keys: overwrite the file"
    )
    return parser.parse_args(argv)


def write_keys(force: bool):
    try:
        path = write_config(force=force)
    except FileExistsError as e:
        print(f"fsb: {e.filename} exists (--force overwrites it)", file=sys.stderr)
        raise SystemExit(1) from None
    print(f"Wrote {path}")


def make_server(
    root: Path, port: int = 0, keymap: list[dict] | None = None
) -> "FsbServer":
    """`keymap` defaults to the built-in one (no user file)."""
    return FsbServer(root, port, keymap or default_keymap())


def launch_url(httpd: "FsbServer") -> str:
    return f"http://{BIND_HOST}:{httpd.port}/?token={httpd.token}"


def can_open_browser() -> bool:
    """False on Linux without a display, where `webbrowser` might start a
    text browser in this terminal."""
    if sys.platform != "linux":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def print_tunnel_hint(httpd: "FsbServer"):
    port = httpd.port
    print("From another machine, forward the port and open the URL there:")
    print(f"    ssh -L {port}:localhost:{port} HOST")
    print(f"    http://localhost:{port}/?token={httpd.token}")


# Server


class FsbServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path, port: int, keymap: list[dict]):
        super().__init__((BIND_HOST, port), Handler)
        self.root = root.resolve()
        # The root as launched, for copied paths: absolute, but symlinks
        # kept, so a path reads as browsed. Never used to open files.
        self.launch_root = Path(os.path.abspath(root))
        self.keymap = keymap
        self.port = self.server_address[1]
        self.token = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        # Grants read access to the tree through /site/ URLs, for pages
        # whose requests carry no cookie (see Handler.site).
        self.site_cap = secrets.token_urlsafe(32)
        # Cookies are not port-scoped; the port keeps instances apart.
        self.cookie_name = f"fsb_{self.port}"


class RequestError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Handler(BaseHTTPRequestHandler):
    server: FsbServer
    server_version = "fsb"
    sys_version = ""
    error_content_type = "text/plain; charset=utf-8"
    error_message_format = "%(code)d %(message)s\n"
    csp = APP_CSP
    corp = "same-origin"
    headers_done = False  # set once a response has started

    # Methods

    def do_GET(self):
        self.handle_request()

    def do_HEAD(self):
        self.handle_request()

    def __getattr__(self, name):
        # BaseHTTPRequestHandler looks up do_<METHOD>; every method other
        # than GET and HEAD gets 405 instead of 501.
        if name.startswith("do_"):
            return self.reject_method
        raise AttributeError(name)

    def reject_method(self):
        if not self.host_ok():
            return self.send_text(403, "Forbidden: bad Host header")
        self.send_text(405, "Method Not Allowed", {"Allow": "GET, HEAD"})

    # Dispatch

    def handle_request(self):
        try:
            if not self.host_ok():
                raise RequestError(403, "Forbidden: bad Host header")
            url = urlsplit(self.path)
            if url.path.startswith("/site/"):
                return self.site(url.path)
            query = parse_qs(url.query, keep_blank_values=True)
            if "token" in query:
                return self.exchange_token(url, query)
            if not self.has_session():
                raise RequestError(403, "Forbidden")
            self.route(url.path, query)
        except RequestError as e:
            self.send_text(e.code, e.message)
        except Exception:
            traceback.print_exc()
            if not self.headers_done:
                self.send_text(500, "Internal Server Error")

    def route(self, path: str, query: dict):
        if path == "/":
            self.send_static("index.html")
        elif path == "/api/list":
            self.api_list(query)
        elif path == "/api/stat":
            self.api_stat(query)
        elif path == "/api/raw":
            self.api_raw(query)
        elif path == "/api/page":
            self.api_page(query)
        elif path == "/api/config":
            self.send_json(
                {"root": str(self.server.launch_root), "keys": self.server.keymap}
            )
        elif path.startswith("/static/"):
            self.send_static(path.removeprefix("/static/"))
        else:
            raise RequestError(404, "Not Found")

    # Authentication

    def host_ok(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        return len(hosts) == 1 and hostname_of(hosts[0]) in ALLOWED_HOSTNAMES

    def exchange_token(self, url, query):
        """Valid token: set the session cookie and redirect without it."""
        tokens = query.pop("token")
        if not all(same_secret(t, self.server.token) for t in tokens):
            raise RequestError(403, "Forbidden: invalid token")
        location = urlunsplit(("", "", url.path, urlencode(query, doseq=True), ""))
        cookie = (
            f"{self.server.cookie_name}={self.server.session}; "
            "HttpOnly; SameSite=Strict; Path=/"
        )
        self.send_redirect(location, {"Set-Cookie": cookie})

    def has_session(self) -> bool:
        for header in self.headers.get_all("Cookie") or []:
            for part in header.split(";"):
                name, _, value = part.strip().partition("=")
                if name == self.server.cookie_name and same_secret(
                    value, self.server.session
                ):
                    return True
        return False

    # API

    def api_list(self, query):
        rel = normalize_rel(query_value(query, "path"))
        path = self.confine(rel)
        if not path.is_dir():
            raise RequestError(400, "Not a directory")
        try:
            entries = list_dir(path, root=self.server.root, gitignore=True, strict=True)
        except PermissionError:
            raise RequestError(403, "Forbidden: unreadable") from None
        except FileNotFoundError:
            raise RequestError(404, "Not Found") from None
        self.send_json({"path": rel, "entries": [self.entry_json(e) for e in entries]})

    def api_stat(self, query):
        rel = normalize_rel(query_value(query, "path"))
        path = self.confine(rel)
        entry = make_entry(self.server.root / rel, self.server.root)
        if entry is None:
            raise RequestError(404, "Not Found")
        if rel:  # the root has no parent to consult
            entry = mark_gitignored(entry.path.parent, [entry])[0]
        data = self.entry_json(entry)
        data["binary"] = path.is_file() and is_binary(path)
        self.send_json(data)

    def api_raw(self, query):
        path = self.confine(normalize_rel(query_value(query, "path")))
        if not path.is_file():
            raise RequestError(400, "Not a file")
        download = query_value(query, "download") == "1"
        cap = 0 if download else parse_max_bytes(query)
        headers = {}
        if download:
            filename = quote(path.name)
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{filename}"
        self.csp = RAW_CSP
        self.send_file(path, raw_content_type, cap, headers)

    def api_page(self, query):
        """Redirect to the file's /site/ URL, to open it as a page."""
        rel = normalize_rel(query_value(query, "path"))
        if not self.confine(rel).is_file():
            raise RequestError(400, "Not a file")
        self.send_redirect(f"/site/{self.server.site_cap}/{quote(rel)}")

    # Pages

    def site(self, url_path: str):
        """A file of an HTML tree, at a path-style URL so the page's relative
        links, stylesheets, and images resolve. Authorized by the capability
        in the path, not the cookie: the sandbox gives the page an opaque
        origin, so the browser sends its requests without the SameSite
        cookie."""
        cap, _, rest = url_path.removeprefix("/site/").partition("/")
        if not same_secret(cap, self.server.site_cap):
            raise RequestError(403, "Forbidden")
        rel = normalize_rel(unquote(rest))
        path = self.confine(rel)
        if path.is_dir():
            if not url_path.endswith("/"):
                return self.send_redirect(url_path + "/")
            path = self.confine(posixpath.join(rel, "index.html"))
        if not path.is_file():
            raise RequestError(400, "Not a file")
        self.csp = SITE_CSP.format(origin=self.origin())
        self.corp = "cross-origin"  # the page's own origin is opaque
        self.send_file(path, site_content_type)

    def origin(self) -> str:
        """This server as the browser addressed it (through an SSH tunnel,
        the port is the forwarded one). Only an allowed hostname and a
        numeric port get through, since the result goes into a header."""
        host = self.headers["Host"]
        hostname = hostname_of(host)
        port = host.strip().rpartition(":")[2]
        if not (port.isascii() and port.isdigit()):
            port = str(self.server.port)
        return f"http://{hostname}:{port}"

    def entry_json(self, e: Entry) -> dict:
        target_type = None
        blocked = e.outside_root or is_pseudo_fs(e.path)
        lang = detect(e.path) if e.type == "file" and not blocked else None
        if e.type == "symlink" and not blocked:
            target = safe_resolve(e.path)
            if target is not None and is_pseudo_fs(target):
                blocked = True
            else:
                target_type = resolved_type(e.path)
            if target_type == "file":
                lang = detect(target)  # the target's name and shebang
        return {
            "name": e.name,
            "type": e.type,
            "size": e.size,
            "mtime": e.mtime,
            "ext": e.ext,
            "hidden": e.hidden,
            "collapsed": e.collapsed,
            "exec": e.exec,
            "lang": lang,
            "outside_root": e.outside_root,
            "blocked": blocked,
            "target": e.symlink_target,
            "target_type": target_type,
        }

    # Paths

    def confine(self, rel: str) -> Path:
        """Resolve a root-relative path; refuse anything outside the root."""
        return confine(self.server.root, rel)

    # Responses

    def send_file(self, path: Path, content_type, cap: int = 0, headers=None):
        """Stream a regular file, at most `cap` bytes (0: all). The type
        comes from `content_type(path, first_bytes)`."""
        try:
            f = path.open("rb")
        except OSError:
            raise RequestError(403, "Forbidden: unreadable") from None
        with f:
            size = os.fstat(f.fileno()).st_size
            length = size if cap == 0 else min(size, cap)
            head = f.read(SNIFF_BYTES)
            f.seek(0)
            self.send_response(200)
            self.send_header("Content-Type", content_type(path, head))
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Fsb-Size", str(size))
            self.send_header("X-Fsb-Truncated", "1" if length < size else "0")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                copy_bytes(f, self.wfile, length)

    def send_redirect(self, location: str, headers=None):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def send_static(self, rel: str):
        path = confine(STATIC_DIR.resolve(), rel)
        if not path.is_file():
            raise RequestError(404, "Not Found")
        body = path.read_bytes()
        ctype = STATIC_TYPES.get(path.suffix) or guess_type(path)
        self.send_body(200, body, ctype, {"Cache-Control": "no-cache"})

    def send_json(self, data):
        body = json.dumps(data).encode()
        self.send_body(200, body, "application/json", {"Cache-Control": "no-store"})

    def send_text(self, code: int, message: str, headers=None):
        body = f"{code} {message}\n".encode()
        self.send_body(code, body, "text/plain; charset=utf-8", headers)

    def send_body(self, code: int, body: bytes, ctype: str, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def end_headers(self):
        self.headers_done = True
        self.send_header("Content-Security-Policy", self.csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", self.corp)
        super().end_headers()

    def log_message(self, format, *args):
        pass  # Quiet; request lines could also carry the token.


# Helpers


def confine(root: Path, rel: str) -> Path:
    """`rel` resolved under `root` (already resolved). 403 if it escapes,
    404 if it does not exist."""
    if "\0" in rel:
        raise RequestError(400, "Bad path")
    try:
        resolved = (root / rel.lstrip("/")).resolve(strict=True)
    except (OSError, RuntimeError):
        raise RequestError(404, "Not Found") from None
    if not resolved.is_relative_to(root):
        raise RequestError(403, "Forbidden: outside root")
    if is_pseudo_fs(resolved):
        raise RequestError(403, "Forbidden: system pseudo-filesystem")
    return resolved


def is_pseudo_fs(resolved: Path) -> bool:
    """True inside /proc, /sys, or /dev. Their entries are not real files
    (sizes of 0, endless or side-effecting reads), and /proc exposes the
    environment and command lines of the user's processes, fsb included."""
    return any(resolved.is_relative_to(p) for p in PSEUDO_FS_ROOTS)


def normalize_rel(rel: str) -> str:
    """Root-relative path, normalized lexically ("docs/.." is ""). Leading
    ".." is kept, so `confine` still refuses it."""
    rel = posixpath.normpath(rel.strip("/") or ".")
    return "" if rel == "." else rel


def hostname_of(host: str) -> str:
    """Hostname part of a Host header value, lowercased, port removed."""
    host = host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else ""
    return host.split(":", 1)[0]


def same_secret(given: str, expected: str) -> bool:
    return secrets.compare_digest(given.encode(), expected.encode())


def query_value(query: dict, name: str, default: str = "") -> str:
    values = query.get(name)
    return values[0] if values else default


def parse_max_bytes(query: dict) -> int:
    raw = query_value(query, "max_bytes", str(DEFAULT_MAX_BYTES))
    try:
        value = int(raw)
    except ValueError:
        raise RequestError(400, "Bad max_bytes") from None
    if value < 0:
        raise RequestError(400, "Bad max_bytes")
    return value


def raw_content_type(path: Path, head: bytes) -> str:
    """Images keep their type; other text, by name or by content (LICENSE,
    .toml, .lock), is plain text; the remaining binaries keep theirs."""
    ctype = guess_type(path)
    if ctype in ACTIVE_TYPES or ctype.startswith("text/"):
        return "text/plain; charset=utf-8"
    if ctype.startswith("image/") or looks_binary(head):
        return ctype
    return "text/plain; charset=utf-8"


def site_content_type(path: Path, head: bytes) -> str:
    """Pages, stylesheets, and SVG as themselves (the sandbox keeps them
    script-less); scripts and the rest as for /api/raw."""
    ctype = guess_type(path)
    if ctype in SITE_TYPES:
        return ctype
    return raw_content_type(path, head)


def guess_type(path: Path) -> str:
    ctype, _ = mimetypes.guess_type(path.name)
    return ctype or "application/octet-stream"


def safe_resolve(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def resolved_type(path: Path) -> str | None:
    try:
        target = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if target.is_dir():
        return "dir"
    return "file" if target.is_file() else None


def copy_bytes(src, dst, length: int):
    remaining = length
    while remaining > 0:
        chunk = src.read(min(CHUNK_BYTES, remaining))
        if not chunk:
            break
        dst.write(chunk)
        remaining -= len(chunk)
