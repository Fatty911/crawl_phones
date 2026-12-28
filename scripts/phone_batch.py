from collections import Counter
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from download_verified_release import download_assets, uploaded_assets
from merge_phones import guard_publish_rows, norm_rows, source_record
from phone_observations import collected_evidence, load_catalog
from publish_github_release import GitHub, file_hash

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/phone_collection.json").read_bytes())
SOURCES = {"zol": "中关村在线", "pconline": "太平洋电脑网", "cnmo": "CNMO"}
SHANGHAI = timezone(timedelta(hours=8))
FORMAT = "aws-raw-%Y%m%dT%H%M%SZ"
MANIFEST = "aws-raw-manifest.json"
FILES = {name + ".json" for name in (*SOURCES, "oem")}
LIMIT = 8 * 1024 * 1024


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def start_time(tag):
    if not re.fullmatch(r"aws-raw-[0-9]{8}T[0-9]{6}Z", tag):
        raise ValueError("invalid AWS batch tag")
    return datetime.strptime(tag, FORMAT).replace(tzinfo=timezone.utc)


def result_tag(tag):
    start_time(tag)
    return "cnb-data-" + tag.removeprefix("aws-raw-") + "-aws"


def validate_rows(source, rows, tag, mode):
    if not isinstance(rows, list) or len(rows) > CONFIG[mode]["rowsPerSource"]:
        raise ValueError("invalid batch size")
    seen = set()
    start = start_time(tag)
    for row in rows:
        record = source_record(SOURCES[source], row)
        identity = record["id"]
        observed = datetime.fromisoformat(row["crawl_time"])
        if not observed.tzinfo:
            observed = observed.replace(tzinfo=SHANGHAI)
        if (not re.fullmatch(r"[0-9]{1,12}", identity) or identity in seen or not record["url"]
                or not str(row.get("型号") or row.get("name") or "").strip()
                or (row.get("source") or row.get("数据来源")) != SOURCES[source]
                or not start <= observed <= start + timedelta(seconds=CONFIG[mode]["secondsPerSource"] + 120)):
            raise ValueError(f"invalid identity, origin or time for {source}")
        seen.add(identity)


def seal(folder, tag, commit, mode, data, codes):
    details = {}
    for name in sorted(FILES):
        payload = encode(data[name[:-5]])
        (folder / name).write_bytes(payload)
        details[name] = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
    counts = {key: len(data[key]) for key in SOURCES}
    manifest = {"schema": 1, "tag": tag, "producer": commit, "mode": mode, "counts": counts,
                "exitCodes": codes, "files": details}
    (folder / MANIFEST).write_bytes(encode(manifest))
    digest = file_hash(folder / MANIFEST)
    check(folder, tag, digest, commit)
    return digest


def check(folder, tag, digest, commit):
    start_time(tag)
    if not re.fullmatch("[0-9a-f]{40}", commit) or file_hash(folder / MANIFEST) != digest:
        raise ValueError("unexpected producer or manifest digest")
    meta = json.loads((folder / MANIFEST).read_bytes())
    if (meta["schema"] != 1 or meta["tag"] != tag or meta["producer"] != commit
            or meta["mode"] not in ("debug", "production") or set(meta["files"]) != FILES
            or meta["counts"].keys() != SOURCES.keys() or meta["exitCodes"].keys() != SOURCES.keys()):
        raise ValueError("invalid AWS manifest")
    for name, info in meta["files"].items():
        path = folder / name
        if not (0 < path.stat().st_size == info["size"] <= LIMIT and file_hash(path) == info["sha256"]):
            raise ValueError("invalid AWS asset: " + name)
        data = json.loads(path.read_bytes())
        if name == "oem.json":
            collected_evidence(data, load_catalog(), datetime.now(timezone.utc))
            continue
        key = name[:-5]
        validate_rows(key, data, tag, meta["mode"])
        if len(data) != meta["counts"][key] or type(meta["exitCodes"][key]) is not int:
            raise ValueError("inconsistent source counts or status")
    if not (meta["counts"]["zol"] or meta["counts"]["pconline"]):
        raise ValueError("no fresh primary source")
    return meta


def fetch(api, folder, tag, digest):
    start_time(tag)
    release = api.get_release(tag)
    if not release or release["draft"] or not release["prerelease"] or release["tag_name"] != tag:
        raise ValueError("expected published AWS prerelease")
    assets = uploaded_assets(release)
    if (set(assets) != FILES | {MANIFEST} or len(assets) != len(release["assets"])
            or any(asset["size"] > LIMIT for asset in assets.values())):
        raise ValueError("unexpected AWS assets")
    commit = api.request("GET", "/git/ref/tags/" + tag)["object"]["sha"]
    if release["target_commitish"] != commit:
        raise ValueError("AWS tag does not match producer")
    download_assets(api, release, sorted(assets), folder)
    return check(folder, tag, digest, commit)


def verify_order(tag, baseline):
    current = start_time(tag)
    if (current > datetime.now(timezone.utc) or current.astimezone(SHANGHAI).strftime("%Y%m%d") < baseline["date"]
            or (baseline.get("awsRawRelease") and current <= start_time(baseline["awsRawRelease"]))):
        raise ValueError("future, duplicate or stale batch")


def stage_sources(folder, tag, data):
    day = start_time(tag).astimezone(SHANGHAI).strftime("%Y%m%d")
    data.mkdir(parents=True, exist_ok=True)
    if any(data.glob("*_phones_*.json")):
        raise ValueError("unexpected previously staged phone data")
    usable = {}
    for key, label in SOURCES.items():
        rows = json.loads((folder / (key + ".json")).read_bytes())
        rows.sort(key=lambda row: str(row.get("上市时间") or ""), reverse=True)
        guarded = guard_publish_rows(norm_rows(rows, label), source=label)
        usable[key] = len(guarded)
        brands = Counter(row.get("品牌") or "未知" for row in guarded)
        print(label, "fresh", len(rows), "eligible", len(guarded), "brands", brands.most_common(10))
        (data / f"{key}_phones_{day}.json").write_bytes(encode(rows))
    if not (usable["zol"] or usable["pconline"]):
        raise ValueError("no publishable primary observations")
    return day


def main():
    tag, digest = os.environ["RAW_TAG"], os.environ["RAW_DIGEST"]
    assets = Path("/tmp/cnb-verified-baseline-assets")
    baseline = json.loads((assets / "manifest.json").read_bytes())
    verify_order(tag, baseline)
    folder = Path("raw-batch")
    api = GitHub(CONFIG["repository"], os.environ["GH_TOKEN"])
    meta = fetch(api, folder, tag, digest)
    subprocess.run(["git", "merge-base", "--is-ancestor", meta["producer"], os.environ["GITHUB_SHA"]], check=True)
    day = stage_sources(folder, tag, ROOT / "data")
    provenance = {"awsRawRelease": tag, "awsManifestSha256": digest, "producerCommit": meta["producer"],
                  "processorCommit": os.environ["GITHUB_SHA"], "freshCounts": meta["counts"],
                  "sourceExitCodes": meta["exitCodes"], "inputRelease": (assets / "selected-release.txt").read_text().strip()}
    (folder / "provenance.json").write_bytes(encode(provenance))
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
        print("MERGE_DATE=" + day, "PROCESSED_TAG=" + result_tag(tag), sep="\n", file=env)
    print(provenance)


if __name__ == "__main__":
    main()
