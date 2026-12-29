from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

if __package__:
    from . import phone_manufacturer
    from .merge_phones import SOURCE_HOSTS, version_key
else:
    import phone_manufacturer
    from merge_phones import SOURCE_HOSTS, version_key


CATALOG = Path(__file__).resolve().parents[1] / "config/phone_oem.json"
OFFICIAL = {"www.mi.com", "www.honor.com", "consumer.huawei.com", "www.oppo.com",
            "m.vivo.com.cn", "support.apple.com"}
FIELD_RULES = {
    "电池": (r"电池(?:容量)?([1-9]\d{3}|1\d{4})mAh(?:/\d+\.\d+Wh)?\(典型值\)|"
             r"典型容量:(\d{4})mAh|(?<!\d)(\d{4})mAh小米金沙江电池", "mAh"),
    "有线充电": (r"(?:有线快充|有线充电:手机支持最大超级快充|快速充电|充电规格)(\d{2,3})W", "W"),
    "无线充电": (r"(?:无线充电(?::支持)?|有线闪充&)(\d{2,3})W", "W"),
    "屏幕": (r"(?:屏幕尺寸|显示尺寸|尺寸\(英寸\)|XDR显示屏)(\d\.\d{1,2})英寸", "英寸"),
    "机身厚度": (r"厚度:?(\d{1,2}\.\d{1,2})(?:mm|毫米)", "mm"),
    "机身重量": (r"重量[:约](\d{3})(?:克|g)", "g"),
}


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def load_catalog():
    entries = json.loads(CATALOG.read_text(encoding="utf-8"))
    lookup = {}
    for entry in entries:
        parsed = urlsplit(entry["url"])
        if parsed.scheme != "https" or parsed.netloc not in OFFICIAL or not entry["anchors"]:
            raise ValueError("invalid manufacturer origin or identity")
        for model in entry["models"]:
            key = entry["brand"], compact(model).casefold()
            if key in lookup:
                raise ValueError(f"ambiguous manufacturer model {key}")
            lookup[key] = entry
    return lookup


def match_model(row, catalog):
    family, version = row.get("型号键"), row.get("版本键")
    if not family or not version or not version.startswith(family + "|"):
        return None
    name = compact(row.get("型号") or "").casefold()
    name = re.sub(r"\((?:\d+(?:gb)?[+/])?\d+[gt]b?\)$", "", name)
    entry = catalog.get((row.get("品牌"), name))
    if entry and version == version_key(row) and version[len(family) + 1:] in entry["variants"]:
        return entry
    return None


def parse_page(entry, body):
    page = BeautifulSoup(body.decode("utf-8"), "html.parser")
    if not page.title or compact(page.title.get_text()) != compact(entry["title"]):
        raise ValueError("model or market mismatch")
    for reference in page.select("sup, .item-left-labelNum"):
        reference.decompose()
    for node in page.select(".cc-product-content-container[data-value]"):
        node.string = node["data-value"]
    text = compact(page.get_text())
    if urlsplit(entry["url"]).hostname == "www.mi.com":
        text = compact(page.find("meta", attrs={"name": "keywords"})["content"])
    if not all(compact(anchor) in text for anchor in entry["anchors"]):
        raise ValueError("unconfirmed catalogue")
    fields = {}
    for key, (pattern, unit) in FIELD_RULES.items():
        values = {value for match in re.finditer(pattern, text) for value in match.groups() if value}
        if len(values) == 1:
            fields[key] = values.pop() + unit
    if not fields:
        raise ValueError("empty specifications")
    return {"url": entry["url"], "fields": fields, "sha256": hashlib.sha256(body).hexdigest(),
            "catalogue": hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest(),
            "model": entry["models"][0], "variants": entry["variants"],
            "variantSource": entry.get("variantSource", entry["url"])}


def download(entry, timeout):
    with requests.get(entry["url"], timeout=timeout, stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            response.raise_for_status()
            raise ValueError("unexpected redirect or empty response")
        body = bytearray()
        for chunk in response.iter_content(65536):
            body.extend(chunk)
            if len(body) > 2_000_000:
                raise ValueError("oversize manufacturer document")
        return body


def refresh(entries, budget, now, fetch):
    results = Queue()
    deadline = time.monotonic() + budget
    pending = {url: "budget" for url in entries}
    fresh = {}

    def read(url, entry):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            evidence = parse_page(entry, fetch(entry, min(8, remaining)))
            results.put((url, "", dict(evidence, checkedAt=now.isoformat())))
        except requests.HTTPError as exc:
            results.put((url, f"http_{getattr(exc.response, 'status_code', 'unknown')}", None))
        except (requests.Timeout, requests.ConnectionError, TimeoutError):
            results.put((url, "unavailable", None))
        except (ValueError, TypeError, KeyError, requests.RequestException):
            results.put((url, "unconfirmed", None))

    for url, entry in entries.items():
        if time.monotonic() < deadline:
            Thread(target=read, args=(url, entry), daemon=True).start()
    for _ in entries:
        try:
            url, reason, evidence = results.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            break
        if evidence:
            fresh[url] = evidence
            del pending[url]
        else:
            pending[url] = reason
    return fresh, pending


def valid_cache(entry, old, now):
    if not isinstance(old, dict) or old.get("url") != entry["url"] or old.get("model") != entry["models"][0]:
        return False
    if old.get("catalogue") != hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest():
        return False
    if old.get("variants") != entry["variants"] or not isinstance(old.get("fields"), dict) or not old["fields"]:
        return False
    if any(not isinstance(value, str) or key not in FIELD_RULES
           or not re.fullmatch(r"\d+(?:\.\d+)?" + FIELD_RULES[key][1], value)
           for key, value in old["fields"].items()):
        return False
    try:
        return timedelta(0) <= now - datetime.fromisoformat(old["checkedAt"]) < timedelta(days=7)
    except (KeyError, ValueError, TypeError):
        return False


def quote(record, today):
    source = record.get("source")
    if source not in SOURCE_HOSTS:
        return None
    try:
        day = datetime.fromisoformat(record["date"]).date()
    except (KeyError, ValueError, TypeError):
        return None
    text = compact(str(record.get("price", "")))
    duplicate = re.fullmatch(r"(¥\d{1,6}(?:\.\d{1,2})?)\1", text)
    amount = re.fullmatch(r"¥?(\d{1,6}|\d{1,3},\d{3})(\.\d{1,2})?元?", duplicate[1] if duplicate else text)
    if day > today or not amount:
        return None
    price = float(amount[1].replace(",", "") + (amount[2] or ""))
    if price <= 0:
        return None
    url = record.get("url") or ""
    if not re.fullmatch(r"https://" + re.escape(SOURCE_HOSTS[source]) + r"/[^?#\s\\]*", url):
        url = ""
    return {"date": day.isoformat(), "source": source, "price": price, "url": url}


def collected_evidence(collected, catalog, now):
    if "manufacturer" in collected:
        phone_manufacturer.validate(collected["manufacturer"], now)
    entries = {entry["url"]: entry for entry in catalog.values()}
    fresh, pending = collected["fresh"], collected["pending"]
    if set(fresh) & set(pending) or set(fresh) | set(pending) != entries.keys():
        raise ValueError("incomplete or unexpected manufacturer origins")
    for url, item in fresh.items():
        entry = entries[url]
        if (not valid_cache(entry, item, now) or item.get("variantSource") != entry.get("variantSource", url)
                or not re.fullmatch(r"[0-9a-f]{64}", item.get("sha256", ""))):
            raise ValueError("invalid collected manufacturer evidence")
    if any(not re.fullmatch(r"unavailable|unconfirmed|budget|http_(?:[0-9]{3}|unknown)", reason)
           for reason in pending.values()):
        raise ValueError("unexpected manufacturer status")
    return fresh, pending


def observe(rows, previous, now, budget=60, fetch=download, *, collected=None):
    if not 0 <= budget <= 210:
        raise ValueError("manufacturer budget must be between 0 and 210 seconds")
    if previous is not None and (previous.get("schema") != 1 or not isinstance(previous.get("rows"), dict)):
        raise ValueError("incompatible previous observations")
    prior = previous["rows"] if previous else {}
    catalog = load_catalog()
    grouped = defaultdict(list)
    for row in rows:
        key = row.get("版本键") or row.get("型号键")
        if key:
            grouped[key].append(row)
    matches, output = {}, {}
    for key in sorted(set(prior) | set(grouped)):
        records = list(prior.get(key, {}).get("prices", []))
        models = []
        for row in grouped.get(key, []):
            models.append(match_model(row, catalog))
            if not row.get("沿用基线"):
                records.extend(row.get("来源记录", []))
        prices = {}
        for record in records:
            item = quote(record, now.date())
            if item:
                prices[item["date"], item["source"], item["price"], item["url"]] = item
        if prices:
            output[key] = {"prices": [prices[k] for k in sorted(prices)]}
        if models and models[0] and all(model == models[0] for model in models):
            matches[key] = models[0]
    if collected is None:
        fresh, pending = refresh({entry["url"]: entry for entry in matches.values()}, budget, now, fetch)
    else:
        fresh, pending = collected_evidence(collected, catalog, now)
    for key, entry in matches.items():
        url = entry["url"]
        evidence = fresh.get(url)
        if pending.get(url) in {"unavailable", "budget", "http_429", "http_500", "http_502", "http_503", "http_504"}:
            old = prior.get(key, {}).get("oem")
            if valid_cache(entry, old, now):
                evidence = dict(old, cached=True)
        if evidence:
            output.setdefault(key, {"prices": []})["oem"] = evidence
    result = {"schema": 1, "checkedAt": now.isoformat(), "rows": output, "pending": pending}
    if collected is not None:
        result["manufacturer"] = phone_manufacturer.reconcile(
            rows, (previous or {}).get("manufacturer", {}),
            collected.get("manufacturer", {"fresh": {}, "pending": {}}), now)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--collected", type=Path)
    parser.add_argument("--audit-csv", type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--budget-seconds", type=float, default=60)
    args = parser.parse_args()
    now = datetime.now(timezone(timedelta(hours=8))).replace(microsecond=0)
    if args.date:
        now = datetime.combine(args.date, now.timetz())
    previous = None
    if args.previous and args.previous.exists():
        previous = json.loads(args.previous.read_text(encoding="utf-8"))
    collected = json.loads(args.collected.read_bytes()) if args.collected else None
    if args.collected and not isinstance(collected, dict):
        raise ValueError("manufacturer batch must be an object")
    result = observe(json.loads(args.input.read_text(encoding="utf-8")), previous, now, args.budget_seconds,
                     collected=collected)
    if args.audit_csv:
        from phone_recheck import publish
        publish(args.input, args.audit_csv, result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".json.tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(args.output)
    rows = result["rows"].values()
    print(json.dumps({"oem": sum("oem" in row for row in rows), "quotes": sum(len(row["prices"]) for row in rows),
                      "pending": result["pending"]}))


if __name__ == "__main__":
    main()
