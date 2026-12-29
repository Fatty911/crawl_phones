import argparse
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from download_verified_release import download_assets, select_release, uploaded_assets
from phone_batch import CONFIG, FILES, FORMAT, MANIFEST, ROOT, SOURCES, check, encode, fetch, result_tag, seal, start_time
from prepare_cnb_pages import phone_inventory, prepare
from publish_github_release import GitHub, file_hash

STATE = Path("/var/lib/crawl-phones")
PENDING = STATE / "pending"
CURSOR = STATE / "cursor.json"
MIRROR = STATE / "mirror.json"


def isolated_command(mode):
    properties = ["DynamicUser=yes", "ProtectHome=yes", "PrivateTmp=yes", "NoNewPrivileges=yes",
                  "IPAddressDeny=any", "IPAddressAllow=localhost", "RestrictAddressFamilies=AF_INET AF_INET6",
                  "MemoryMax=512M", "TasksMax=64", "CPUQuota=75%",
                  "RuntimeMaxSec=" + str(CONFIG[mode]["secondsPerSource"] + 110)]
    return ["systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--unit=crawl-phones-collector",
            "--setenv=TZ=Asia/Shanghai", *["--property=" + item for item in properties],
            "/usr/bin/python3", "-B", str(ROOT / "scripts/aws_phone_collect.py")]


def collect(api, mode):
    latest = select_release(api, allow_legacy=False)
    with tempfile.TemporaryDirectory(dir=STATE) as scratch:
        work = Path(scratch)
        download_assets(api, latest, ["verified-site.zip", "manifest.json"], work)
        site = work / "site"
        prepare(work / "verified-site.zip", work / "manifest.json", site)
        phone_inventory(site)
        gaps = site / "data/phone-gaps.json"
        previous = site / "data/phone_observations.json"
        history = json.loads(previous.read_bytes()).get("manufacturer", {}).get("history", {}) if previous.exists() else {}
        state = json.loads(CURSOR.read_bytes())
        tag = datetime.now(timezone.utc).strftime(FORMAT)
        payload = {"state": state, "mode": mode, "tag": tag, "baseline": json.loads((site / "data/latest.json").read_bytes()),
                   "manufacturerHistory": history, "gaps": json.loads(gaps.read_bytes()) if gaps.exists() else None}
        output = subprocess.run(isolated_command(mode), input=encode(payload), stdout=subprocess.PIPE, check=True)
        batch = json.loads(output.stdout)
        stage = work / "stage"
        stage.mkdir()
        digest = seal(stage, tag, ROOT.name, mode, batch["data"], batch["codes"])
        for source in SOURCES:
            state[source]["progress"] = batch["progress"][source]
            for row in batch["data"][source]:
                state[source]["cache"][str(row.get("id") or row.get("手机ID"))] = row
        (stage / "cursor.json").write_bytes(encode(state))
        (stage / "digest").write_text(digest)
        stage.rename(PENDING)
        print("sealed", tag, digest, flush=True)


def upload(api, folder, meta):
    tag = meta["tag"]
    version = api.get_release(tag)
    if not version:
        version = api.request("POST", "/releases", {"tag_name": tag, "target_commitish": meta["producer"],
                              "name": tag, "draft": True, "prerelease": True, "make_latest": "false"})
    if version["draft"]:
        if not version["prerelease"] or version["target_commitish"] != meta["producer"]:
            raise ValueError("conflicting AWS draft")
        allowed = FILES | {MANIFEST}
        existing = uploaded_assets(version)
        if not existing.keys() <= allowed or len(existing) != len(version["assets"]):
            raise ValueError("unexpected draft assets")
        for name in sorted(allowed):
            if name not in existing:
                api.upload(version, name, folder / name)
            elif existing[name].get("digest") != "sha256:" + file_hash(folder / name):
                raise ValueError("conflicting draft content")
        api.request("PATCH", f'/releases/{version["id"]}', {"draft": False, "prerelease": True, "make_latest": "false"})


def dispatch(api, workflow, inputs):
    api.request("POST", f"/actions/workflows/{workflow}/dispatches", {"ref": "main", "inputs": inputs})


def published_manifest(api, release, tag, digest):
    if release["prerelease"] or release["tag_name"] != result_tag(tag):
        raise ValueError("unexpected processed Release")
    with tempfile.TemporaryDirectory(dir=STATE) as scratch:
        download_assets(api, release, ["manifest.json"], Path(scratch))
        manifest = (Path(scratch) / "manifest.json").read_bytes()
    metadata = json.loads(manifest)
    if metadata["awsRawRelease"] != tag or metadata["awsManifestSha256"] != digest:
        raise ValueError("published provenance mismatch")
    return manifest


def wait_for_pages(api, tag, digest):
    expected = result_tag(tag)
    ready = api.get_release(expected)
    manifest = None
    if not ready or ready["draft"]:
        dispatch(api, CONFIG["processingWorkflow"], {"aws_raw_release": tag, "manifest_sha256": digest})
        print("processing dispatched", tag, flush=True)
    else:
        if select_release(api, allow_legacy=False)["tag_name"] != expected:
            raise ValueError("refusing a superseded Pages deployment")
        manifest = published_manifest(api, ready, tag, digest)
        dispatch(api, "cnb-pages.yml", {"release_tag": expected})
    for _ in range(90):
        time.sleep(15)
        try:
            if manifest is None:
                release = api.get_release(expected)
                if not release or release["draft"]:
                    continue
                manifest = published_manifest(api, release, tag, digest)
            url = CONFIG["pages"] + "data/manifest.json?aws=" + str(time.time_ns())
            with urllib.request.urlopen(url, timeout=10) as response:
                if response.read() == manifest:
                    print("Pages manifest verified", expected, flush=True)
                    return expected
        except (TimeoutError, urllib.error.URLError):
            continue
    raise TimeoutError("processing or Pages incomplete, retained pending batch")


def cnb(path, payload=None):
    token = None
    for line in Path("/root/.secrets/crawl-env.sh").read_text().splitlines():
        line = line.strip().removeprefix("export ")
        if line.startswith("CNB_AUTOFIX_TOKEN="):
            token = shlex.split(line.split("=", 1)[1])[0]
    if not token:
        raise ValueError("CNB mirror credential missing")
    url = "https://api.cnb.cool/" + CONFIG["mirror"] + "/-/build/" + path
    request = urllib.request.Request(url, data=encode(payload) if payload else None,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    request.add_unredirected_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def save_delivery(job):
    temp = MIRROR.with_suffix(".tmp")
    temp.write_bytes(encode(job))
    temp.replace(MIRROR)


def deliver(api):
    job = json.loads(MIRROR.read_bytes())
    release = result_tag(job["tag"])
    if select_release(api, allow_legacy=False)["tag_name"] != release:
        raise ValueError("refusing to mirror a superseded release")
    if job.get("sn"):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", job["sn"]):
            raise ValueError("invalid mirror job")
        status = cnb("status/" + job["sn"])["status"]
        print("CNB mirror", job["sn"], status, flush=True)
        if status == "success":
            MIRROR.unlink()
            return
        if status in {"pending", "running", "start", "queued", "preparing"}:
            return
    if job["attempts"] >= 6:
        raise RuntimeError("mirror retries exhausted, delivery retained")
    job["attempts"] += 1
    save_delivery(job)
    answer = cnb("start", {"branch": "main", "event": "api_trigger",
                           "env": {"PHONE_RELEASE": release}, "sync": False})
    job["sn"] = answer["sn"]
    save_delivery(job)
    print("CNB mirror requested", job["sn"], flush=True)


def expire_pending(now):
    if not PENDING.exists():
        return
    tag = json.loads((PENDING / MANIFEST).read_bytes())["tag"]
    if now - start_time(tag) >= timedelta(days=2):
        PENDING.rename(STATE / ("expired-" + tag))
        print("retained expired batch without advancing cursor", tag, flush=True)


def transfer(api, mode, resume_only):
    expire_pending(datetime.now(timezone.utc))
    if not PENDING.exists() and not resume_only:
        collect(api, mode)
    if PENDING.exists():
        digest = (PENDING / "digest").read_text()
        meta = json.loads((PENDING / MANIFEST).read_bytes())
        tag = meta["tag"]
        check(PENDING, tag, digest, meta["producer"])
        upload(api, PENDING, meta)
        with tempfile.TemporaryDirectory(dir=STATE) as scratch:
            fetch(api, Path(scratch), tag, digest)
        print("raw readback verified", tag, meta["counts"], flush=True)
        wait_for_pages(api, tag, digest)
        save_delivery({"tag": tag, "attempts": 0})
        temp = STATE / "next.json"
        temp.write_bytes((PENDING / "cursor.json").read_bytes())
        temp.replace(CURSOR)
        PENDING.rename(STATE / tag)
    if MIRROR.exists():
        try:
            deliver(api)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            print("CNB delivery retained for retry", type(exc).__name__, flush=True)
            raise SystemExit(75) from None


def run(mode, resume_only):
    import fcntl
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = subprocess.check_output(["gh", "auth", "token", "--hostname", "github.com"], text=True).strip()
        api = GitHub(CONFIG["repository"], token)
        transfer(api, mode, resume_only)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--resume-only", action="store_true")
    os.umask(0o077)
    args = parser.parse_args()
    run("debug" if args.debug else "production", args.resume_only)
