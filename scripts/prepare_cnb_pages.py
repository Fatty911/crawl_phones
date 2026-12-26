"""Deploy the verified CNB archive without rebuilding or rewriting its payload."""
import argparse
import csv
import hashlib
from http.client import HTTPException
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import time
import urllib.parse
import urllib.request
import zipfile

if __package__:
    from .cars_data_core import stream_digest
else:
    import sys
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from cars_data_core import stream_digest


def safe_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"invalid relative path: {value!r}")
    parsed = urllib.parse.urlsplit(value)
    decoded = urllib.parse.unquote(parsed.path)
    path = PurePosixPath(decoded)
    if parsed.scheme or parsed.netloc or path.is_absolute() or ":" in decoded:
        raise ValueError(f"non-local path: {value!r}")
    if "\\" in decoded or ".." in path.parts or not path.parts:
        raise ValueError(f"path traversal: {value!r}")
    return path


def file_references(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from file_references(child)
    elif isinstance(value, list):
        for child in value:
            yield from file_references(child)
    else:
        raise ValueError("manifest files must contain relative path strings")


def prepare(archive, expected_manifest, site):
    site = Path(site)
    if site.exists():
        raise ValueError(f"destination must not exist: {site}")
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        seen = set()
        for entry in members:
            path = safe_path(entry.filename)
            mode = entry.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise ValueError(f"non-regular ZIP member: {entry.filename}")
            if path in seen:
                raise ValueError(f"duplicate ZIP member: {entry.filename}")
            seen.add(path)
        site.mkdir(parents=True)
        for entry in members:
            target = site.joinpath(*safe_path(entry.filename).parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, target.open("xb") as destination:
                    shutil.copyfileobj(source, destination)
    staged = site / "data" / "manifest.json"
    if staged.read_bytes() != Path(expected_manifest).read_bytes():
        raise ValueError("archive manifest differs from Release manifest asset")
    manifest = json.loads(staged.read_bytes())
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    if not (site / "index.html").is_file():
        raise ValueError("site index.html is missing")
    files = manifest.get("files", {})
    inventory = isinstance(files, dict) and bool(files) and all(
        isinstance(metadata, dict) and "sha256" in metadata
        for metadata in files.values()
    )
    references = list(files) if inventory else list(file_references(files))
    if not references and not any(path.name != "manifest.json" for path in (site / "data").glob("*.json")):
        raise ValueError("manifest has no data files")
    for reference in references:
        target = site.joinpath(*safe_path(reference).parts)
        if not target.is_file():
            raise ValueError(f"manifest references missing file: {reference}")
        if inventory:
            import hashlib
            if hashlib.sha256(target.read_bytes()).hexdigest() != files[reference]["sha256"]:
                raise ValueError(f"manifest checksum mismatch: {reference}")
    print(f"verified CNB site: {len(members)} archive members, {len(references)} references")


def phone_inventory(site):
    site = Path(site)
    manifest = json.loads((site / "data/manifest.json").read_bytes())
    files = manifest["files"]
    if files.get("latestJson") != "data/latest.json" or not isinstance(files.get("latestCsv"), str):
        raise ValueError("missing phone data references")
    rows = json.loads((site / files["latestJson"]).read_bytes())
    if not isinstance(rows, list) or len(rows) < 10 or manifest.get("rowCount") != len(rows):
        raise ValueError("phone rowCount mismatch")
    for label, count in manifest.get("sourceCounts", {}).items():
        actual = sum(label in str(row.get("数据来源", "")).split("+") or label == row.get("验证状态") for row in rows)
        if actual != count:
            raise ValueError(f"phone count mismatch for {label}: {actual} vs {count}")
    with (site / safe_path(files["latestCsv"])).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if "型号" not in (reader.fieldnames or []) or sum(1 for _ in reader) != len(rows):
            raise ValueError("CSV and JSON row counts differ")
    assets = ["data/manifest.json", *file_references(files)]
    assets.extend(name for name in ("app.js", "catalogue.js", "phone-core.js", "filter_conditions.json", "styles.css")
                  if (site / name).is_file())
    inventory = {}
    for name in assets:
        path = safe_path(name)
        if str(path) != name or "?" in name or "#" in name:
            raise ValueError("invalid data asset name")
        with (site / path).open("rb") as handle:
            digest, size = stream_digest(handle)
        if not 0 < size <= 128 * 1024 * 1024:
            raise ValueError(f"invalid asset size: {name}")
        inventory[name] = digest, size
    return inventory


def verify(site, page_url, attempts=12, interval=10):
    inventory = phone_inventory(site)
    base = page_url.rstrip("/") + "/"
    for attempt in range(1, attempts + 1):
        try:
            for name, (expected, size) in inventory.items():
                url = urllib.parse.urljoin(base, urllib.parse.quote(name))
                request = urllib.request.Request(
                    url + "?cnb_verify=" + str(time.time_ns()),
                    headers={"User-Agent": "Mozilla/5.0 CNB-Pages-Verification",
                             "Cache-Control": "no-cache", "Pragma": "no-cache"},
                )
                actual = hashlib.sha256()
                remaining = size
                with urllib.request.urlopen(request, timeout=30) as response:
                    while block := response.read(min(1024 * 1024, remaining + 1)):
                        remaining -= len(block)
                        if remaining < 0:
                            break
                        actual.update(block)
                if remaining != 0 or actual.hexdigest() != expected:
                    raise ValueError(f"stale or corrupted asset: {name}")
            print(f"deployed manifest and {len(inventory)-1} assets match verified payload byte-for-byte")
            return
        except (OSError, ValueError, HTTPException, EOFError) as exc:
            print(f"Pages readback attempt {attempt}/{attempts}: {exc}")
        if attempt < attempts:
            time.sleep(interval)
    raise ValueError("deployed manifest did not match verified CNB payload")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--manifest")
    parser.add_argument("--verify-url")
    parser.add_argument("--attempts", type=int, default=12)
    args = parser.parse_args()
    if args.verify_url:
        verify(args.site, args.verify_url, attempts=args.attempts)
    elif args.archive and args.manifest:
        prepare(args.archive, args.manifest, args.site)
    else:
        parser.error("provide --archive and --manifest, or --verify-url")


if __name__ == "__main__":
    main()
