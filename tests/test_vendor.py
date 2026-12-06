"""The vendored front-end files match SHA256SUMS (see scripts/vendor.py)."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "vendor.py"


@pytest.fixture(scope="module")
def vendor():
    spec = importlib.util.spec_from_file_location("vendor", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_vendored_files_match_sums(vendor):
    assert vendor.check(vendor.VENDOR_DIR) == []


def test_every_package_has_a_license(vendor):
    for pkg in vendor.PACKAGES:
        pkg_dir = vendor.VENDOR_DIR / pkg["name"]
        assert (pkg_dir / "LICENSE").is_file()
        for bundled in pkg.get("bundles", []):
            assert (pkg_dir / "licenses" / bundled["name"] / "LICENSE").is_file()


def test_check_reports_changed_missing_and_extra_files(vendor, tmp_path):
    (tmp_path / "a.js").write_text("a")
    (tmp_path / "b.js").write_text("b")
    vendor.write_sums(tmp_path)
    (tmp_path / "a.js").write_text("tampered")
    (tmp_path / "b.js").unlink()
    (tmp_path / "c.js").write_text("c")
    assert vendor.check(tmp_path) == [
        "missing: b.js",
        "not in SHA256SUMS: c.js",
        "changed: a.js",
    ]
