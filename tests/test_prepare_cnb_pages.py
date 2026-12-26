import hashlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import zipfile

import pytest

SPEC = importlib.util.spec_from_file_location(
    "cnb_pages_bridge", Path(__file__).resolve().parents[1] / "scripts" / "prepare_cnb_pages.py"
)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


def payload(tmp_path, files=None, extra=None):
    manifest = json.dumps({"updatedAt": "2026-01-02T03:04:05Z", "files": files or {"latestJson": "data/latest.json"}}).encode()
    expected = tmp_path / "manifest.json"
    expected.write_bytes(manifest)
    archive = tmp_path / "verified-site.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("index.html", "<html>verified</html>")
        bundle.writestr("data/manifest.json", manifest)
        bundle.writestr("data/latest.json", b"[]")
        if extra:
            entry, content = extra
            bundle.writestr(zipfile.ZipInfo(entry) if isinstance(entry, str) else entry, content)
    return archive, expected


def test_preserves_verified_bytes_and_timestamp(tmp_path):
    archive, expected = payload(tmp_path)
    bridge.prepare(archive, expected, tmp_path / "site")
    assert (tmp_path / "site/data/manifest.json").read_bytes() == expected.read_bytes()
    assert (tmp_path / "site/data/latest.json").read_bytes() == b"[]"


@pytest.mark.parametrize("name", ["../outside", "/absolute", "data/../../outside", "C:/outside", "data%5coutside", "%2e%2e/outside"])
def test_rejects_zip_traversal_before_extraction(tmp_path, name):
    archive, expected = payload(tmp_path, extra=(name, "unsafe"))
    with pytest.raises(ValueError):
        bridge.prepare(archive, expected, tmp_path / "site")
    assert not (tmp_path / "site").exists()


def test_rejects_zip_symlink(tmp_path):
    entry = zipfile.ZipInfo("data/link")
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    archive, expected = payload(tmp_path, extra=(entry, "../outside"))
    with pytest.raises(ValueError, match="non-regular"):
        bridge.prepare(archive, expected, tmp_path / "site")


@pytest.mark.parametrize("reference", ["data/missing.json", "../outside", "https://example.com/data.json"])
def test_rejects_invalid_manifest_reference(tmp_path, reference):
    archive, expected = payload(tmp_path, files={"latestJson": reference})
    with pytest.raises(ValueError):
        bridge.prepare(archive, expected, tmp_path / "site")


def test_rejects_release_manifest_mismatch(tmp_path):
    archive, expected = payload(tmp_path)
    expected.write_bytes(b"{}")
    with pytest.raises(ValueError, match="differs"):
        bridge.prepare(archive, expected, tmp_path / "site")


def test_supports_vps_checksum_inventory(tmp_path):
    archive, expected = payload(tmp_path, files={"data/latest.json": {"sha256": hashlib.sha256(b"[]").hexdigest(), "size": 2}})
    bridge.prepare(archive, expected, tmp_path / "site")


def test_rejects_vps_checksum_mismatch(tmp_path):
    archive, expected = payload(tmp_path, files={"data/latest.json": {"sha256": "0" * 64, "size": 2}})
    with pytest.raises(ValueError, match="checksum"):
        bridge.prepare(archive, expected, tmp_path / "site")


def phone_site(tmp_path):
    archive, expected = payload(tmp_path, {"latestJson":"data/latest.json", "latestCsv":"data/latest.csv"},
                                ("data/latest.csv", b"id\n"))
    site = tmp_path / "site"
    bridge.prepare(archive, expected, site)
    manifest = json.loads(expected.read_bytes())
    manifest.update(rowCount=10, sourceCounts={"CNMO":10})
    (site / "data/manifest.json").write_text(json.dumps(manifest))
    (site / "data/latest.json").write_text(json.dumps([{"型号":"A","数据来源":"CNMO"}]*10))
    (site / "data/latest.csv").write_text("型号\n" + "A\n"*10, encoding="utf-8-sig")
    return site


def test_verify_retries_stale_manifest(tmp_path, monkeypatch):
    site = phone_site(tmp_path)
    requests = []
    def fetch(request, timeout):
        requests.append(request)
        name = bridge.urllib.parse.urlsplit(request.full_url).path.lstrip("/")
        return io.BytesIO(b"{}" if len(requests) == 1 else (site / name).read_bytes())
    monkeypatch.setattr(bridge.urllib.request, "urlopen", fetch)
    monkeypatch.setattr(bridge.time, "sleep", lambda _: None)
    bridge.verify(site, "https://pages.example/", attempts=2)
    assert len(requests) == 4
    assert requests[0].get_header("User-agent")
    assert requests[0].get_header("Cache-control") == "no-cache"


@pytest.mark.parametrize("stale", ["data/manifest.json","data/latest.json","data/latest.csv","app.js"])
def test_verify_fails_for_permanent_mismatch(tmp_path, monkeypatch, stale):
    site = phone_site(tmp_path)
    (site / "app.js").write_bytes(b"new")
    def fetch(request, timeout):
        name = bridge.urllib.parse.urlsplit(request.full_url).path.lstrip("/")
        return io.BytesIO(b"old" if name == stale else (site / name).read_bytes())
    monkeypatch.setattr(bridge.urllib.request, "urlopen", fetch)
    with pytest.raises(ValueError, match="did not match"):
        bridge.verify(site, "https://pages.example/", attempts=1)


def test_verify_rejects_invalid_source_counts_and_missing_csv_rows(tmp_path):
    site = phone_site(tmp_path)
    (site / "data/latest.json").write_text(json.dumps([{"型号":"A"}]*10))
    with pytest.raises(ValueError,match="count mismatch"):
        bridge.phone_inventory(site)
    (site / "data/latest.json").write_text(json.dumps([{"型号":"A","数据来源":"CNMO"}]*10))
    (site / "data/latest.csv").write_text("型号\nA\n",encoding="utf-8")
    with pytest.raises(ValueError,match="CSV"):
        bridge.phone_inventory(site)
