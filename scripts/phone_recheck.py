import json
import re
from collections import Counter
from pathlib import Path

if __package__:
    from .merge_phones import capacity_values, comparison_status, family_key, missing_reading, version_conflict, version_key
    from .phone_manufacturer import eligible_urls, model_name
    from .phone_optics import _screens
else:
    from merge_phones import capacity_values, comparison_status, family_key, missing_reading, version_conflict, version_key
    from phone_manufacturer import eligible_urls, model_name
    from phone_optics import _screens


SCREEN_KEYS = {"屏幕尺寸": "尺寸", "屏幕刷新率": "刷新率", "屏幕分辨率": "分辨率"}
UNITS = {"机身宽度": "mm|毫米", "机身重量": "g|克", "电池": "mAh|毫安时"}


def archive_width(row, archive):
    if (not archive or not missing_reading("机身宽度", row.get("机身宽度"))
            or not row.get("版本键") or row["版本键"] != version_key(row)
            or row.get("数据来源", "").split("+")[0] != "中关村在线"):
        return False
    primary = str(row.get("手机ID") or "")
    if not primary.isdigit():
        return False
    path, past = archive.source("中关村在线", primary)
    if not path or row["版本键"] != version_key(past):
        return False
    value = str(past.get("机身宽度") or "")
    if (not re.fullmatch(r"\d{2,3}(?:\.\d+)?\s*mm", value, re.I)
            or re.search(r"折叠|展开|内屏|外屏", str(past.get("机身尺寸", "")))):
        return False
    row["机身宽度"] = value
    row["_宽度补证"] = {"来源":"中关村在线", "手机ID":primary, "版本":row["版本键"], "文件":path, "原值":value}
    return True


def compare(field, value, expected):
    if missing_reading(field, value):
        return "缺失"
    if field in SCREEN_KEYS:
        left, right = _screens(value), _screens(expected)
        key = SCREEN_KEYS[field]
        if set(left) != {""} or not left[""].get(key) or not right.get("", {}).get(key):
            return "待核"
        actual, official = left[""][key], right[""][key]
        if len(actual) != 1 or len(official) != 1:
            return "待核"
        return "一致" if actual == official else "冲突"
    if field in UNITS:
        if field == "电池" and re.search("额定|最小|单芯|单电芯", str(value)):
            return "待核"
        def numbers(raw):
            return {float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*(?:" + UNITS[field] + ")", str(raw), re.I)}
        a, b = numbers(value), numbers(expected)
        if len(a) != 1 or len(b) != 1:
            return "待核"
        return "一致" if a == b else "冲突"
    if field in ("内存", "存储"):
        readings = capacity_values(value)
        if len(readings) != 1:
            return "待核"
        return "一致" if readings == capacity_values(expected) else "冲突"
    if field in ("内存类型", "存储类型"):
        def types(text):
            return set(re.findall(r"LPDDR\d+[XTAB]*|UFS\d+(?:\.\d+)?|EMMC\d+(?:\.\d+)?",
                                  re.sub(r"\s+", "", str(text).upper())))
        a, b = types(value), types(expected)
        if len(a) != 1 or len(b) != 1:
            return "待核"
        if a != b:
            return "冲突"
        return "待核" if ("ultra" in value.lower()) != ("ultra" in expected.lower()) else "一致"
    if field == "指纹识别":
        def kinds(raw):
            return {kind for kind, pattern in (("超声", "超声"), ("光学", "光学|光电|短焦"), ("侧边", "侧边|侧面|侧置"))
                    if re.search(pattern, raw)}
        a, b = kinds(value), kinds(expected)
        if len(a) != 1 or len(b) != 1 or re.search("无指纹|不支持|没有", value):
            return "待核"
        return "一致" if a == b else "冲突"
    verdict = comparison_status(field, value, expected)
    return verdict if verdict in ("一致", "冲突") else "待核"


def readings(row, field):
    notes = row.get("字段证据", {})
    for label in ("历史" + field, field, "屏幕" if field in SCREEN_KEYS else field):
        values = notes.get(label, {}).get("值")
        if values:
            return values
    if field == "指纹识别":
        clues = {k: row[k] for k in ("指纹识别", "指纹识别工艺", "生物识别设计") if row.get(k)}
        for part in re.split("[,，、|;；]", row.get("感应器") or ""):
            if "指纹" in part and not re.search("防指纹|抗指纹", part):
                clues["感应器"] = part
        if clues:
            return clues
    value = row.get(field) or (row.get("屏幕") if field in SCREEN_KEYS else "")
    if missing_reading(field, value):
        return {}
    name = row.get("数据来源", "")
    return {name if name and "+" not in name else "原表":value}


def assess(row, proof):
    family = row.get("型号键")
    if (not family or family_key(row) != family or row.get("品牌") != proof["brand"]
            or family_key({"品牌":proof["brand"], "型号":proof["model"]}) != family
            or proof["url"] not in eligible_urls(row["品牌"], model_name(row))
            or "版本核对" in row.get("字段证据", {}) or version_conflict(row)):
        return None
    key = row.get("版本键") or ""
    if version_key(row) != key or (not key and row["品牌"] in ("三星", "摩托罗拉")):
        return None
    fields = dict(proof["fields"])
    if key:
        signature = key.rsplit("|", 1)[-1]
        if signature not in proof["variants"]:
            return None
        capacities = signature.split("+")
        fields["存储"] = capacities[-1] + "GB"
        if len(capacities) == 2:
            fields["内存"] = capacities[0] + "GB"
    details = {}
    for field, official in fields.items():
        original = readings(row, field)
        outcomes = {name:compare(field, value, official) for name, value in original.items()}
        agrees = [name for name, decision in outcomes.items() if decision == "一致"]
        if "冲突" in outcomes.values():
            label = "官网支持 " + "、".join(agrees) if agrees else "与官网不符"
        elif "待核" in outcomes.values():
            label = "部分待核"
        else:
            label = "官网一致" if agrees else "官网补证"
        details[field] = {"官网":official, "状态":label, "原值":original, "比对":outcomes}
    return {"key":key or family, "scope":"SKU" if key else "型号", "checkedAt":proof["checkedAt"],
            "url":proof["url"], "sha256":proof["sha256"], "fields":details}


def annotate(rows, proofs):
    coverage = Counter()
    for row in rows:
        row.pop("_官网核验", None)
        row.pop("官网核验", None)
        pages = proofs.get(row.get("型号键"))
        if not pages:
            continue
        matches = [audit for page in pages if (audit := assess(row, page))]
        if len(matches) != 1:
            coverage["未绑定"] += 1
            continue
        audit = matches[0]
        coverage[audit["scope"]] += 1
        row["_官网核验"] = audit
        counts = Counter("官网裁定" if v["状态"].startswith("官网支持 ") else v["状态"] for v in audit["fields"].values())
        row["官网核验"] = audit["scope"] + " · " + "、".join(k + str(n) + "项" for k,n in counts.items())
    print("厂商官网核验", dict(coverage))
    return coverage


def publish(input_path, csv_path, observations):
    from preserve_publish_baseline import write_json, write_csv
    rows = json.loads(Path(input_path).read_bytes())
    annotate(rows, observations["manufacturer"]["proofs"])
    write_json(Path(input_path), rows)
    write_csv(Path(csv_path), rows)
