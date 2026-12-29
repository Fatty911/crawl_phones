#!/usr/bin/env python3
"""Carry published phone identities forward into a newly merged candidate."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from merge_phones import (
    clean_spec_value,
    clean_value,
    derive_brand_from_name,
    csv_row,
    field_evidence,
    is_future_release,
    VALIDATION_FIELDS,
    normalize_audited_published_headers,
    normalize_brand,
    set_identity,
    source_record,
    _strip_residue,
)
from verify_publish_superset import (
    identity_key, identity_keys, is_below_min_publish_year, is_model_level_row,
    is_shanzhai_brand, load_rows, model_level_key, spu_config_key, verify_superset,
)
from phone_history import reassess
from phone_archive import Archive
from phone_recheck import archive_width


def preserve_baseline(
    baseline: list[dict[str, Any]], candidate: list[dict[str, Any]], *, archive=None,
) -> tuple[list[dict[str, Any]], list[str]]:
    def coverage(row):
        return spu_config_key(row) or model_level_key(row) or identity_key(row)

    def attach_ids(target, keys):
        current = identity_keys(target)
        if not set(keys).issubset(current):
            ids = {key[3:] for key in [*current, *keys] if key.startswith("id:")}
            if ids:
                target["关联手机ID"] = "|".join(sorted(ids))

    def source_count(row: dict[str, Any]) -> int:
        return len([part for part in str(row.get("数据来源", "")).split("+") if part.strip()])

    baseline = [row for row in baseline if not is_below_min_publish_year(row)
                and not is_future_release(row) and not is_shanzhai_brand(row)]
    candidate = [dict(row) for row in candidate if not is_below_min_publish_year(row)
                 and not is_future_release(row) and not is_shanzhai_brand(row)]
    best = {}
    for row in candidate:
        key = coverage(row)
        if key not in best or source_count(row) > source_count(best[key]):
            best[key] = row
    ranked_baseline = sorted(
        enumerate(baseline),
        key=lambda item: (-source_count(item[1]), -len(identity_keys(item[1])), item[0]),
    )
    selected: list[tuple[int, dict[str, Any]]] = []
    retained = {}
    for index, row in ranked_baseline:
        keys = identity_keys(row)
        if not keys:
            identity_key(row)
        key = coverage(row)
        replacement = best.get(key)
        if replacement is not None:
            attach_ids(replacement, keys)
            if source_count(replacement) >= source_count(row):
                continue
        equivalent = next((old for old in retained.get(key, [])
                           if is_model_level_row(row) or keys[0] in identity_keys(old)), None)
        if equivalent is not None:
            attach_ids(equivalent, keys)
            continue
        restored = dict(row)
        selected.append((index, restored))
        retained.setdefault(key, []).append(restored)
    missing_rows = [row for _, row in sorted(selected, key=lambda item: item[0])]
    merged = [
        normalize_audited_published_headers(row)
        for row in [*candidate, *(dict(row) for row in missing_rows)]
    ]
    for index, row in enumerate(merged):
        for field in ("内存", "存储"):
            if field in row:
                row[field] = clean_spec_value(field, row[field])
        # 基线旧行可能残留 ZOL 页面的"纠错"等按钮文字，统一清洗
        # 与 norm_rows 的 clean_value 清洗范围对齐（品牌/型号/手机ID/上市时间/价格）
        for field in ("品牌", "型号", "手机ID", "上市时间", "价格"):
            val = row.get(field)
            if isinstance(val, str) and "纠错" in val:
                row[field] = clean_value(val)
        # 品牌补填：基线旧行品牌为空时从型号推导（与 norm_rows 品牌回填逻辑对齐）
        if not row.get("品牌") or str(row.get("品牌")).strip() in ("", "-"):
            derived = derive_brand_from_name(str(row.get("型号") or ""))
            if derived:
                row["品牌"] = normalize_brand(derived)
        row["沿用基线"] = index >= len(candidate) or row.get("沿用基线") is True
        sources = [v for v in str(row.get("数据来源") or "").split("+") if v]
        if not isinstance(row.get("字段证据"), dict):
            row["字段证据"] = field_evidence({sources[0]: row}) if len(sources) == 1 else {}
        if not isinstance(row.get("补抓字段"), list):
            row["补抓字段"] = list(VALIDATION_FIELDS)
        records = row.get("来源记录")
        if isinstance(records, list):
            row["来源记录"] = [
                source_record(record["source"], {"id": record.get("id"), "url": record.get("url"),
                                               "crawl_time": record.get("date"), "价格": record.get("price")})
                for record in records if isinstance(record, dict) and isinstance(record.get("source"), str)
            ]
        else:
            row["来源记录"] = [source_record(source, row if len(sources) == 1 else {}) for source in sources]
        set_identity(row)
        reassess(row, archive)
        archive_width(row, archive)
        if row.get("交叉验证差异") not in (None, "-"):
            row["交叉验证差异"] = _strip_residue(str(row["交叉验证差异"]))
    return merged, [identity_key(row) for row in missing_rows]


def write_json(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields: list[str] = []
    for row in rows:
        for field in row:
            if field not in fields:
                fields.append(field)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(csv_row(row) for row in rows)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate_json", type=Path)
    parser.add_argument("candidate_csv", type=Path)
    parser.add_argument("--recover-archive", action="store_true")
    args = parser.parse_args()

    try:
        baseline = load_rows(args.baseline)
        candidate = load_rows(args.candidate_json)
        merged, missing = preserve_baseline(baseline, candidate, archive=Archive() if args.recover_archive else None)
        # 始终回写：即使没有缺失行，pre-pass 也可能合并了基线关联 ID 到候选行
        write_json(args.candidate_json, merged)
        write_csv(args.candidate_csv, merged)
        verify_superset(baseline, merged)
    except (OSError, ValueError) as exc:
        print(f"保留线上基线失败: {exc}", file=sys.stderr)
        return 1

    preview = ", ".join(missing[:10]) if missing else "-"
    print(
        f"线上基线身份已保留: baseline={len(baseline)} candidate={len(merged)} "
        f"restored={len(missing)} sample={preview}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
