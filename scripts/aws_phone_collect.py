import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from phone_batch import CONFIG, ROOT, SHANGHAI, SOURCES, encode, validate_rows
from phone_manufacturer import collect as collect_manufacturers
from phone_observations import download, load_catalog, refresh


def verify_route(rules, proxies):
    if len(rules) != 1 or rules[0]["type"] != "Match":
        raise RuntimeError("expected the phone Mihomo catch-all rule")
    group = proxies[rules[0]["proxy"]]
    protocols = {"vless", "vmess", "hysteria2", "anytls", "trojan", "shadowsocks", "tuic"}
    if (group["type"] != "Fallback" or group["now"] not in group["all"]
            or not proxies[group["now"]]["alive"]
            or any(proxies[key]["type"].lower() not in protocols for key in group["all"])):
        raise RuntimeError("Mihomo must use an active airport node without a direct fallback")


def check_mihomo():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def read(key):
        with opener.open(CONFIG["controller"] + "/" + key, timeout=8) as response:
            return json.load(response)[key]
    verify_route(read("rules"), read("proxies"))


def source_batch(work, source, args):
    limits = CONFIG[args["mode"]]
    state = work / "crawl_state" / source
    cache = state / "json"
    cache.mkdir(parents=True)
    progress = state / "progress.json"
    previous = args["state"][source]
    progress.write_bytes(encode(previous["progress"]))
    before = {}
    for key, value in previous["cache"].items():
        if not re.fullmatch("[0-9]{1,12}", key):
            raise ValueError("unsafe cache key")
        path = cache / (key + ".json")
        path.write_bytes(encode(value))
        before[path] = path.stat().st_mtime_ns
    command = [sys.executable, "-B", f"scripts/crawl_{source}.py", "--step", "1", "--incremental", "--auto",
               "--time-limit", str(limits["secondsPerSource"]), "--max-phones", str(limits["rowsPerSource"])]
    if source == "zol":
        command.extend(["--max-pages", "0"])
    try:
        code = subprocess.run(command, cwd=work, stdin=subprocess.DEVNULL, stdout=sys.stderr,
                              timeout=limits["secondsPerSource"] + 60).returncode
    except subprocess.TimeoutExpired:
        code = 124
    rows = []
    try:
        updated = json.loads(progress.read_bytes())
        if not isinstance(updated, dict):
            raise ValueError("invalid progress")
        for path in sorted(cache.glob("*.json")):
            if path.stat().st_mtime_ns == before.get(path):
                continue
            item = json.loads(path.read_bytes())
            if str(item.get("id") or item.get("手机ID")) != path.stem:
                raise ValueError("cache key mismatch")
            rows.append(item)
        validate_rows(source, rows, args["tag"], args["mode"])
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        print(source, "discard invalid source output:", type(exc).__name__, file=sys.stderr)
        return [], 65, previous["progress"]
    return rows, code, updated


def collect(args, work):
    check_mihomo()
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        os.environ[key] = os.environ[key.lower()] = CONFIG["proxy"]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost,::1"
    baseline = work / "latest.json"
    baseline.write_bytes(encode(args["baseline"]))
    if args["gaps"]:
        (work / "phone-gaps.json").write_bytes(encode(args["gaps"]))
    os.environ["PHONE_PRIORITY_BASELINE"] = str(baseline)
    shutil.copytree(ROOT / "scripts", work / "scripts")
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        jobs = {source: pool.submit(source_batch, work, source, args) for source in SOURCES}
        entries = {entry["url"]: entry for entry in load_catalog().values()}
        fresh, pending = refresh(entries, 60, datetime.now(SHANGHAI), download)
        brand_checks = collect_manufacturers(args["baseline"], args.get("manufacturerHistory", {}),
                                             download, datetime.now(SHANGHAI), args["mode"])
        data = {"oem": {"fresh": fresh, "pending": pending, "manufacturer": brand_checks}}
        codes, progress = {}, {}
        for source, job in jobs.items():
            data[source], codes[source], progress[source] = job.result()
            print(source, "fresh:", len(data[source]), "exit:", codes[source], file=sys.stderr)
    check_mihomo()
    return {"data": data, "codes": codes, "progress": progress}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="phone-collection-") as directory:
        sys.stdout.buffer.write(encode(collect(json.load(sys.stdin), Path(directory))))
