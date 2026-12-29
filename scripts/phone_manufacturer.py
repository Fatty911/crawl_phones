import hashlib
import json
import re
import sys
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import zip_longest
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlsplit

import requests

if __package__:
    from . import phone_brand_extra, phone_brand_mi, phone_brand_oppo, phone_brand_vivo
    from .merge_phones import family_key, version_key
else:
    import phone_brand_extra, phone_brand_mi, phone_brand_oppo, phone_brand_vivo
    from merge_phones import family_key, version_key


SETTINGS = json.loads((Path(__file__).resolve().parents[1] / "config/phone_brand_checks.json").read_bytes())
ADAPTERS = {**dict.fromkeys(("苹果", "小米", "红米", "魅族"), phone_brand_mi),
            **dict.fromkeys(("三星", "摩托罗拉", "努比亚"), phone_brand_extra),
            **dict.fromkeys(("华为", "OPPO", "一加", "真我"), phone_brand_oppo),
            **dict.fromkeys(("vivo", "iQOO", "荣耀"), phone_brand_vivo)}
FIELDS = {
    "机身宽度": r"\d{2,3}(?:\.\d+)?mm", "机身重量": r"\d{2,3}(?:\.\d+)?g",
    "屏幕尺寸": r"\d{1,2}(?:\.\d+)?英寸", "屏幕分辨率": r"\d{3,4}x\d{3,4}",
    "屏幕刷新率": r"\d{2,3}Hz", "电池": r"[1-9]\d{3,4}mAh", "无线充电": r"[1-9]\d{0,2}W",
    "有线充电": r"[1-9]\d{0,2}W", "NFC": r"支持|不支持", "指纹识别": r"[\u4e00-\u9fff0-9D]{1,16}指纹",
    "处理器": r"[\w .+®-]{1,64}", "内存类型": r"LPDDR[\w. -]{1,24}", "存储类型": r"(?:UFS|eMMC)[\d.]{1,8}",
}
_STORAGE = r"(?:\d+\s*(?:GB?)?\s*[+/]\s*\d+\s*[GT]B?|\d+\s*[GT]B)"
CAPACITY = re.compile(rf"(?:\s*\({_STORAGE}\)|\s+{_STORAGE})$", re.I)


def model_name(row):
    return CAPACITY.sub("", unicodedata.normalize("NFKC", str(row.get("型号") or "")).strip()).strip()


def eligible_urls(brand, model):
    if brand not in ADAPTERS or not model or len(model) > 100:
        return []
    urls = ADAPTERS[brand].urls(brand, model)
    return [url for url in urls if urlsplit(url).netloc in SETTINGS["sources"][brand]
            and url.startswith("https://") and not re.search(r"[\s\\?#]|\.\.", url)]


def candidates(rows, history):
    grouped = {}
    for row in rows:
        status, brand = row.get("验证状态", ""), row.get("品牌")
        if status != "单源" and not status.endswith("差异") and not row.get("字段证据", {}).get("版本核对"):
            continue
        model = model_name(row)
        if not eligible_urls(brand, model):
            continue
        family = family_key(row)
        if not family or family != row.get("型号键") or family_key({"品牌":brand, "型号":model}) != family:
            continue
        group = grouped.setdefault(family, {"brand": brand, "model": model, "conflict": 0, "single": 0, "versions": set()})
        group["single"] += status == "单源"
        group["conflict"] += status.endswith("差异")
        if row.get("版本键") and version_key(row) == row["版本键"]:
            group["versions"].add(row["版本键"])
    queues = defaultdict(list)
    for family, group in grouped.items():
        queues[group["brand"]].append(family)
    for keys in queues.values():
        keys.sort(key=lambda k: (history.get(k, ""), -len(grouped[k]["versions"]), k))
    layers = []
    for keys in queues.values():
        pairs = []
        for age in sorted({history.get(k, "") for k in keys}):
            subset = [k for k in keys if history.get(k, "") == age]
            dispute = sorted((k for k in subset if grouped[k]["conflict"]), key=lambda k: -grouped[k]["conflict"])
            single = sorted((k for k in subset if not grouped[k]["conflict"]), key=lambda k: -grouped[k]["single"])
            pairs.extend(k for pair in zip_longest(dispute, single) for k in pair if k)
        layers.append(pairs)
    schedule = [k for level in zip_longest(*layers) for k in level if k]
    return [(key, grouped[key]["brand"], grouped[key]["model"]) for key in schedule]


def valid_fields(fields):
    return {k: v for k, v in fields.items() if k in FIELDS and isinstance(v, str) and re.fullmatch(FIELDS[k], v, re.I)}


def valid_proof(key, proof, now, days):
    try:
        brand, model, url = proof["brand"], proof["model"], proof["url"]
        age = now - datetime.fromisoformat(proof["checkedAt"])
        variants = proof["variants"]
        return (timedelta() <= age < timedelta(days=days)
                and key == family_key({"品牌": brand, "型号": model})
                and url in eligible_urls(brand, model) and re.fullmatch("[0-9a-f]{64}", proof["sha256"])
                and bool(proof["fields"]) and valid_fields(proof["fields"]) == proof["fields"]
                and isinstance(variants, list) and len(variants) <= 64
                and all(re.fullmatch(r"(?:[1-9]\d?\+)?[1-9]\d{0,3}", item) for item in variants))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def read_model(brand, model, fetch, now, deadline, only=None):
    adapter = ADAPTERS[brand]
    reason = "unconfirmed"
    for url in eligible_urls(brand, model):
        if only is not None and url != only:
            continue
        def get(link):
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError
            return fetch({"url": link}, min(10, seconds))
        try:
            body = get(url)
            extra = {}
            if brand in ("小米", "红米"):
                for _ in range(2):
                    links = adapter.followup(brand, model, url, body, extra)
                    if not links:
                        break
                    link = links[0]
                    if not re.fullmatch(r"https://mishop-pc\.cnbj1\.mi-fds\.com/mishop-pc/production/mishop_pc/"
                                        r"(?:src/pages/)?[a-z0-9-]+/specs/(?:index\.html|entry-\d{13}\.js)", link):
                        raise ValueError("invalid official specification asset")
                    extra[link] = get(link)
            parsed = (adapter.parse_followup(brand, model, url, body, extra) if extra
                      else adapter.parse(brand, model, url, body))
            if parsed and valid_fields(parsed["fields"]):
                digest = hashlib.sha256(body)
                for data in extra.values():
                    digest.update(data)
                return {"brand":brand, "model":model, "url":url, "checkedAt":now.isoformat(),
                        "sha256":digest.hexdigest(), "variants":sorted(set(parsed["variants"])),
                        "fields":valid_fields(parsed["fields"])}, ""
            reason = "unconfirmed"
        except (requests.RequestException, TimeoutError):
            reason = "unavailable"
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
            reason = "unconfirmed"
    return None, reason


def read_family(brand, model, fetch, now, deadline):
    pages = []
    reason = "unconfirmed"
    for url in eligible_urls(brand, model):
        proof, reason = read_model(brand, model, fetch, now, deadline, only=url)
        if proof:
            pages.append(proof)
            if brand not in ("三星", "摩托罗拉"):
                break
    return pages, "" if pages else reason


def valid_family(key, pages, now, days):
    return (isinstance(pages, list) and 0 < len(pages) <= 12
            and all(valid_proof(key, item, now, days) for item in pages)
            and len({item["url"] for item in pages}) == len(pages))


def collect(rows, history, fetch, now, mode="debug"):
    jobs = candidates(rows, history)[:SETTINGS["productionModels" if mode == "production" else "maxModels"]]
    results, todo = Queue(), Queue()
    deadline = time.monotonic() + SETTINGS["maxSeconds"]
    for job in jobs:
        todo.put(job)

    def work():
        while time.monotonic() < deadline:
            try:
                key, brand, model = todo.get_nowait()
            except Empty:
                return
            proof, reason = read_family(brand, model, fetch, now, deadline)
            results.put((key, proof, reason))

    for _ in range(min(4, len(jobs))):
        Thread(target=work, daemon=True).start()
    pending = {key:"budget" for key, _, _ in jobs}
    fresh = {}
    for _ in jobs:
        try:
            key, proof, reason = results.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            break
        if proof and valid_family(key, proof, now, 1):
            fresh[key] = proof
            del pending[key]
        else:
            pending[key] = reason or "unconfirmed"
    print("厂商参数页", len(jobs), "确认", len(fresh), "待核", len(pending), file=sys.stderr)
    return {"fresh":fresh, "pending":pending}


def validate(batch, now):
    fresh, pending = batch["fresh"], batch["pending"]
    if (not isinstance(fresh, dict) or not isinstance(pending, dict)
            or len(fresh) + len(pending) > SETTINGS["productionModels"] or fresh.keys() & pending.keys()
            or not all(valid_family(key, item, now, 2) for key,item in fresh.items())
            or not all(reason in ("unavailable","unconfirmed","budget") for reason in pending.values())):
        raise ValueError("invalid manufacturer batch")


def reconcile(rows, previous, batch, now):
    validate(batch, now)
    live = {r.get("型号键") for r in rows}
    history = {k:v for k,v in previous.get("history", {}).items() if k in live}
    for key in batch["fresh"].keys() | batch["pending"].keys():
        if key in live and batch["pending"].get(key) != "budget":
            history[key] = now.isoformat()
    proofs = {key:proof for key,proof in previous.get("proofs", {}).items()
              if key in live and batch["pending"].get(key) != "unconfirmed"
              and valid_family(key, proof, now, SETTINGS["cacheDays"])}
    proofs.update({key:proof for key,proof in batch["fresh"].items() if key in live})
    return {"history":history, "proofs":proofs, "pending":batch["pending"]}
