import hashlib
import http.client
import json
import re
import subprocess
import urllib.request
from collections import defaultdict
from pathlib import Path

from merge_phones import _strip_residue, camera_status, derive_camera_summary, is_validation_missing, norm_rows, version_key


_SNAPSHOT = "d324f17846af3ad3e31cdcd832a1e51717c7d7c9"
_REPORT = "09540b2cf1cbdc897b7e28e20ac1b99a935c81cc"
_FILES = {
    "中关村在线": [
        ("data/zol_phones_20260702.json", "39c2058fc1a835623c886574acb7af884bb27c2795f22c55821cc8e1e394b297"),
        ("data/zol_phones_20260625.json", "d051315d30ffdfcd42ddd5576a24f8430ce903e2df7a6eb199047274ceb1d96a"),
    ],
    "CNMO": [
        ("data/cnmo_phones_20260721.json", "c558cae2ca3af720feb6d199316398ed25e3e830371b012b854fd72debb3ac8c"),
    ],
}
_OLD = ("docs/phones/data/latest.json", "8c4b30dcce9df51e35878ff853cd7318efd5ae4abf978a8f8ca93a5eae0eae34")


def read_snapshot(commit, path, expected):
    try:
        body = subprocess.check_output(["git", "cat-file", "blob", f"{commit}:{path}"],
                                       cwd=Path(__file__).resolve().parents[1],
                                       stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        url = f"https://raw.githubusercontent.com/Fatty911/crawl_phones/{commit}/{path}"
        with urllib.request.urlopen(url, timeout=20) as response:
            body = response.read(14 * 1024 * 1024)
    if hashlib.sha256(body).hexdigest() != expected:
        raise ValueError(f"historical snapshot checksum mismatch: {path}")
    return json.loads(body)


def reference(row):
    return tuple(str(row.get(k) or "") for k in ("型号", "手机ID", "数据来源", "关联手机ID"))


def context_key(row, observations):
    data = [reference(row), version_key(row), row.get("机身重量"), row.get("屏幕分辨率"),
            row.get("摄像头参数"), observations]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _comparable(value):
    return re.sub(r"[\s>]", "", _strip_residue(str(value or ""))).casefold()


class Archive:
    def __init__(self, read=read_snapshot):
        self.read = read
        self.reports = None
        self.by_source = {}
        self.unavailable = set()

    def load(self, commit, path, digest):
        if path in self.unavailable:
            return None
        try:
            return self.read(commit, path, digest)
        except (OSError, http.client.HTTPException, subprocess.SubprocessError):
            self.unavailable.add(path)
            print(f"历史文件暂不可用，相关记录暂缓确认：{path}")
            return None

    def original_report(self, row, text):
        if self.reports is None:
            reports = defaultdict(list)
            for old in self.load(_REPORT, *_OLD) or []:
                if old.get("验证状态") == "双源差异":
                    reports[reference(old)].append(old.get("交叉验证差异"))
            self.reports = reports
        key = reference(row)
        choices = self.reports.get(key, [])
        if not all(key) or len(choices) != 1:
            return None
        raw = choices[0]
        damaged = re.sub(r"•[^•|]{1,24}是什么•查看所有[^•|]*", "", raw)
        if damaged != raw and _strip_residue(damaged) == text:
            return _strip_residue(raw)
        return None

    def source(self, source, identity):
        if source not in self.by_source:
            records = {}
            for path, digest in _FILES[source]:
                batch = self.load(_SNAPSHOT, path, digest)
                if batch is None:
                    self.by_source[source] = {}
                    return "", {}
                unique = {}
                for raw in batch:
                    key = str(raw.get("手机ID") or raw.get("id") or raw.get("phone_id") or "")
                    unique[key] = (path, raw) if key not in unique else None
                for key, value in unique.items():
                    records.setdefault(key, value)
            self.by_source[source] = records
        record = self.by_source[source].get(identity)
        if record:
            path, raw = record
            return path, norm_rows([raw], source)[0]
        return "", {}

    def supplement(self, row, readings):
        sku = version_key(row)
        main_id = str(row.get("手机ID") or "")
        ids = str(row.get("关联手机ID") or "").split("|")
        if (not sku or row.get("数据来源") != "中关村在线+CNMO" or len(ids) != 2
                or main_id not in ids or len(set(ids)) != 2 or not all(n.isdigit() for n in ids)):
            return {}
        second_id = next(n for n in ids if n != main_id)
        file_a, a = self.source("中关村在线", main_id)
        file_b, b = self.source("CNMO", second_id)
        if any(path in self.unavailable for files in _FILES.values() for path, _ in files):
            return None
        if not a or not b or version_key(a) != sku or version_key(b) != sku:
            return {}
        extra = {}
        for field in ("屏幕分辨率", "机身重量"):
            if (not is_validation_missing(a.get(field)) and not is_validation_missing(b.get(field))
                    and _comparable(a[field]) == _comparable(row.get(field))):
                extra[field] = {"中关村在线": a[field], "CNMO": b[field]}
        video = readings.get("中关村在线", {}).get("摄像头参数")
        comparison = readings.get("CNMO", {}).get("摄像头参数")
        lens = "摄像头像素明细"
        if (video and comparison and a.get(lens) and b.get(lens)
                and _comparable(video) == _comparable(derive_camera_summary(a)) == _comparable(row.get("摄像头参数"))
                and camera_status(comparison, b[lens]) == "一致"):
            extra["摄像头参数"] = {"中关村在线": a[lens], "CNMO": b[lens]}
        return {"版本": sku, "绑定": context_key(row, readings), "提交": _SNAPSHOT,
                "文件": [file_a, file_b], "规格": extra}
