#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Fetch the vendored front-end libraries into src/fsbrowse/static/vendor/.

Each package is pinned by version and by the npm registry's `integrity`
(SHA-512) for its tarball, so a tampered or substituted download fails.
The listed files are extracted, and SHA256SUMS records every vendored
file; `--check` (and the test suite) verify the tree against it offline.

To bump a package, change its version and tarball URL, copy the new
`dist.integrity` from https://registry.npmjs.org/PACKAGE/VERSION, run this
script, and commit the result. Nothing is fetched at install or run time.

A minified bundle that compiles in its dependencies drops their notices,
so list those dependencies under `bundles`: only their license files are
extracted, into PACKAGE/licenses/. On a bump, recheck the bundle's
`dependencies` in its package.json against that list.
"""

import argparse
import base64
import hashlib
import io
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parent.parent / "src/fsbrowse/static/vendor"
SUMS_NAME = "SHA256SUMS"
README_NAME = "README.md"

PACKAGES = [
    {
        "name": "highlight.js",
        "version": "11.12.0",
        "tarball": "https://registry.npmjs.org/@highlightjs/cdn-assets/-/"
        "cdn-assets-11.12.0.tgz",
        "integrity": "sha512-KvOKXODaiFmId9xaq3xc5xCL66wVLUuOngDbO9B/kewbFTqdGbn2nJxN"
        "hN3H5R1cgDTVj6R8vH0zgiNDEGjpDw==",
        "files": {
            # The "common" build, plus grammars lang.py uses that it lacks.
            "package/highlight.min.js": "highlight.min.js",
            "package/languages/awk.min.js": "languages/awk.min.js",
            "package/languages/dockerfile.min.js": "languages/dockerfile.min.js",
            "package/LICENSE": "LICENSE",
        },
    },
    {
        "name": "markdown-it",
        "version": "15.0.3",
        "tarball": "https://registry.npmjs.org/markdown-it/-/markdown-it-15.0.3.tgz",
        "integrity": "sha512-+Az7Ojz3iRGu8KYMvJ6xVhvrxP3eE+vEtJX75Ow88XBpcQNV/0lGX5Zy"
        "nIIBftREo4DC2jsveAMDaeltmm8QvQ==",
        "files": {
            "package/dist/browser/markdown-it.umd.min.js": "markdown-it.min.js",
            "package/LICENSE": "LICENSE",
        },
        # The UMD bundle compiles in these runtime dependencies, so their
        # notices ship too. The bundle does not record their versions; these
        # are the newest that satisfy markdown-it's ranges. Its sixth
        # dependency, argparse, is used only by its CLI and is not bundled.
        "bundles": [
            {
                "name": "entities",
                "version": "8.1.0",
                "tarball": "https://registry.npmjs.org/entities/-/entities-8.1.0.tgz",
                "integrity": "sha512-kxL7msIffSuh9aaFAMD7rxAIuTRMAHMeBtgHW2yUdWw732ZN"
                "h4MehkF2gdjvtdmikkaIP9bFDDJOPlsvm7avrA==",
                "files": {"package/LICENSE": "LICENSE"},
            },
            {
                "name": "linkify-it",
                "version": "6.1.0",
                "tarball": "https://registry.npmjs.org/linkify-it/-/"
                "linkify-it-6.1.0.tgz",
                "integrity": "sha512-wJ/TwpSDTLepCrQoYWYIExIKg5Zchex2Nn5yk2mFnB+6Ptdk"
                "HtyLx742md9csRjjOnGkKIS/RrbY7l8D6gT9Vw==",
                "files": {"package/LICENSE": "LICENSE"},
            },
            {
                "name": "mdurl",
                "version": "2.1.0",
                "tarball": "https://registry.npmjs.org/mdurl/-/mdurl-2.1.0.tgz",
                "integrity": "sha512-1+HBaOx0zi/dQWht8rNv9MYf9qqpqL/kxI0hXImU6Y547zM6"
                "Sni8BQibt7ifgMcYtQg41ao3Ivd6cnSM86inpg==",
                # Also carries Joyent's notice for code adapted from Node.
                "files": {"package/LICENSE": "LICENSE"},
            },
            {
                "name": "punycode.js",
                "version": "2.3.1",
                "tarball": "https://registry.npmjs.org/punycode.js/-/"
                "punycode.js-2.3.1.tgz",
                "integrity": "sha512-uxFIHU0YlHYhDQtV4R9J6a52SLx28BCjT+4ieh7IGbgwVJWO"
                "+km431c4yRlREUAsAmt/uMjQUyQHNEPf0M39CA==",
                "files": {"package/LICENSE-MIT.txt": "LICENSE"},
            },
            {
                "name": "uc.micro",
                "version": "3.0.0",
                "tarball": "https://registry.npmjs.org/uc.micro/-/uc.micro-3.0.0.tgz",
                "integrity": "sha512-U3PppEkleoTnIfi8BozMx3yju3qc/L6SwqWo2Sw+54PX+PX0"
                "q9I+r1Um5HCmqD7n9VDX5/v3vQH/AjA6deDdtw==",
                "files": {"package/LICENSE.txt": "LICENSE"},
            },
        ],
    },
    {
        "name": "tabulator",
        "version": "6.7.1",
        "tarball": "https://registry.npmjs.org/tabulator-tables/-/"
        "tabulator-tables-6.7.1.tgz",
        "integrity": "sha512-6CMy17XdemQaIdg1BOqD5K6nzF2xoD47eRNiBYJBK+QrLWji7sgu"
        "kyPjKXYrjRdWLwbGENdUsiAYJrNS3XeUfw==",
        # No runtime dependencies, so nothing is bundled.
        "files": {
            "package/dist/js/tabulator.min.js": "tabulator.min.js",
            "package/dist/css/tabulator.min.css": "tabulator.min.css",
            "package/LICENSE": "LICENSE",
        },
    },
]


# Entry point


def main(argv=None):
    args = parse_args(argv)
    if args.check:
        problems = check(VENDOR_DIR)
        for problem in problems:
            print(problem, file=sys.stderr)
        sys.exit(1 if problems else 0)
    fetch_all(VENDOR_DIR)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the vendored files against SHA256SUMS; fetch nothing",
    )
    return parser.parse_args(argv)


# Fetching


def fetch_all(vendor_dir: Path):
    """Download every package, verify it, and rewrite vendor_dir.

    A package's files go under NAME/; the notices of packages it bundles
    go under NAME/licenses/BUNDLED/.
    """
    contents = {}
    for pkg in PACKAGES:
        contents.update(fetch_package(pkg, Path(pkg["name"])))
        for bundled in pkg.get("bundles", []):
            dest_dir = Path(pkg["name"], "licenses", bundled["name"])
            contents.update(fetch_package(bundled, dest_dir))
    if vendor_dir.exists():
        shutil.rmtree(vendor_dir)
    for rel, body in contents.items():
        dest = vendor_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
    write_sums(vendor_dir)
    write_readme(vendor_dir)
    print(f"wrote {vendor_dir}")


def fetch_package(pkg: dict, dest_dir: Path) -> dict:
    """Return {path under vendor_dir: bytes} for one verified package."""
    print(f"fetching {pkg['name']} {pkg['version']}")
    data = download(pkg["tarball"])
    verify_integrity(data, pkg["integrity"], pkg["name"])
    files = extract(data, pkg["files"], pkg["name"])
    return {dest_dir / rel: body for rel, body in files.items()}


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read()


def verify_integrity(data: bytes, integrity: str, name: str):
    algo, _, expected = integrity.partition("-")
    actual = base64.b64encode(hashlib.new(algo, data).digest()).decode()
    if actual != expected:
        sys.exit(f"{name}: integrity mismatch: got {algo}-{actual}")


def extract(data: bytes, files: dict, name: str) -> dict:
    """Return {dest: bytes} for the listed members of a tarball."""
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member, dest in files.items():
            info = tar.getmember(member)
            if not info.isfile():
                sys.exit(f"{name}: {member} is not a regular file")
            out[dest] = tar.extractfile(info).read()
    return out


def write_sums(vendor_dir: Path):
    lines = [
        f"{sha256(path)}  {path.relative_to(vendor_dir).as_posix()}\n"
        for path in vendored_files(vendor_dir)
    ]
    (vendor_dir / SUMS_NAME).write_text("".join(lines))


def write_readme(vendor_dir: Path):
    rows = []
    for pkg in PACKAGES:
        rows.append(f"| {pkg['name']} | {pkg['version']} | {pkg['tarball']} |\n")
        for b in pkg.get("bundles", []):
            rows.append(
                f"| {b['name']} (bundled in {pkg['name']}) | {b['version']} "
                f"| {b['tarball']} |\n"
            )
    (vendor_dir / README_NAME).write_text(
        "# Vendored libraries\n\n"
        "Generated by `scripts/vendor.py`; do not edit by hand. Each package\n"
        "directory holds its license, and `licenses/` beneath it holds those\n"
        "of the packages its bundle compiles in. `SHA256SUMS` lists every\n"
        "file.\n\n"
        "| Package | Version | Source |\n| --- | --- | --- |\n" + "".join(rows)
    )


# Checking


def check(vendor_dir: Path) -> list[str]:
    """Problems with vendor_dir compared with its SHA256SUMS (empty if none)."""
    sums_path = vendor_dir / SUMS_NAME
    if not sums_path.is_file():
        return [f"missing {sums_path}"]
    expected = {}
    for line in sums_path.read_text().splitlines():
        digest, _, rel = line.partition("  ")
        expected[rel] = digest
    problems = []
    actual = {
        p.relative_to(vendor_dir).as_posix(): p for p in vendored_files(vendor_dir)
    }
    for rel in sorted(expected.keys() - actual.keys()):
        problems.append(f"missing: {rel}")
    for rel in sorted(actual.keys() - expected.keys()):
        problems.append(f"not in {SUMS_NAME}: {rel}")
    for rel in sorted(expected.keys() & actual.keys()):
        if sha256(actual[rel]) != expected[rel]:
            problems.append(f"changed: {rel}")
    return problems


# Utilities


def vendored_files(vendor_dir: Path) -> list[Path]:
    skip = {SUMS_NAME, README_NAME}
    return sorted(
        p
        for p in vendor_dir.rglob("*")
        if p.is_file() and p.relative_to(vendor_dir).as_posix() not in skip
    )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    main()
