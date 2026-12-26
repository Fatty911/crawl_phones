import json
import os
import re
from pathlib import Path

from merge_phones import model_key


def candidates(phones, existing_ids, source, limit, baseline=None):
    path = baseline or os.environ.get("PHONE_PRIORITY_BASELINE")
    if not path:
        return [p for p in phones if p["id"] not in existing_ids]
    path = Path(path)
    rows = json.loads(path.read_text(encoding="utf-8"))
    report = path.with_name("phone-gaps.json")
    selected = set()
    if report.exists():
        prior = json.loads(report.read_text(encoding="utf-8"))
        if prior.get("schema") != 1:
            raise ValueError("invalid priority report")
        selected.update(gap["key"] for gap in prior["gaps"] if gap["selected"])
    ranks, retries = {}, {}
    for row in rows:
        name = model_key(row)
        if not name:
            continue
        records = row.get("来源记录", [])
        found = {x["source"] for x in records if x.get("url")}
        missing = row.get("补抓字段", [])
        incomplete = not all(row.get(f) not in (None, "", "-") for f in ("价格", "电池", "内存", "存储", "屏幕"))
        disputed = "差异" in row.get("验证状态", "") or "版本核对" in missing
        if len(found) >= 2 and not (incomplete or disputed):
            continue
        key = row.get("版本键") or row.get("型号键")
        year = re.search(r"20[0-9]{2}", str(row.get("上市时间", "")))
        rank = (key not in selected, source in found, -int(year[0]) if year else 0, not disputed)
        ranks[name] = min(rank, ranks.get(name, rank))
        for record in records:
            if record["source"] == source and record.get("id") and (incomplete or disputed or not record.get("url")):
                retries[str(record["id"])] = rank
    ranked, fresh, seen = [], [], set()
    for phone in phones:
        pid = phone["id"]
        if pid in seen:
            continue
        seen.add(pid)
        rank = retries.get(pid) or ranks.get(model_key(phone))
        if rank is not None:
            ranked.append((rank, phone))
        elif pid not in existing_ids:
            fresh.append(phone)
    ranked.sort(key=lambda item: item[0])
    budget = min(20, max(1, limit // 3)) if limit else 20
    first, tail = [], []
    for _, phone in ranked:
        if len(first) < budget:
            first.append(phone)
        elif phone["id"] not in existing_ids:
            tail.append(phone)
    print(f"{source} 优先补抓 {len(first)}，新增候选 {len(fresh) + len(tail)}")
    return first + fresh + tail
