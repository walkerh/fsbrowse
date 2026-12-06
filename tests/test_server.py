"""Server tests. Each security protection has a test that fails if it is
removed (see CLAUDE.md)."""

import http.client
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from fsbrowse import server as fsb
from fsbrowse.keymap import config_text, default_keymap

SECRET = "TOP-SECRET-OUTSIDE-ROOT\n"


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    (r / "docs").mkdir(parents=True)
    (r / "docs" / "README.md").write_text("# Title\n")
    (r / "page.html").write_text("<script>alert(1)</script>\n")
    (r / "pic.svg").write_text("<svg><script>alert(1)</script></svg>\n")
    (r / "app.js").write_text("alert(1)\n")
    (r / "data.tsv").write_text("a\tb\n1\t2\n")
    (r / "big.txt").write_text("x" * 5000)
    (r / "blob.bin").write_bytes(b"\x00\x01\x02" * 10)
    (r / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    script = r / "tool"
    script.write_text("#!/usr/bin/env -S uv run --script\n")
    script.chmod(0o755)
    (r / ".venv").mkdir()
    (tmp_path / "secret.txt").write_text(SECRET)
    os.symlink("../secret.txt", r / "escape")
    os.symlink(str(tmp_path), r / "escape_dir")
    os.symlink("docs", r / "docs_link")
    os.symlink("docs/README.md", r / "readme_link")
    return r


@pytest.fixture
def srv(root):
    httpd = fsb.make_server(root, 0)
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


# Launch and token exchange


def test_launch_url_is_loopback_with_token(srv):
    url = urlsplit(fsb.launch_url(srv))
    assert url.hostname == "127.0.0.1"
    assert url.port == srv.port
    assert url.query == f"token={srv.token}"


def test_server_binds_loopback_only(srv):
    assert srv.server_address[0] == "127.0.0.1"


def test_valid_token_sets_cookie_and_strips_token(srv):
    status, headers, _ = request(srv, f"/?token={srv.token}", cookie=False)
    assert status == 302
    assert headers["Location"] == "/"
    cookie = headers["Set-Cookie"]
    assert cookie.startswith(f"fsb_{srv.port}={srv.session};")
    for attr in ("HttpOnly", "SameSite=Strict", "Path=/"):
        assert attr in cookie


def test_redirect_keeps_other_query_parameters(srv):
    url = f"/api/list?path=docs&token={srv.token}"
    status, headers, _ = request(srv, url, cookie=False)
    assert status == 302
    assert headers["Location"] == "/api/list?path=docs"


def test_session_cookie_differs_from_token(srv):
    assert srv.session != srv.token


@pytest.mark.parametrize("token", ["wrong", "", "%C3%BC"])
def test_invalid_token_is_forbidden(srv, token):
    status, headers, _ = request(srv, f"/?token={token}", cookie=False)
    assert status == 403
    assert "Set-Cookie" not in headers


def test_any_invalid_token_among_several_is_forbidden(srv):
    url = f"/?token={srv.token}&token=wrong"
    assert request(srv, url, cookie=False)[0] == 403


# Authentication


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/api/list",
        "/api/raw?path=data.tsv",
        "/static/app.js",
        "/api/stat?path=data.tsv",
        "/api/page?path=page.html",
        "/api/config",
    ],
)
def test_no_credentials_is_forbidden(srv, path):
    status, _, body = request(srv, path, cookie=False)
    assert status == 403
    assert b"a\tb" not in body


def test_cookie_grants_access(srv):
    assert request(srv, "/")[0] == 200


def test_wrong_cookie_value_is_forbidden(srv):
    cookie = f"fsb_{srv.port}=nope"
    assert request(srv, "/", cookie=False, headers={"Cookie": cookie})[0] == 403


def test_cookie_for_another_port_is_forbidden(srv):
    cookie = f"fsb_{srv.port + 1}={srv.session}"
    assert request(srv, "/", cookie=False, headers={"Cookie": cookie})[0] == 403


def test_cookie_found_among_other_cookies(srv):
    cookie = f'junk="a;b"; other=1; fsb_{srv.port}={srv.session}; x'
    assert request(srv, "/", cookie=False, headers={"Cookie": cookie})[0] == 200


# Host check


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1:{port}",
        "localhost:{port}",
        "LOCALHOST:9999",
        "[::1]:8888",
        "localhost",
    ],
)
def test_allowed_hosts_ignore_port(srv, host):
    status, _, _ = request(srv, "/", host=host.format(port=srv.port))
    assert status == 200


@pytest.mark.parametrize(
    "host",
    [
        "evil.example:{port}",
        "127.0.0.1.evil.example:{port}",
        "localhost.:{port}",
        "0.0.0.0:{port}",
        "[::1",
        "",
    ],
)
def test_other_hosts_are_forbidden_even_with_cookie(srv, host):
    status, _, body = request(
        srv, "/api/raw?path=data.tsv", host=host.format(port=srv.port)
    )
    assert status == 403
    assert b"a\tb" not in body


def test_bad_host_blocks_token_exchange(srv):
    status, headers, _ = request(
        srv, f"/?token={srv.token}", cookie=False, host="evil.example"
    )
    assert status == 403
    assert "Set-Cookie" not in headers


def test_missing_host_is_forbidden(srv):
    assert raw_request(srv, ["GET / HTTP/1.1"], cookie=True)[0] == 403


def test_duplicate_host_is_forbidden(srv):
    lines = ["GET / HTTP/1.1", "Host: localhost", "Host: evil.example"]
    assert raw_request(srv, lines, cookie=True)[0] == 403


# Methods


@pytest.mark.parametrize(
    "method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "PROPFIND", "TRACE"]
)
def test_other_methods_are_405(srv, method):
    status, headers, _ = request(srv, "/", method=method)
    assert status == 405
    assert headers["Allow"] == "GET, HEAD"


def test_head_returns_headers_without_body(srv):
    status, headers, body = request(srv, "/api/raw?path=data.tsv", method="HEAD")
    assert status == 200
    assert headers["Content-Length"] == "8"
    assert body == b""


# Security headers


def test_app_pages_carry_strict_csp(srv):
    _, headers, _ = request(srv, "/")
    csp = headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert "unsafe-eval" not in csp
    assert "frame-ancestors 'none'" in csp


@pytest.mark.parametrize("path", ["/", "/api/list", "/api/raw?path=data.tsv", "/nope"])
def test_common_security_headers(srv, path):
    _, headers, _ = request(srv, path)
    assert_security_headers(headers)


def test_errors_and_forbidden_responses_carry_headers(srv):
    _, headers, _ = request(srv, "/", cookie=False)
    assert_security_headers(headers)
    assert "default-src 'self'" in headers["Content-Security-Policy"]


def test_token_redirect_carries_headers(srv):
    _, headers, _ = request(srv, f"/?token={srv.token}", cookie=False)
    assert_security_headers(headers)


# Path confinement


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "docs/../../secret.txt",
        "%2e%2e/secret.txt",
        "escape",
        "escape_dir/secret.txt",
        "/../secret.txt",
    ],
)
def test_paths_outside_root_are_forbidden(srv, path):
    status, _, body = request(srv, f"/api/raw?path={path}")
    assert status == 403
    assert SECRET.encode() not in body


def test_absolute_path_is_treated_as_relative(srv, root):
    status, _, _ = request(srv, f"/api/raw?path={root.parent}/secret.txt")
    assert status == 404


def test_listing_outside_root_is_forbidden(srv):
    assert request(srv, "/api/list?path=..")[0] == 403
    assert request(srv, "/api/list?path=escape_dir")[0] == 403


def test_nul_in_path_is_rejected(srv):
    assert request(srv, "/api/raw?path=data.tsv%00")[0] == 400


def test_missing_path_is_404(srv):
    assert request(srv, "/api/raw?path=nope")[0] == 404


def test_symlink_inside_root_is_followed(srv):
    status, _, body = request(srv, "/api/raw?path=readme_link")
    assert status == 200
    assert body == b"# Title\n"
    assert request(srv, "/api/list?path=docs_link")[0] == 200


@pytest.fixture
def fake_proc(root, monkeypatch):
    """A directory inside the root that the server treats as /proc."""
    proc = root.resolve() / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self" / "environ").write_text("AWS_SECRET=abc\n")
    os.symlink("proc/self/environ", root / "env_link")
    monkeypatch.setattr(fsb, "PSEUDO_FS_ROOTS", (proc,))
    return proc


@pytest.mark.parametrize(
    "url",
    [
        "/api/list?path=proc",
        "/api/list?path=proc/self",
        "/api/raw?path=proc/self/environ",
        "/api/stat?path=proc/self/environ",
        "/api/raw?path=env_link",
    ],
)
def test_pseudo_filesystems_are_forbidden(srv, fake_proc, url):
    status, _, body = request(srv, url)
    assert status == 403
    assert b"AWS_SECRET" not in body


def test_pseudo_filesystems_listed_as_blocked(srv, fake_proc):
    by_name = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    assert by_name["proc"]["blocked"] is True
    assert by_name["env_link"]["blocked"] is True
    assert by_name["env_link"]["target_type"] is None  # never inspected
    assert by_name["env_link"]["lang"] is None
    assert by_name["docs"]["blocked"] is False
    assert by_name["escape"]["blocked"] is True  # outside the root


def test_real_pseudo_filesystem_paths():
    assert fsb.is_pseudo_fs(Path("/proc/self/environ"))
    assert fsb.is_pseudo_fs(Path("/sys"))
    assert fsb.is_pseudo_fs(Path("/dev/null"))
    assert not fsb.is_pseudo_fs(Path("/devices"))
    assert not fsb.is_pseudo_fs(Path("/home/proc"))


def test_main_refuses_pseudo_filesystem_root(capsys):
    with pytest.raises(SystemExit) as exc:
        fsb.main(["/dev", "--no-browser"])
    assert exc.value.code == 2
    assert "pseudo-filesystem" in capsys.readouterr().err


def test_static_cannot_escape_static_dir(srv):
    for path in [
        "/static/../server.py",
        "/static/%2e%2e/server.py",
        "/static/..%2fserver.py",
    ]:
        status, _, body = request(srv, path)
        assert status in (403, 404)
        assert b"BIND_HOST" not in body


# /api/list


def test_list_root(srv):
    data = json_get(srv, "/api/list")
    assert data["path"] == ""
    names = [e["name"] for e in data["entries"]]
    assert names == sorted(names, key=str.lower)


def test_list_entry_fields(srv):
    by_name = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    tool = by_name["tool"]
    assert tool["type"] == "file"
    assert tool["exec"] is True
    assert tool["lang"] == "python"
    assert by_name["docs"]["type"] == "dir"
    assert by_name["docs"]["lang"] is None
    assert by_name[".venv"]["collapsed"] is True
    assert by_name[".venv"]["hidden"] == "dot"
    assert by_name["data.tsv"]["ext"] == ".tsv"
    for key in ("size", "mtime", "outside_root", "blocked", "target", "target_type"):
        assert key in tool


def test_list_symlinks(srv):
    by_name = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    assert by_name["escape"]["outside_root"] is True
    assert by_name["escape"]["target_type"] is None  # never inspected
    assert by_name["escape"]["lang"] is None
    assert by_name["docs_link"]["outside_root"] is False
    assert by_name["docs_link"]["target_type"] == "dir"
    assert by_name["readme_link"]["target_type"] == "file"
    assert by_name["readme_link"]["lang"] == "markdown"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_list_marks_gitignored(srv, root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("big.txt\n")
    by_name = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    assert by_name["big.txt"]["hidden"] == "gitignore"
    assert by_name["data.tsv"]["hidden"] is None


def test_list_subdir_and_file(srv):
    data = json_get(srv, "/api/list?path=docs/")
    assert data["path"] == "docs"
    assert [e["name"] for e in data["entries"]] == ["README.md"]
    assert request(srv, "/api/list?path=data.tsv")[0] == 400


def test_list_with_fifo_does_not_hang(srv, root):
    os.mkfifo(root / "pipe")
    by_name = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    assert by_name["pipe"]["type"] == "other"
    assert by_name["pipe"]["lang"] is None
    assert json_get(srv, "/api/stat?path=pipe")["binary"] is False
    assert request(srv, "/api/raw?path=pipe")[0] == 400


def test_list_unreadable_directory_is_403(srv, root):
    locked = root / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert request(srv, "/api/list?path=locked")[0] == 403
    finally:
        locked.chmod(0o755)


def test_unexpected_error_is_500(srv, monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(fsb, "list_dir", broken)
    status, headers, _ = request(srv, "/api/list")
    assert status == 500
    assert_security_headers(headers)
    assert "Input/output error" in capsys.readouterr().err


def test_list_normalizes_path(srv):
    assert json_get(srv, "/api/list?path=docs/./")["path"] == "docs"
    assert json_get(srv, "/api/list?path=docs/..")["path"] == ""


def test_api_responses_are_not_cached(srv):
    _, headers, _ = request(srv, "/api/list")
    assert headers["Cache-Control"] == "no-store"
    assert headers["Content-Type"] == "application/json"


# /api/stat


def test_stat_reports_binary(srv):
    assert json_get(srv, "/api/stat?path=blob.bin")["binary"] is True
    assert json_get(srv, "/api/stat?path=data.tsv")["binary"] is False
    assert json_get(srv, "/api/stat?path=docs")["binary"] is False


def test_stat_fields(srv):
    data = json_get(srv, "/api/stat?path=docs/README.md")
    assert data["name"] == "README.md"
    assert data["lang"] == "markdown"
    assert data["size"] == 8


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_stat_agrees_with_list_on_gitignore(srv, root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("big.txt\n")
    listed = {e["name"]: e for e in json_get(srv, "/api/list")["entries"]}
    stat = json_get(srv, "/api/stat?path=big.txt")
    assert stat["hidden"] == listed["big.txt"]["hidden"] == "gitignore"


def test_stat_normalizes_path(srv, root):
    assert json_get(srv, "/api/stat?path=docs/..")["name"] == root.name
    assert json_get(srv, "/api/stat?path=docs/./README.md")["name"] == "README.md"


def test_stat_outside_root_is_forbidden(srv):
    assert request(srv, "/api/stat?path=escape")[0] == 403


# /api/raw: untrusted content


def test_raw_is_sandboxed(srv):
    _, headers, _ = request(srv, "/api/raw?path=data.tsv")
    assert headers["Content-Security-Policy"] == "sandbox"
    assert headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "name", ["page.html", "pic.svg", "app.js", "docs/README.md", "data.tsv"]
)
def test_active_and_text_types_served_as_plain_text(srv, name):
    _, headers, _ = request(srv, f"/api/raw?path={name}")
    assert headers["Content-Type"] == "text/plain; charset=utf-8"


def test_images_keep_their_type(srv):
    _, headers, _ = request(srv, "/api/raw?path=pic.png")
    assert headers["Content-Type"] == "image/png"


def test_unknown_binary_is_octet_stream(srv):
    _, headers, _ = request(srv, "/api/raw?path=blob.bin")
    assert headers["Content-Type"] == "application/octet-stream"


@pytest.mark.parametrize("name", ["LICENSE", "pyproject.toml", "uv.lock", "x.json"])
def test_text_of_unknown_or_non_text_type_is_plain_text(srv, root, name):
    """Browsers download application/octet-stream instead of showing it."""
    (root / name).write_text("MIT License\n" + "<script>alert(1)</script>\n")
    _, headers, _ = request(srv, f"/api/raw?path={name}")
    assert headers["Content-Type"] == "text/plain; charset=utf-8"


def test_raw_body_is_whole_after_sniffing(srv, root):
    data = "x" * 10000 + "\n"
    (root / "NOTES").write_text(data)
    assert request(srv, "/api/raw?path=NOTES")[2] == data.encode()


def test_download_is_attachment_and_uncapped(srv):
    _, headers, body = request(srv, "/api/raw?path=big.txt&download=1&max_bytes=10")
    assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''big.txt"
    assert len(body) == 5000


def test_preview_is_not_attachment(srv):
    _, headers, _ = request(srv, "/api/raw?path=data.tsv")
    assert "Content-Disposition" not in headers


# /api/raw: size cap


def test_max_bytes_truncates(srv):
    _, headers, body = request(srv, "/api/raw?path=big.txt&max_bytes=100")
    assert body == b"x" * 100
    assert headers["X-Fsb-Truncated"] == "1"
    assert headers["X-Fsb-Size"] == "5000"


def test_max_bytes_zero_means_all(srv):
    _, headers, body = request(srv, "/api/raw?path=big.txt&max_bytes=0")
    assert len(body) == 5000
    assert headers["X-Fsb-Truncated"] == "0"


def test_default_cap_is_2_mib(srv, root):
    (root / "huge.txt").write_bytes(b"y" * (fsb.DEFAULT_MAX_BYTES + 10))
    _, headers, body = request(srv, "/api/raw?path=huge.txt")
    assert len(body) == fsb.DEFAULT_MAX_BYTES
    assert headers["X-Fsb-Truncated"] == "1"


@pytest.mark.parametrize("value", ["-1", "abc"])
def test_bad_max_bytes(srv, value):
    assert request(srv, f"/api/raw?path=big.txt&max_bytes={value}")[0] == 400


def test_raw_of_directory_is_400(srv):
    assert request(srv, "/api/raw?path=docs")[0] == 400


# /site/: pages opened in their own tab


def test_page_redirects_to_site_url(srv):
    status, headers, _ = request(srv, "/api/page?path=docs/a%20b.html")
    assert status == 404  # missing file: nothing to open
    status, headers, _ = request(srv, "/api/page?path=page.html")
    assert status == 302
    assert headers["Location"] == f"/site/{srv.site_cap}/page.html"


def test_page_of_directory_is_400(srv):
    assert request(srv, "/api/page?path=docs")[0] == 400


def test_site_cap_is_its_own_secret(srv):
    assert srv.site_cap not in (srv.token, srv.session)


@pytest.mark.parametrize("cap", ["", "wrong", "TOKEN", "SESSION"])
def test_site_needs_the_cap(srv, cap):
    cap = {"TOKEN": srv.token, "SESSION": srv.session}.get(cap, cap)
    status, _, body = request(srv, f"/site/{cap}/data.tsv")
    assert status == 403
    assert b"a\tb" not in body


def test_site_needs_no_cookie(srv):
    """A sandboxed page's requests come without the SameSite cookie."""
    status, _, body = request(srv, site(srv, "data.tsv"), cookie=False)
    assert status == 200
    assert body == b"a\tb\n1\t2\n"


def test_site_checks_host(srv):
    url = site(srv, "data.tsv")
    assert request(srv, url, cookie=False, host="evil.example")[0] == 403


def test_site_is_sandboxed_and_loads_only_from_this_server(srv):
    _, headers, _ = request(srv, site(srv, "page.html"))
    origin = f"http://127.0.0.1:{srv.port}"
    directives = csp_directives(headers["Content-Security-Policy"])
    assert directives.pop("sandbox") == []
    assert directives.pop("default-src") == ["'none'"]
    assert "script-src" not in directives
    for name, sources in directives.items():
        assert set(sources) <= {origin, "'none'", "'unsafe-inline'", "data:"}, name
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"


def test_site_csp_origin_follows_host_port(srv):
    """Through an SSH tunnel the browser names the forwarded port."""
    _, headers, _ = request(srv, site(srv, "page.html"), host="localhost:9999")
    assert "img-src http://localhost:9999 " in headers["Content-Security-Policy"]


def test_site_csp_origin_ignores_junk_port(srv):
    host = "127.0.0.1:1; script-src *"
    _, headers, _ = request(srv, site(srv, "page.html"), host=host)
    csp = headers["Content-Security-Policy"]
    assert "script-src" not in csp
    assert f"http://127.0.0.1:{srv.port}" in csp


def test_site_allows_cross_origin_loads(srv):
    """The page's origin is opaque, so same-origin CORP would block its CSS."""
    _, headers, _ = request(srv, site(srv, "page.html"))
    assert headers["Cross-Origin-Resource-Policy"] == "cross-origin"


@pytest.mark.parametrize(
    "name, ctype",
    [
        ("page.html", "text/html"),
        ("style.css", "text/css"),
        ("pic.svg", "image/svg+xml"),
        ("pic.png", "image/png"),
        ("app.js", "text/plain; charset=utf-8"),
        ("data.tsv", "text/plain; charset=utf-8"),
    ],
)
def test_site_content_types(srv, root, name, ctype):
    (root / "style.css").write_text("body { color: red }\n")
    _, headers, _ = request(srv, site(srv, name))
    assert headers["Content-Type"] == ctype


def test_site_directory_serves_index(srv, root):
    (root / "docs" / "index.html").write_text("<p>index</p>\n")
    status, headers, _ = request(srv, site(srv, "docs"))
    assert status == 302
    assert headers["Location"] == site(srv, "docs/")
    status, _, body = request(srv, site(srv, "docs/"))
    assert status == 200
    assert body == b"<p>index</p>\n"


def test_site_decodes_path(srv, root):
    (root / "a b.html").write_text("<p>x</p>\n")
    assert request(srv, site(srv, "a%20b.html"))[0] == 200


@pytest.mark.parametrize("rel", ["escape", "escape_dir/secret.txt", "../secret.txt"])
def test_site_is_confined(srv, rel):
    lines = [f"GET {site(srv, rel)} HTTP/1.1", f"Host: 127.0.0.1:{srv.port}"]
    status, _, body = raw_request(srv, lines)
    assert status == 403
    assert SECRET.encode() not in body


def test_site_pseudo_filesystem_is_forbidden(srv, fake_proc):
    assert request(srv, site(srv, "env_link"))[0] == 403


# Static and routing


def test_index_and_static_assets(srv):
    status, headers, body = request(srv, "/")
    assert status == 200
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert b"/static/app.js" in body
    _, headers, _ = request(srv, "/static/app.js")
    assert headers["Content-Type"] == "text/javascript; charset=utf-8"


def test_index_assets_exist_and_are_csp_clean(srv):
    """Every asset index.html names is served, and nothing is inline (the
    app CSP has no 'unsafe-inline', so inline code would silently not run)."""
    _, _, body = request(srv, "/")
    html = body.decode()
    refs = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
    assert "/static/app.js" in refs
    for ref in refs:
        assert request(srv, ref)[0] == 200, ref
    assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html)
    assert "<style" not in html
    assert not re.search(r"\s(style|on\w+)=", html)


def test_unknown_route_is_404(srv):
    assert request(srv, "/nope")[0] == 404


def test_config_keys_default_to_built_in_keymap(srv):
    assert json_get(srv, "/api/config")["keys"] == default_keymap()


def test_config_root_is_absolute_root(srv, root):
    assert json_get(srv, "/api/config")["root"] == str(root)


def test_config_root_keeps_symlinks_and_normalizes(tmp_path, monkeypatch):
    real = tmp_path / "real"
    (real / "sub").mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    monkeypatch.chdir(tmp_path)
    httpd = fsb.make_server(Path("link/sub/.."), 0)
    try:
        assert httpd.launch_root == tmp_path / "link"
        assert httpd.root == real.resolve()
    finally:
        httpd.server_close()


# CLI


def test_hostname_of():
    assert fsb.hostname_of("LocalHost:8080") == "localhost"
    assert fsb.hostname_of("[::1]:8080") == "[::1]"
    assert fsb.hostname_of("[::1") == ""


def test_main_rejects_non_directory(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        fsb.main([str(tmp_path / "nope"), "--no-browser"])
    assert exc.value.code == 2
    assert "not a directory" in capsys.readouterr().err


def test_main_rejects_bad_keymap(tmp_path, config_home, capsys):
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text('nope = ["x"]\n')
    with pytest.raises(SystemExit) as exc:
        fsb.main([str(tmp_path), "--no-browser"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "bad keymap" in err
    assert "nope" in err


def test_write_keys_creates_config(config_home, capsys):
    fsb.main(["--write-keys"])
    path = config_home / "fsb" / "keys.toml"
    assert path.read_text() == config_text()
    assert str(path) in capsys.readouterr().out


def test_write_keys_refuses_to_overwrite(config_home, capsys):
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text("mine\n")
    with pytest.raises(SystemExit) as exc:
        fsb.main(["--write-keys"])
    assert exc.value.code == 1
    assert "--force" in capsys.readouterr().err
    assert path.read_text() == "mine\n"


def test_write_keys_force_overwrites(config_home):
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text("mine\n")
    fsb.main(["--write-keys", "--force"])
    assert path.read_text() == config_text()


def test_tunnel_hint_names_port_and_token(srv, capsys):
    fsb.print_tunnel_hint(srv)
    out = capsys.readouterr().out
    assert f"ssh -L {srv.port}:localhost:{srv.port}" in out
    assert f"http://localhost:{srv.port}/?token={srv.token}" in out


def test_no_browser_on_linux_without_display(monkeypatch):
    monkeypatch.setattr(fsb.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert not fsb.can_open_browser()
    monkeypatch.setenv("DISPLAY", ":0")
    assert fsb.can_open_browser()


# Helpers


def assert_security_headers(headers):
    assert headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"


def site(srv, rel):
    return f"/site/{srv.site_cap}/{rel}"


def csp_directives(csp):
    directives = {}
    for part in csp.split(";"):
        name, *sources = part.split()
        directives[name] = sources
    return directives


def request(srv, path, method="GET", cookie=True, host=None, headers=None):
    """Send one request; return (status, headers, body)."""
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    hdrs = {"Host": f"127.0.0.1:{srv.port}" if host is None else host}
    if cookie:
        hdrs["Cookie"] = f"fsb_{srv.port}={srv.session}"
    hdrs.update(headers or {})
    try:
        conn.request(method, path, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, resp.headers, resp.read()
    finally:
        conn.close()


def raw_request(srv, lines, cookie=False):
    """Send hand-written request lines (for malformed headers)."""
    if cookie:
        lines = [*lines, f"Cookie: fsb_{srv.port}={srv.session}"]
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    try:
        conn.connect()
        conn.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        resp = http.client.HTTPResponse(conn.sock)
        resp.begin()
        return resp.status, resp.headers, resp.read()
    finally:
        conn.close()


def json_get(srv, path):
    status, _, body = request(srv, path)
    assert status == 200, body
    return json.loads(body)
