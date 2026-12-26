#!/usr/bin/env python3
"""Fail closed unless a candidate phone dataset preserves the published baseline."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

from merge_phones import (
    SHANZHAI_BRANDS, before_publish_window, family_key, is_cnmo_single_source_in_publish_scope,
    is_future_release, model_storage_signature, version_conflict, version_key,
)


def normalize_model(value: Any) -> str:
    normalized = unicodedata.normalize("NFKC", str(value)).strip().casefold()
    return re.sub(r"\s+", " ", normalized)


def is_below_min_publish_year(row: dict[str, Any]) -> bool:
    return before_publish_window(row)


def is_shanzhai_brand(row: dict[str, Any]) -> bool:
    """极冷门/山寨品牌：任何来源都不在 Pages 保留（品牌+型号原文匹配）。"""
    raw = " ".join(str(x) for x in (row.get("品牌"), row.get("型号"), row.get("name")) if x).lower()
    if not raw:
        return False
    return any(b.lower() in raw for b in SHANZHAI_BRANDS)


def is_out_of_scope_cnmo_single_source(row: dict[str, Any]) -> bool:
    source = str(row.get("数据来源") or row.get("source") or "").strip()
    if source != "CNMO":
        return False
    return not is_cnmo_single_source_in_publish_scope(row)


def spu_config_key(row: dict[str, Any]) -> str:
    if version_conflict(row):
        return "conflict:" + family_key(row) + "|" + identity_key(row)
    key = version_key(row)
    return f"spu:{key}" if key else ""


def is_model_level_row(row: dict[str, Any]) -> bool:
    return not model_storage_signature(row)


def model_level_key(row: dict[str, Any]) -> str:
    key = family_key(row)
    return f"ml:{key}" if key else ""


def identity_key(row: dict[str, Any]) -> str:
    keys = identity_keys(row)
    if not keys:
        raise ValueError("记录缺少可用身份键（手机ID/id/型号/name）")
    return keys[0]


def identity_keys(row: dict[str, Any]) -> list[str]:
    keys = []
    for field in ("手机ID", "id"):
        value = str(row.get(field, "")).strip()
        if value:
            keys.append(f"id:{value}")
            break
    related = row.get("关联手机ID")
    if isinstance(related, list):
        related_values = related
    else:
        related_values = re.split(r"[|,，\s]+", str(related or ""))
    for value in related_values:
        value = str(value).strip()
        if value:
            key = f"id:{value}"
            if key not in keys:
                keys.append(key)
    if keys:
        return keys
    for field in ("型号", "name"):
        value = normalize_model(row.get(field, ""))
        if value:
            return [f"model:{value}"]
    return []


def load_rows(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取有效 JSON {path}: {exc}") from exc
    if not isinstance(payload, list):
        raise ValueError(f"JSON 顶层必须是数组: {path}")
    if not all(isinstance(row, dict) for row in payload):
        raise ValueError(f"JSON 数组只能包含对象: {path}")
    return payload


def verify_superset(
    baseline: list[dict[str, Any]], candidate: list[dict[str, Any]]
) -> None:
    scoped_baseline = [
        row for row in baseline
        if not is_out_of_scope_cnmo_single_source(row)
        and not is_below_min_publish_year(row)
        and not is_future_release(row)
        and not is_shanzhai_brand(row)
    ]
    by_product = {}
    candidate_ids = set()
    for row in candidate:
        candidate_ids.update(identity_keys(row))
        key = spu_config_key(row) or model_level_key(row)
        if key:
            by_product.setdefault(key, []).append(row)

    def count(row):
        return len({s.strip() for s in str(row.get("数据来源") or "").split("+") if s.strip()})

    missing = set()
    for row in scoped_baseline:
        primary = identity_key(row)
        key = spu_config_key(row) or model_level_key(row)
        if not key:
            missing.update(set(identity_keys(row)) - candidate_ids)
            continue
        matches = by_product.get(key, [])
        if not any(count(match) >= count(row) for match in matches):
            missing.add(primary)
            continue
        traced = {k for match in matches for k in identity_keys(match)}
        missing.update(k for k in identity_keys(row)[1:] if k not in traced)
    if missing:
        preview = ", ".join(sorted(missing)[:10])
        raise ValueError(f"候选缺少基线身份: count={len(missing)} sample={preview}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    try:
        baseline = load_rows(args.baseline)
        candidate = load_rows(args.candidate)
        verify_superset(baseline, candidate)
    except ValueError as exc:
        print(f"发布超集校验失败: {exc}", file=sys.stderr)
        return 1
    print(f"发布超集校验通过: baseline={len(baseline)} candidate={len(candidate)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
