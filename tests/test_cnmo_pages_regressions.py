from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import datetime
from pathlib import Path
from unittest import mock

import requests


ROOT = Path(__file__).resolve().parents[1]


def load_script_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    # 脚本间相互 import（merge_phones/preserve/verify）需要 scripts/ 在 sys.path
    scripts_dir = str(path.parent)
    sys.path.insert(0, scripts_dir)
    try:
        with mock.patch.object(sys, "argv", [path.name]):
            spec.loader.exec_module(module)
    finally:
        try:
            sys.path.remove(scripts_dir)
        except ValueError:
            pass
    return module


class PagesFilteringTests(unittest.TestCase):
    def test_phone_filter_interactions(self) -> None:
        subprocess.run(["node", "--test", "tests/phone_ui.test.js"], cwd=ROOT, check=True, timeout=30)

    def test_pages_filters_rolling_months_and_computes_cards_from_filtered_rows(self) -> None:
        node = r"""
const fs = require("fs");
const vm = require("vm");

class Element {
  constructor(id) {
    this.id = id;
    this._textContent = "";
    this.children = [];
    this.value = "";
    this.hidden = false;
    this.disabled = false;
    this.dataset = {};
    this.className = "";
    this.tagName = "DIV";
    this.title = "";
    this._attributes = {};
    this._classList = new Set();
    this._innerHTML = "";
    this._parentElement = null;
  }
  set textContent(value) { this._textContent = String(value); this.children = []; }
  get textContent() { return this._textContent; }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(v) { this._innerHTML = String(v); }
  get classList() {
    const self = this;
    return {
      add: (c) => self._classList.add(c),
      remove: (c) => self._classList.delete(c),
      toggle: (c) => { if (self._classList.has(c)) { self._classList.delete(c); return false; } else { self._classList.add(c); return true; } },
      contains: (c) => self._classList.has(c),
    };
  }
  setAttribute(name, value) { this._attributes[name] = String(value); }
  getAttribute(name) { return this._attributes[name] || null; }
  appendChild(child) { this.children.push(child); child._parentElement = this; return child; }
  addEventListener() {}
  matches() { return false; }
  closest() { return null; }
  remove() {}
  click() {}
  querySelectorAll() { return []; }
  querySelector() { return null; }
  get parentElement() { return this._parentElement; }
}

const elements = new Map();
function getElement(id) {
  if (!elements.has(id)) elements.set(id, new Element(id));
  return elements.get(id);
}
const document = {
  getElementById: getElement,
  createElement(tag) { const el = new Element(""); el.tagName = tag.toUpperCase(); return el; },
  createTextNode(text) { const el = new Element(""); el.textContent = text; return el; },
  createDocumentFragment() { return new Element(""); },
  addEventListener() {},
  body: new Element("body"),
};
const localStorage = { getItem() { return null; }, setItem() {} };
const rows = JSON.parse(fs.readFileSync("docs/phones/data/latest.json", "utf8"));
rows.push(
  {"型号": "非法年份前缀", "上市时间": "12022", "数据来源": "CNMO", "验证状态": "单源"},
  {"型号": "非法年份后缀", "上市时间": "20220", "数据来源": "CNMO", "验证状态": "单源"},
  {"型号": "缺失年份", "上市时间": "", "数据来源": "CNMO", "验证状态": "单源"},
  {"型号": "三源计数样本", "上市时间": "2026年07月", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源一致"},
);
const staleManifest = {
  date: "test",
  rowCount: 9999,
  sourceCounts: {"中关村在线": 9999, "太平洋电脑网": 9999, "CNMO": 9999},
  files: {latestJson: "data/latest.json", latestCsv: "data/latest.csv"},
};
function fetch(url) {
  const payload = url.includes("manifest") ? staleManifest : url.includes("filter_conditions") ?
    {...JSON.parse(fs.readFileSync("docs/phones/filter_conditions.json", "utf8")), conditions: []} : rows;
  return Promise.resolve({ok: true, json: () => Promise.resolve(payload)});
}
const window = { addEventListener() {} };
const navigator = { clipboard: { writeText() { return Promise.resolve(); } } };
const sandbox = {
  console, document, localStorage, fetch, window, navigator,
  Blob: class Blob {},
  URL: {createObjectURL() { return "blob:test"; }, revokeObjectURL() {}},
  Set, Map, Array, Object, String, Number, Boolean, Math, Date, JSON, Promise,
  setTimeout, clearTimeout,
  TextEncoder: class TextEncoder { encode(s) { return new Uint8Array(Buffer.from(s, "utf8")); } },
  TextDecoder: class TextDecoder { decode(arr) { return Buffer.from(arr).toString("utf8"); } },
  atob: (s) => Buffer.from(s, "base64").toString("binary"),
  btoa: (s) => Buffer.from(s, "binary").toString("base64"),
  crypto: { getRandomValues(arr) { for (let i = 0; i < arr.length; i++) arr[i] = Math.floor(Math.random() * 256); return arr; } },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync("docs/phones/catalogue.js", "utf8"), sandbox);
vm.runInContext(fs.readFileSync("docs/phones/phone-core.js", "utf8"), sandbox);
vm.runInContext(fs.readFileSync("docs/phones/app.js", "utf8"), sandbox);
setTimeout(() => {
  const ids = ["visibleCount", "totalCount", "zolCount", "pconlineCount", "cnmoCount", "verifiedCount", "dataMeta",
               "coverageCount", "conflictCount", "uncheckedCount"];
  const output = Object.fromEntries(ids.map((id) => [id, getElement(id).textContent]));
  process.stdout.write(JSON.stringify(output));
}, 50);
"""
        result = subprocess.run(
            ["node", "-e", node],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        metrics = json.loads(result.stdout)
        rows = json.loads((ROOT / "docs/phones/data/latest.json").read_text(encoding="utf-8"))
        rows.append(
            {"型号": "非法年份前缀", "上市时间": "12022", "数据来源": "CNMO", "验证状态": "单源"},
        )
        rows.append(
            {"型号": "非法年份后缀", "上市时间": "20220", "数据来源": "CNMO", "验证状态": "单源"},
        )
        rows.append(
            {"型号": "缺失年份", "上市时间": "", "数据来源": "CNMO", "验证状态": "单源"},
        )
        rows.append(
            {
                "型号": "三源计数样本",
                "上市时间": "2026年07月",
                "数据来源": "中关村在线+太平洋电脑网+CNMO",
                "验证状态": "三源一致",
            }
        )

        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        current = today.year * 12 + today.month

        def in_window(row):
            for field in ["上市时间", "国内发布时间", "发布时间", "发布日期", "上市日期"]:
                match = re.search(r"(?:^|[^\d])((?:19|20)\d{2})(?!\d)(?:\s*[年./-][,，\s]*(\d{1,2})(?!\d)(?:[月./-]\s*(\d{1,2})(?!\d))?)?", str(row.get(field, "")))
                if match:
                    year = int(match.group(1))
                    if not match.group(2):
                        return year * 12 + 1 <= current and year * 12 + 12 >= current - 35
                    month = int(match.group(2))
                    if year == today.year and month == today.month and int(match.group(3) or 0) > today.day:
                        return False
                    return 1 <= month <= 12 and current - 35 <= year * 12 + month <= current
            return False

        filtered = [row for row in rows if in_window(row)]
        source_count = lambda source: sum(source in str(row.get("数据来源", "")) for row in rows)
        verified_count = sum(row.get("验证状态") in ("双源一致", "三源一致") for row in rows)
        coverage = sum(sum(source in str(row.get("数据来源", "")) for source in ("中关村在线", "太平洋电脑网", "CNMO")) >= 2 for row in rows)
        self.assertEqual(str(coverage), metrics["coverageCount"])
        self.assertEqual(str(sum(row.get("验证状态") in ("双源差异", "三源差异") for row in rows)), metrics["conflictCount"])
        self.assertEqual(str(sum(row.get("验证状态") == "多源未校验" for row in rows)), metrics["uncheckedCount"])
        self.assertEqual(str(len(filtered)), metrics["visibleCount"])
        self.assertEqual(str(len(rows)), metrics["totalCount"])
        self.assertEqual(str(source_count("中关村在线")), metrics["zolCount"])
        self.assertEqual(str(source_count("太平洋电脑网")), metrics["pconlineCount"])
        self.assertEqual(str(source_count("CNMO")), metrics["cnmoCount"])
        self.assertEqual(str(verified_count), metrics["verifiedCount"])
        self.assertIn(str(len(rows)), metrics["dataMeta"])


class ShanzhaiBrandTests(unittest.TestCase):
    """极冷门/山寨品牌：任何来源都不在 Pages 保留。"""

    def test_guard_publish_rows_drops_shanzhai_brands(self) -> None:
        merge_mod = load_script_module("merge_phones", ROOT / "scripts" / "merge_phones.py")
        rows = [
            {"型号": "乐视S3 Pro", "品牌": "乐视", "上市时间": "2025年", "价格": "999"},
            {"型号": "金立X18promax(4GB/64GB)", "品牌": "金立", "上市时间": "2025年", "价格": "899"},
            {"型号": "Oukitel WP63", "品牌": "传音", "上市时间": "2025年", "价格": "899"},
            {"型号": "vivo X200", "品牌": "vivo", "上市时间": "2025年", "价格": "3999",
             "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "电池": "5000mAh", "存储": "256GB"},
        ]
        out = merge_mod.guard_publish_rows(rows)
        self.assertEqual([r["型号"] for r in out], ["vivo X200"])

    def test_shanzhai_brands_defined(self) -> None:
        merge_mod = load_script_module("merge_phones", ROOT / "scripts" / "merge_phones.py")
        self.assertTrue({"乐视", "金立", "蔚来", "Oukitel"} <= merge_mod.SHANZHAI_BRANDS)

    def test_verify_scoped_baseline_excludes_shanzhai(self) -> None:
        verify_mod = load_script_module("verify_publish_superset", ROOT / "scripts" / "verify_publish_superset.py")
        self.assertTrue(verify_mod.is_shanzhai_brand({"品牌": "乐视", "型号": "乐视S3 Pro"}))
        self.assertTrue(verify_mod.is_shanzhai_brand({"品牌": "传音", "型号": "Oukitel WP63"}))
        self.assertFalse(verify_mod.is_shanzhai_brand({"品牌": "vivo", "型号": "vivo X200"}))


class SpuVariantBracketTests(unittest.TestCase):

    def _key(self, row):
        verify_mod = load_script_module("verify_publish_superset", ROOT / "scripts" / "verify_publish_superset.py")
        return verify_mod.spu_config_key(row)

    def test_variant_bracket_conflict_cannot_cover_real_version(self) -> None:
        key = self._key({"型号": "iQOO 15(12GB/256GB)", "内存": "16GB", "存储": "256GB"})
        self.assertTrue(key.startswith("conflict:"))
        self.assertNotEqual(key, self._key({"型号": "iQOO 15(12GB/256GB)"}))

    def test_plus_bracket_parsed(self) -> None:
        key = self._key({"型号": "一加Ace 6T(12+512GB)", "内存": "12GB", "存储": "512GB"})
        self.assertEqual(key, "spu:一加|oneplusace6t|12+512")

    def test_no_bracket_falls_back_to_fields(self) -> None:
        key = self._key({"型号": "vivo X200", "内存": "12GB", "存储": "256GB"})
        self.assertEqual(key, "spu:vivo|vivox200|12+256")

    def test_fullwidth_bracket(self) -> None:
        key = self._key({"型号": "红米K80（16GB+512GB）", "内存": "16GB", "存储": "512GB"})
        self.assertEqual(key, "spu:红米|redmik80|16+512")


class CnmoCrawlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cnmo = load_script_module("crawl_cnmo_regression", ROOT / "scripts" / "crawl_cnmo.py")

    def test_list_request_failure_is_not_reported_as_end_of_pagination(self) -> None:
        session = mock.Mock()
        session.get.side_effect = requests.exceptions.SSLError("proxy eof")
        with mock.patch.object(self.cnmo, "human_delay", return_value=None):
            with self.assertRaises(RuntimeError):
                self.cnmo.crawl_list_page(session, 1)

    def test_list_request_timeout_is_wrapped_with_cause(self) -> None:
        session = mock.Mock()
        timeout = requests.exceptions.Timeout("read timed out")
        session.get.side_effect = timeout
        with mock.patch.object(self.cnmo, "human_delay", return_value=None):
            with self.assertRaises(self.cnmo.ListPageFetchError) as raised:
                self.cnmo.crawl_list_page(session, 29)

        self.assertIs(raised.exception.__cause__, timeout)

    def test_list_launch_time_is_used_for_release_year(self) -> None:
        self.assertEqual(
            2026,
            self.cnmo.extract_release_year({"launch_time": "2026年09月"}),
        )

    def test_list_fields_are_normalized_for_output(self) -> None:
        normalized = self.cnmo.normalize_phone_fields(
            {"launch_time": "2026年09月", "price": "暂无报价"}
        )
        self.assertEqual("2026年09月", normalized["上市时间"])
        self.assertEqual("", normalized["价格"])
        self.assertNotIn("launch_time", normalized)
        self.assertNotIn("price", normalized)

    def test_cnmo_price_is_numeric_or_empty(self) -> None:
        cases = {
            "￥3,999": "3999",
            "3999.00": "3999.00",
            "2026年09月": "",
            "暂无报价": "",
            "3999元起": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(expected, self.cnmo.normalize_cnmo_price(raw))

    def test_future_release_uses_available_date_precision(self) -> None:
        run_day = self.cnmo.date(2026, 7, 12)
        self.assertFalse(self.cnmo.is_future_release({"上市时间": "2026年07月12日"}, run_day))
        self.assertTrue(self.cnmo.is_future_release({"上市时间": "2026年07月13日"}, run_day))
        self.assertFalse(self.cnmo.is_future_release({"上市时间": "2026年07月"}, run_day))
        self.assertTrue(self.cnmo.is_future_release({"上市时间": "2026年08月"}, run_day))
        self.assertTrue(self.cnmo.is_future_release({"上市时间": "2027年"}, run_day))
        self.assertFalse(self.cnmo.is_future_release({"上市时间": "待定"}, run_day))

    def test_step1_saves_list_launch_time_when_detail_has_no_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 0}
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", False),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    side_effect=[
                        [
                            {
                                "id": "new",
                                "name": "新机",
                                "price": "暂无报价",
                                "launch_time": "2026年06月",
                            }
                        ],
                        [],
                    ],
                ),
                mock.patch.object(
                    self.cnmo,
                    "crawl_detail_page",
                    return_value={"CPU型号": "测试处理器"},
                ),
            ):
                self.cnmo.step1_crawl_list_and_detail()

            saved = json.loads((json_dir / "new.json").read_text(encoding="utf-8"))
            self.assertEqual("2026年06月", saved["上市时间"])
            self.assertEqual("", saved["价格"])
            self.assertNotIn("launch_time", saved)
            self.assertNotIn("price", saved)
            self.assertEqual(["new"], progress["crawled_phones"])
            self.assertEqual(1, progress["total_phones"])

    def test_incremental_mode_seeds_existing_ids_from_previous_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            (data_dir / "cnmo_phones_20260710.json").write_text(
                json.dumps([{"手机ID": "old", "型号": "旧机", "上市时间": "2026"}], ensure_ascii=False),
                encoding="utf-8",
            )
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 0}
            detail = mock.Mock(return_value={"型号": "新机", "上市时间": "2026"})
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 10),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", False),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    side_effect=[
                        [
                            {"id": "old", "name": "旧机", "price": "", "launch_time": ""},
                            {"id": "new", "name": "新机", "price": "", "launch_time": ""},
                        ]
                    ],
                ),
                mock.patch.object(self.cnmo, "crawl_detail_page", detail),
            ):
                self.cnmo.step1_crawl_list_and_detail()

            detail.assert_called_once_with(mock.ANY, "new")
            self.assertTrue((json_dir / "new.json").exists())

    def test_incremental_list_fetch_error_exits_10_and_preserves_failed_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {
                "crawled_pages": [],
                "crawled_phones": ["old"],
                "current_page": 1,
                "total_phones": 1,
                "incremental_scan_page": 1,
            }
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", True),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    side_effect=[
                        [{"id": "old", "name": "旧机", "price": "", "launch_time": ""}],
                        self.cnmo.ListPageFetchError("page 2 timeout"),
                    ],
                ),
                mock.patch.object(self.cnmo, "crawl_detail_page") as detail,
            ):
                with self.assertRaises(SystemExit) as raised:
                    self.cnmo.step1_crawl_list_and_detail()

            self.assertEqual(10, raised.exception.code)
            self.assertEqual(2, progress["incremental_scan_page"])
            saved = json.loads(progress_path.read_text(encoding="utf-8"))
            self.assertEqual(2, saved["incremental_scan_page"])
            detail.assert_not_called()

    def test_incremental_plain_runtime_error_is_not_swallowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 0}
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", True),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(self.cnmo, "crawl_list_page", side_effect=RuntimeError("parse bug")),
            ):
                with self.assertRaisesRegex(RuntimeError, "parse bug"):
                    self.cnmo.step1_crawl_list_and_detail()

            self.assertFalse(progress_path.exists())

    def test_debug_limit_counts_this_run_not_historical_total(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 30}
            detail = mock.Mock(return_value={"型号": "新机", "上市时间": "2026"})
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", False),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    return_value=[{"id": "new", "name": "新机", "price": "", "launch_time": ""}],
                ),
                mock.patch.object(self.cnmo, "crawl_detail_page", detail),
            ):
                self.cnmo.step1_crawl_list_and_detail()

            detail.assert_called_once_with(mock.ANY, "new")
            self.assertEqual(31, progress["total_phones"])

    def test_step2_accumulates_previous_output_and_prefers_fresh_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            (data_dir / "cnmo_phones_20260710.json").write_text(
                json.dumps(
                    [
                        {"手机ID": "keep", "型号": "保留", "上市时间": "2025", "价格": "100"},
                        {"手机ID": "update", "型号": "更新", "上市时间": "2026", "价格": "150"},
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (json_dir / "update.json").write_text(
                json.dumps({"手机ID": "update", "型号": "更新", "上市时间": "2026", "价格": "200"}, ensure_ascii=False),
                encoding="utf-8",
            )
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
            ):
                rows = self.cnmo.step2_parse_and_merge()

            by_id = {row["手机ID"]: row for row in rows}
            self.assertEqual({"keep", "update"}, set(by_id))
            self.assertEqual("200", by_id["update"]["价格"])

    def test_full_scan_page_limit_is_resumable_not_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 0}
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", False),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", True),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    return_value=[{"id": "new", "name": "新机", "price": "", "launch_time": ""}],
                ) as crawl_list,
                mock.patch.object(self.cnmo, "crawl_detail_page", return_value={"型号": "新机", "上市时间": "2026"}),
            ):
                with self.assertRaises(SystemExit) as raised:
                    self.cnmo.step1_crawl_list_and_detail()
                crawl_list.assert_called_once_with(mock.ANY, 1)
                crawl_list.reset_mock()
                with self.assertRaises(SystemExit) as second_raised:
                    self.cnmo.step1_crawl_list_and_detail()

            self.assertEqual(10, raised.exception.code)
            self.assertEqual(10, second_raised.exception.code)
            crawl_list.assert_called_once_with(mock.ANY, 2)
            self.assertEqual(3, progress["current_page"])

    def test_full_scan_phone_limit_counts_this_run_not_historical_total(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {"crawled_pages": [], "crawled_phones": [], "current_page": 1, "total_phones": 50}
            detail = mock.Mock(return_value={"型号": "新机", "上市时间": "2026"})
            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", False),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", True),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(
                    self.cnmo,
                    "crawl_list_page",
                    return_value=[{"id": "new", "name": "新机", "price": "", "launch_time": ""}],
                ) as crawl_list,
                mock.patch.object(self.cnmo, "crawl_detail_page", detail),
            ):
                with self.assertRaises(SystemExit) as raised:
                    self.cnmo.step1_crawl_list_and_detail()

            self.assertEqual(10, raised.exception.code)
            crawl_list.assert_called_once_with(mock.ANY, 1)
            detail.assert_called_once_with(mock.ANY, "new")
            self.assertEqual(51, progress["total_phones"])

    def test_incremental_page_limit_resumes_at_next_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            json_dir = root / "json"
            data_dir.mkdir()
            json_dir.mkdir()
            progress_path = root / "progress.json"
            progress = {
                "crawled_pages": [],
                "crawled_phones": [],
                "current_page": 1,
                "incremental_scan_page": 1,
                "total_phones": 0,
            }

            def list_page(_session, page):
                return [{"id": f"p{page}", "name": f"第{page}页", "price": "", "launch_time": ""}]

            with (
                mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                mock.patch.object(self.cnmo, "progress", progress),
                mock.patch.object(self.cnmo, "INCREMENTAL_MODE", True),
                mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 1),
                mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 0),
                mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                mock.patch.object(self.cnmo, "AUTO_MODE", True),
                mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                mock.patch.object(self.cnmo, "crawl_list_page", side_effect=list_page) as crawl_list,
                mock.patch.object(self.cnmo, "crawl_detail_page", return_value={"型号": "新机", "上市时间": "2026"}),
            ):
                with self.assertRaises(SystemExit) as first:
                    self.cnmo.step1_crawl_list_and_detail()
                with self.assertRaises(SystemExit) as second:
                    self.cnmo.step1_crawl_list_and_detail()

            self.assertEqual(10, first.exception.code)
            self.assertEqual(10, second.exception.code)
            self.assertEqual([1, 2], [call.args[1] for call in crawl_list.call_args_list])
            self.assertEqual(3, progress["incremental_scan_page"])

    def test_detail_failure_is_resumable_and_does_not_advance_full_page(self) -> None:
        for incremental in (True, False):
            with self.subTest(incremental=incremental), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                data_dir = root / "data"
                json_dir = root / "json"
                data_dir.mkdir()
                json_dir.mkdir()
                progress_path = root / "progress.json"
                progress = {
                    "crawled_pages": [],
                    "crawled_phones": [],
                    "current_page": 1,
                    "incremental_scan_page": 1,
                    "total_phones": 0,
                }
                list_results = [
                    [{"id": "failed", "name": "失败机型", "price": "", "launch_time": ""}],
                    [],
                ]
                with (
                    mock.patch.object(self.cnmo, "data_dir", str(data_dir)),
                    mock.patch.object(self.cnmo, "cnmo_json_dir", str(json_dir)),
                    mock.patch.object(self.cnmo, "progress_file", str(progress_path)),
                    mock.patch.object(self.cnmo, "progress", progress),
                    mock.patch.object(self.cnmo, "INCREMENTAL_MODE", incremental),
                    mock.patch.object(self.cnmo, "MAX_PAGES_PER_RUN", 0),
                    mock.patch.object(self.cnmo, "MAX_PHONES_PER_RUN", 0),
                    mock.patch.object(self.cnmo, "MAX_TIME_PER_STEP", 0),
                    mock.patch.object(self.cnmo, "AUTO_MODE", True),
                    mock.patch.object(self.cnmo, "get_session", return_value=mock.Mock()),
                    mock.patch.object(self.cnmo, "crawl_list_page", side_effect=list_results),
                    mock.patch.object(self.cnmo, "crawl_detail_page", return_value=None),
                ):
                    with self.assertRaises(SystemExit) as raised:
                        self.cnmo.step1_crawl_list_and_detail()

                self.assertEqual(10, raised.exception.code)
                self.assertEqual(1, progress["current_page"])
                self.assertEqual(1, progress["incremental_scan_page"])
                self.assertNotIn("failed", progress["crawled_phones"])


class CnmoParamUrlResolutionTests(unittest.TestCase):
    """Regression: parameter page href from CNMO list/detail page can be
    protocol-relative (//product.cnmo.com/...) or path-absolute with
    duplicated domain (/product.cnmo.com/...). Naive BASE_URL + href
    concatenation produced https://product.cnmo.com//product.cnmo.com/...
    causing all 6700 detail fetches to 404."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cnmo = load_script_module("crawl_cnmo_paramurl", ROOT / "scripts" / "crawl_cnmo.py")

    def test_protocol_relative_href_resolves_without_duplicated_domain(self) -> None:
        """href='//product.cnmo.com/1628/1627858/param.shtml' must NOT
        become https://product.cnmo.com//product.cnmo.com/..."""
        resolved = self.cnmo.resolve_param_url(
            "//product.cnmo.com/1628/1627858/param.shtml"
        )
        self.assertEqual(
            "https://product.cnmo.com/1628/1627858/param.shtml",
            resolved,
        )

    def test_absolute_href_returned_as_is(self) -> None:
        resolved = self.cnmo.resolve_param_url(
            "https://product.cnmo.com/cell_phone/123/param.shtml"
        )
        self.assertEqual(
            "https://product.cnmo.com/cell_phone/123/param.shtml",
            resolved,
        )

    def test_path_absolute_with_domain_stripped(self) -> None:
        """href='/product.cnmo.com/1628/1627858/param.shtml' must NOT
        produce https://product.cnmo.com/product.cnmo.com/..."""
        resolved = self.cnmo.resolve_param_url(
            "/product.cnmo.com/1628/1627858/param.shtml"
        )
        self.assertEqual(
            "https://product.cnmo.com/1628/1627858/param.shtml",
            resolved,
        )

    def test_simple_relative_href_joins_to_base(self) -> None:
        resolved = self.cnmo.resolve_param_url("cell_phone/123/param.shtml")
        self.assertEqual(
            "https://product.cnmo.com/cell_phone/123/param.shtml",
            resolved,
        )

    def test_directory_relative_href_joins_against_detail_page(self) -> None:
        resolved = self.cnmo.resolve_param_url(
            "123/param.shtml",
            "https://product.cnmo.com/cell_phone/index123.shtml",
        )
        self.assertEqual(
            "https://product.cnmo.com/cell_phone/123/param.shtml",
            resolved,
        )

    def test_path_absolute_without_domain_joins(self) -> None:
        resolved = self.cnmo.resolve_param_url("/cell_phone/123/param.shtml")
        self.assertEqual(
            "https://product.cnmo.com/cell_phone/123/param.shtml",
            resolved,
        )

    def test_http_absolute_url_preserved(self) -> None:
        resolved = self.cnmo.resolve_param_url(
            "http://product.cnmo.com/cell_phone/123/param.shtml"
        )
        self.assertEqual(
            "http://product.cnmo.com/cell_phone/123/param.shtml",
            resolved,
        )

    def test_cross_origin_absolute_and_protocol_relative_urls_are_rejected(self) -> None:
        self.assertIsNone(
            self.cnmo.resolve_param_url("https://evil.example/123/param.shtml")
        )
        self.assertIsNone(
            self.cnmo.resolve_param_url("//evil.example/123/param.shtml")
        )

    def test_embedded_domain_prefix_requires_path_boundary(self) -> None:
        self.assertIsNone(
            self.cnmo.resolve_param_url(
                "/product.cnmo.com.evil/123/param.shtml"
            )
        )

    def test_query_and_fragment_are_preserved_for_param_path(self) -> None:
        resolved = self.cnmo.resolve_param_url(
            "//product.cnmo.com/123/param.shtml?from=detail#specs"
        )
        self.assertEqual(
            "https://product.cnmo.com/123/param.shtml?from=detail#specs",
            resolved,
        )

    def test_param_name_in_query_does_not_make_non_param_path_valid(self) -> None:
        self.assertIsNone(
            self.cnmo.resolve_param_url(
                "https://product.cnmo.com/redirect.shtml?next=param.shtml"
            )
        )

    def test_empty_or_blank_href_returns_none(self) -> None:
        self.assertIsNone(self.cnmo.resolve_param_url(""))
        self.assertIsNone(self.cnmo.resolve_param_url("   "))

    def test_parameter_http_failure_returns_none(self) -> None:
        detail_response = requests.Response()
        detail_response.status_code = 200
        detail_response._content = (
            b'<html><h1>Test Phone</h1>'
            b'<a href="//product.cnmo.com/123/param.shtml">params</a></html>'
        )
        parameter_response = requests.Response()
        parameter_response.status_code = 404
        session = mock.Mock()
        session.get.side_effect = [detail_response, parameter_response]

        self.assertIsNone(self.cnmo.crawl_detail_page(session, "123"))
        self.assertEqual(
            "https://product.cnmo.com/123/param.shtml",
            session.get.call_args_list[1].args[0],
        )


class ThreeSourceValidationStatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_three_source", ROOT / "scripts" / "merge_phones.py")

    @staticmethod
    def source_row(seed: str, **overrides: str) -> dict[str, str]:
        row = {
            "处理器": f"处理器-{seed}",
            "内存": f"内存-{seed}",
            "存储": f"存储-{seed}",
            "屏幕": f"屏幕-{seed}",
            "电池": f"电池-{seed}",
            "摄像头参数": f"摄像头-{seed}",
            "上市时间": f"2026年0{seed}月01日",
        }
        row.update(overrides)
        return row

    def test_three_complete_equal_sources_are_three_source_consistent(self) -> None:
        rows = {
            "中关村在线": self.source_row("1"),
            "太平洋电脑网": self.source_row("1"),
            "CNMO": self.source_row("1"),
        }

        status, differences = self.merge.classify_source_agreement(rows)

        self.assertEqual("三源一致", status)
        self.assertEqual("-", differences)

    def test_missing_third_reading_does_not_hide_two_source_conflict(self) -> None:
        rows = {"中关村在线": {"电池": "5000mAh", "处理器": "骁龙"},
                "太平洋电脑网": {"电池": "4600mAh", "处理器": "骁龙"}, "CNMO": {"处理器": "骁龙"}}
        status, differences = self.merge.classify_source_agreement(rows)
        self.assertEqual(status, "三源差异")
        self.assertIn("CNMO缺失电池", differences)
        self.assertIn("4600mAh", differences)
        self.assertEqual(self.merge.field_evidence(rows)["电池"]["状态"], "冲突")

    def test_spec_readings_separate_units_and_modes(self) -> None:
        rows = {"中关村在线": {"存储": "1TB|UFS 4.0", "内存": "12GB|LPDDR5X",
                              "电池": "典型容量5000mAh 额定容量4900mAh", "有线充电": "80W|无线反向充电5W"},
                "CNMO": {"存储": "1024GB", "内存": "12GB|LPDDR5", "电池": "4900mAh(额定值)", "无线充电": "50W"}}
        evidence = self.merge.field_evidence(rows)
        self.assertEqual(evidence["存储"]["状态"], "一致")
        self.assertEqual(evidence["内存"]["状态"], "一致")
        self.assertEqual(evidence["内存类型"]["状态"], "冲突")
        self.assertEqual(evidence["电池额定容量"]["状态"], "一致")
        self.assertEqual(evidence["电池典型容量"]["值"], {"中关村在线": "5000mAh"})
        self.assertEqual(evidence["无线充电"]["值"], {"CNMO": "50W"})
        self.assertEqual(evidence["无线反向充电"]["值"], {"中关村在线": "无线反向充电5W"})

    def test_mixed_quotes_and_source_link_boundaries(self) -> None:
        record = self.merge.source_record("CNMO", {"id": "123", "价格": "￥2999￥3299",
                                                  "url": "https://product.cnmo.com.evil.example/x"})
        self.assertEqual((record["date"], record["url"], record["price"]), ("", "", ""))
        self.assertEqual(record["inferredUrl"], "https://product.cnmo.com/cell_phone/index123.shtml")
        clean = self.merge.source_record("中关村在线", {"phone_id": "456", "参考报价": "￥3999￥3999",
            "url": "https://detail.zol.com.cn/cell_phone/index456.shtml?ref=test", "crawl_time": "2026-07-12T09:23:45"})
        self.assertEqual((clean["price"], clean["date"], clean["id"]), ("3999", "2026-07-12", "456"))
        self.assertEqual(clean["url"], "https://detail.zol.com.cn/cell_phone/index456.shtml")

    def test_version_conflict_is_not_evidence_for_other_sku(self) -> None:
        self.assertEqual(self.merge.capacity_values("256GB|MicroSD卡|1TB"), {256})
        self.assertEqual(self.merge.capacity_values("256GB|512GB|1TB"), {256, 512, 1024})
        a = {"型号": "iQOO 15(12GB/256GB)", "内存": "16GB", "存储": "256GB", "价格": "4599"}
        b = dict(a, 内存="12GB", 价格="3999")
        merged = self.merge.merge_verified_rows([a], [b], self.merge.collect_fields([a, b]))
        self.assertEqual(len(merged), 2)
        self.assertIn("版本核对", merged[0]["补抓字段"])
        self.assertEqual(merged[0]["版本键"], "")
        self.assertEqual(merged[0]["来源记录"][0]["price"], "")
        self.assertTrue(merged[1]["版本键"].endswith("|12+256"))

    def test_brand_identity_and_sku_boundaries(self) -> None:
        a = {"型号": "华为 Pura 90（12GB/1TB）"}
        b = {"品牌": "HUAWEI", "型号": "Pura90(12+1024GB)"}
        self.assertEqual(self.merge.version_key(a), self.merge.version_key(b))
        self.assertNotEqual(self.merge.family_key({"型号": "示例 5G"}), self.merge.family_key({"型号": "示例 4G"}))
        self.assertNotEqual(self.merge.family_key({"型号": "示例(青春版)"}), self.merge.family_key({"型号": "示例"}))
        self.assertEqual(self.merge.model_storage_signatures({"内存": "8GB|16GB", "存储": "256GB|512GB"}), set())

    def test_two_equal_sources_do_not_hide_third_source_conflict(self) -> None:
        source_names = ("中关村在线", "太平洋电脑网", "CNMO")
        for equal_pair in ((0, 1), (0, 2), (1, 2)):
            with self.subTest(equal_pair=equal_pair):
                rows = {
                    name: self.source_row("1" if index in equal_pair else "2")
                    for index, name in enumerate(source_names)
                }

                status, differences = self.merge.classify_source_agreement(rows)

                self.assertEqual("三源差异", status)
                self.assertNotEqual("-", differences)

    def test_three_complete_different_sources_are_three_source_different(self) -> None:
        rows = {
            "中关村在线": self.source_row("1"),
            "太平洋电脑网": self.source_row("2"),
            "CNMO": self.source_row("3"),
        }

        status, differences = self.merge.classify_source_agreement(rows)

        self.assertEqual("三源差异", status)
        self.assertIn("处理器", differences)

    def test_missing_key_field_skips_field_but_keeps_consistency_judgement(self) -> None:
        # 新语义（朝多源一致努力）：任一源缺失的字段不参与比对（该源无信息），
        # 只要存在双方都有值的字段就继续判定；缺失字段作为提示保留在差异文本。
        rows = {
            "中关村在线": self.source_row("1"),
            "太平洋电脑网": self.source_row("1", 电池="暂无"),
            "CNMO": self.source_row("1"),
        }

        status, differences = self.merge.classify_source_agreement(rows)

        self.assertEqual("三源一致", status)
        self.assertIn("太平洋电脑网缺失电池", differences)

    def test_all_validation_fields_missing_stays_unverified(self) -> None:
        # 全部验证字段都缺失才判多源未校验
        rows = {
            "中关村在线": self.source_row("1", 处理器="", 内存="", 存储="", 屏幕="", 电池="", 摄像头参数="", 上市时间=""),
            "太平洋电脑网": self.source_row("1", 处理器="", 内存="", 存储="", 屏幕="", 电池="", 摄像头参数="", 上市时间=""),
        }
        status, differences = self.merge.classify_source_agreement(rows)
        self.assertEqual("多源未校验", status)

    def test_single_source_missing_field_still_detects_real_conflict(self) -> None:
        # 缺字段不掩盖真实冲突：可比对字段有冲突仍判差异
        rows = {
            "中关村在线": self.source_row("1", 内存="12GB", 处理器=""),
            "CNMO": self.source_row("1", 内存="16GB", 处理器=""),
        }
        status, differences = self.merge.classify_source_agreement(rows)
        self.assertEqual("双源差异", status)
        self.assertIn("内存", differences)


    def test_cnmo_match_reclassifies_from_actual_three_source_values(self) -> None:
        shared = self.source_row("1")
        zol = [{"型号": "测试 Pro（12GB/512GB）", **shared}]
        pconline = [{"型号": "测试 Pro（12GB/512GB）", **shared}]
        cnmo = [{"型号": "测试 Pro(12GB+512GB)", **shared}]
        fields = self.merge.FIXED + list(self.merge.VALIDATION_FIELDS)

        merged = self.merge.merge_verified_rows(zol, pconline, fields)
        appended, matched = self.merge.append_unique_single_source(merged, cnmo, "CNMO")

        self.assertEqual([], appended)
        self.assertEqual(1, matched)
        self.assertEqual("中关村在线+太平洋电脑网+CNMO", merged[0]["数据来源"])
        self.assertEqual("三源一致", merged[0]["验证状态"])
        self.assertEqual("-", merged[0]["交叉验证差异"])


    def test_raw_cnmo_aliases_are_normalized_before_three_source_classification(self) -> None:
        shared = self.source_row("1")
        raw_cnmo = {
            "型号": "测试 Pro(12GB+512GB)",
            **{key: value for key, value in shared.items() if key not in {"电池", "摄像头参数"}},
            "电池类型": shared["电池"],
            "后置相机": shared["摄像头参数"],
        }
        normalized_cnmo = self.merge.norm_rows([raw_cnmo], "CNMO")[0]
        zol = [{"型号": "测试 Pro（12GB/512GB）", **shared}]
        pconline = [{"型号": "测试 Pro（12GB/512GB）", **shared}]
        fields = self.merge.FIXED + list(self.merge.VALIDATION_FIELDS)

        merged = self.merge.merge_verified_rows(zol, pconline, fields)
        appended, matched = self.merge.append_unique_single_source(merged, [normalized_cnmo], "CNMO")

        self.assertEqual([], appended)
        self.assertEqual(1, matched)
        self.assertEqual(shared["电池"], normalized_cnmo["电池"])
        self.assertEqual(shared["摄像头参数"], normalized_cnmo["摄像头参数"])
        self.assertEqual("三源一致", merged[0]["验证状态"])


class MergeCnmoCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_regression", ROOT / "scripts" / "merge_phones.py")

    def test_audited_equivalent_headers_merge_without_collapsing_distinct_network_or_capacity_fields(self) -> None:
        row = self.merge.norm_rows(
            [
                {
                    "型号": "测试手机",
                    "定位导航": "GPS+北斗",
                    "定位系统": "支持GPS",
                    "WiFi(WLAN)": "Wi-Fi 7",
                    "WLAN功能": "支持802.11be",
                    "NFC": "支持NFC",
                    "NFC功能": "支持",
                    "机身颜色": "黑色，白色",
                    "手机颜色": "黑色,白色",
                    "容量扩展": "支持MicroSD",
                    "扩展容量": "1TB",
                    "网络模式": "双卡双待",
                    "网络类型": "5G，4G",
                    "网络制式": "全网通5G",
                    " 未审计字段 ": "保留原键",
                }
            ],
            "CNMO",
        )[0]

        self.assertEqual("GPS+北斗|支持GPS", row["定位导航"])
        self.assertEqual("Wi-Fi 7|支持802.11be", row["WLAN功能"])
        self.assertEqual("支持NFC|支持", row["NFC"])
        self.assertEqual("黑色，白色|黑色,白色", row["手机颜色"])
        for alias in ("定位系统", "WiFi(WLAN)", "NFC功能", "机身颜色"):
            self.assertNotIn(alias, row)
        self.assertEqual("支持MicroSD", row["容量扩展"])
        self.assertEqual("1TB", row["扩展容量"])
        self.assertNotIn("存储", row)
        self.assertEqual("双卡双待", row["网络模式"])
        self.assertEqual("5G，4G", row["网络类型"])
        self.assertEqual("全网通5G", row["网络制式"])
        self.assertEqual("保留原键", row[" 未审计字段 "])

    def test_memory_and_storage_keep_only_objective_specifications(self) -> None:
        row = self.merge.norm_rows(
            [
                {
                    "型号": "测试手机",
                    "内存": "16GB>游戏运行流畅纠错",
                    "RAM存储类型": "LPDDR5X Ultra>纠错",
                    "存储": "256GB>5.2万张照片2.2万首歌曲纠错",
                    "ROM存储类型": "UFS 4.0>纠错",
                    "存储卡": "无扩展卡功能>纠错",
                }
            ],
            "中关村在线",
        )[0]

        self.assertEqual("16GB|LPDDR5X Ultra", row["内存"])
        self.assertEqual("256GB|UFS 4.0", row["存储"])
        self.assertIn("无扩展卡功能", row["容量扩展"])
        self.assertNotIn("游戏运行", row["内存"])
        self.assertNotRegex(row["存储"], r"照片|歌曲")

    def test_pure_memory_and_storage_marketing_copy_becomes_missing(self) -> None:
        self.assertEqual("-", self.merge.clean_spec_value("内存", "游戏运行良好纠错"))
        self.assertEqual("-", self.merge.clean_spec_value("存储", "约5.2万张照片、2.2万首歌曲纠错"))

    def test_matching_capacity_adds_cnmo_coverage_without_faking_verification(self) -> None:
        base = [
            {"型号": "测试 Pro（8GB/256GB）", "数据来源": "中关村在线", "验证状态": "单源"},
            {"型号": "测试 Pro（12GB/512GB）", "数据来源": "中关村在线", "验证状态": "单源"},
        ]
        extra = [{"型号": "测试 Pro(12GB+512GB)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual([], appended)
        self.assertEqual(1, matched)
        self.assertEqual("中关村在线", base[0]["数据来源"])
        self.assertEqual("中关村在线+CNMO", base[1]["数据来源"])
        self.assertEqual("多源未校验", base[1]["验证状态"])

    def test_conflicting_source_ids_keep_cnmo_baseline_identity(self) -> None:
        base = [
            {
                "手机ID": "1397100",
                "品牌": "荣耀",
                "型号": "荣耀Magic3",
                "存储": "128GB•手机rom是什么•查看所有128GB荣耀,256GB",
                "内存": "8GB",
                "数据来源": "太平洋电脑网",
                "验证状态": "单源",
            }
        ]
        extra = [
            {
                "手机ID": "1624724",
                "品牌": "荣耀",
                "型号": "荣耀Magic3(8+128GB)",
                "存储": "128GB",
                "内存": "8GB",
                "数据来源": "CNMO",
                "验证状态": "单源",
            }
        ]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual(0, matched)
        self.assertEqual(["1624724"], [r["手机ID"] for r in appended])
        self.assertEqual("1397100", base[0]["手机ID"])
        self.assertEqual("太平洋电脑网", base[0]["数据来源"])
        self.assertNotIn("关联手机ID", base[0])

    def test_cnmo_single_source_scope_keeps_china_and_global_best_sellers(self) -> None:
        allowed_rows = [
            {"品牌": "荣耀", "型号": "荣耀X80i(8GB+256GB)"},
            {"品牌": "苹果", "型号": "苹果iPhone16 Pro Max(1TB)"},
            {"品牌": "三星", "型号": "三星Galaxy S26 Ultra(16GB+1TB)"},
            {"品牌": "", "型号": "WIKO Hi 畅享 60s(256GB)"},
            {"品牌": "", "型号": "Hi畅享60s(256GB)"},
            {"品牌": "", "型号": "ROG游戏手机9 Pro(24+1TB)"},
            {"品牌": "", "型号": "Hi nova 10 Pro(8+256GB)"},
            {"品牌": "", "型号": "天翼铂顿S9 5G"},
        ]

        for row in allowed_rows:
            with self.subTest(model=row["型号"]):
                self.assertTrue(self.merge.is_cnmo_single_source_in_publish_scope(row))

    def test_cnmo_single_source_scope_filters_regional_or_non_target_brands(self) -> None:
        filtered_rows = [
            {"品牌": "谷歌", "型号": "谷歌Pixel 8 Pro"},
            {"品牌": "索尼", "型号": "索尼Xperia 1 V(12GB+512GB)"},
            {"品牌": "传音", "型号": "Infinix GT 20 Pro"},
            {"品牌": "诺基亚", "型号": "Nokia 105 4G"},
            {"品牌": "LG", "型号": "LG G9"},
            {"品牌": "", "型号": "ObscureLand X1(4GB+128GB)"},
        ]

        for row in filtered_rows:
            with self.subTest(model=row["型号"]):
                self.assertFalse(self.merge.is_cnmo_single_source_in_publish_scope(row))

    def test_cnmo_capacity_shorthand_matches_full_unit_variant(self) -> None:
        base = [
            {
                "型号": "HUAWEI Mate 60 Pro（12GB/1TB）",
                "数据来源": "中关村在线",
                "验证状态": "单源",
            }
        ]
        extra = [{"型号": "华为Mate60 Pro(12+1T)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual(self.merge.model_key(base[0]), self.merge.model_key(extra[0]))
        self.assertEqual((12, 1024), self.merge.model_storage_signature(extra[0]))
        self.assertEqual([], appended)
        self.assertEqual(1, matched)
        self.assertEqual("中关村在线+CNMO", base[0]["数据来源"])
        self.assertEqual("多源未校验", base[0]["验证状态"])

    def test_network_annotation_preserved_for_matching(self) -> None:
        base = [
            {
                "型号": "测试 Pro（12GB/1TB/5G版）",
                "数据来源": "中关村在线",
                "验证状态": "单源",
            }
        ]
        extra = [{"型号": "测试 Pro(12+1T)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertNotEqual(self.merge.model_key(base[0]), self.merge.model_key(extra[0]))
        self.assertEqual(1, len(appended))
        self.assertEqual(0, matched)
        self.assertEqual("中关村在线", base[0]["数据来源"])

        different_capacity = [{"型号": "测试 Pro(8+1T/5G版)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, different_capacity, "CNMO")
        self.assertEqual(0, matched)
        self.assertEqual(1, len(appended))

    def test_capacity_unknown_base_retains_unique_capacity_extra(self) -> None:
        base = [{"型号": "测试 Pro", "数据来源": "中关村在线", "验证状态": "单源"}]
        extra = [{"型号": "测试 Pro(12+1T)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual((), self.merge.model_storage_signature(base[0]))
        self.assertEqual((12, 1024), self.merge.model_storage_signature(extra[0]))
        self.assertEqual(1, len(appended))
        self.assertEqual(0, matched)
        self.assertEqual("中关村在线", base[0]["数据来源"])
        self.assertEqual("单源", appended[0]["验证状态"])

    def test_model_level_capacity_options_keep_variants_independent(self) -> None:
        base = [
            {
                "型号": "iQOO 13", "品牌": "iQOO", "数据来源": "太平洋电脑网", "验证状态": "单源",
                "内存": "LPDDR5X Ultra", "存储": "256GB|512GB|1TB|UFS 4.0|不支持容量扩展",
            },
        ]
        extra = [{"型号": "iQOO 13(12+512GB)", "数据来源": "CNMO", "验证状态": "单源",
                  "内存": "12GB|LPDDR5x", "存储": "512GB"}]
        self.assertEqual((), self.merge.model_storage_signature(base[0]))
        self.assertEqual((12, 512), self.merge.model_storage_signature(extra[0]))
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual(1, len(appended))
        self.assertEqual(0, matched)
        self.assertEqual("太平洋电脑网", base[0]["数据来源"])
        self.assertEqual("CNMO", appended[0]["数据来源"])

    def test_different_capacity_variants_do_not_cross_match_into_model_level_base(self) -> None:
        """不同容量变体之间不得相互归并：型号级 base 只吸收其容量落在
        字段规格列表内的变体，容量与 base 字段规格互斥的变体保持独立。"""
        base = [
            {
                "型号": "测试 Pro", "品牌": "测试", "数据来源": "太平洋电脑网", "验证状态": "单源",
                "内存": "16GB", "存储": "512GB",
            },
        ]
        extra = [{"型号": "测试 Pro(16GB+1TB)", "数据来源": "CNMO", "验证状态": "单源"}]
        # base 字段规格为 16GB/512GB，extra 是 16GB+1TB：存储不落在规格内
        self.assertEqual((16, 512), self.merge.model_storage_signature(base[0]))
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")
        self.assertEqual(0, matched)
        self.assertEqual(1, len(appended))

    def test_capacity_unknown_ambiguous_base_rows_stay_unmatched(self) -> None:
        """无容量候选多于一个时仍不归并（歧义保护）。"""
        base = [
            {"型号": "测试 Pro", "数据来源": "中关村在线", "验证状态": "单源"},
            {"型号": "测试 Pro", "数据来源": "太平洋电脑网", "验证状态": "单源"},
        ]
        extra = [{"型号": "测试 Pro(12+1T)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual(0, matched)
        self.assertEqual(1, len(appended))
        self.assertEqual("中关村在线", base[0]["数据来源"])
        self.assertEqual("太平洋电脑网", base[1]["数据来源"])

    def test_capacity_and_model_annotations_do_not_cross_match(self) -> None:
        cases = [
            ("测试 Pro（12GB/512GB）", "测试 Pro(12+1T)"),
            ("测试 Pro+", "测试 Pro"),
            ("测试 Pro(5G版)", "测试 Pro"),
        ]
        for base_name, extra_name in cases:
            with self.subTest(base=base_name, extra=extra_name):
                base = [{"型号": base_name, "数据来源": "中关村在线", "验证状态": "单源"}]
                extra = [{"型号": extra_name, "数据来源": "CNMO", "验证状态": "单源"}]
                appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

                self.assertEqual(0, matched)
                self.assertEqual(1, len(appended))
                self.assertEqual("中关村在线", base[0]["数据来源"])



    def test_zol_pconline_capacity_variants_do_not_cross_merge(self) -> None:
        zol = [{"型号": "测试 Pro（8GB/256GB）", "品牌": "测试", "数据来源": "中关村在线"}]
        pconline = [{"型号": "测试 Pro（12GB/512GB）", "品牌": "测试", "数据来源": "太平洋电脑网"}]
        fields = self.merge.FIXED + ["品牌"]

        merged = self.merge.merge_verified_rows(zol, pconline, fields)

        self.assertEqual(2, len(merged))
        self.assertEqual(["中关村在线", "太平洋电脑网"], [row["数据来源"] for row in merged])

    def test_zol_pconline_matching_one_capacity_does_not_drop_other_pconline_variants(self) -> None:
        zol = [{"型号": "测试 Pro（8GB/256GB）", "品牌": "测试", "数据来源": "中关村在线"}]
        pconline = [
            {"型号": "测试 Pro（8GB/256GB）", "品牌": "测试", "数据来源": "太平洋电脑网"},
            {"型号": "测试 Pro（12GB/512GB）", "品牌": "测试", "数据来源": "太平洋电脑网"},
        ]
        fields = self.merge.FIXED + ["品牌"]

        merged = self.merge.merge_verified_rows(zol, pconline, fields)

        self.assertEqual(2, len(merged))
        self.assertEqual("中关村在线+太平洋电脑网", merged[0]["数据来源"])
        self.assertEqual("太平洋电脑网", merged[1]["数据来源"])

    def test_trailing_capacity_text_is_removed_without_merging_plus_models(self) -> None:
        equal_pairs = [
            ("华为畅享 90 256GB", "华为畅享 90(256GB)"),
            ("华为nova 12 256GB", "华为nova 12(256GB)"),
            ("华为Pura 90 12GB+512GB", "华为 Pura90(12GB+512GB)"),
        ]
        for left, right in equal_pairs:
            with self.subTest(left=left, right=right):
                self.assertEqual(self.merge.model_key({"型号": left}), self.merge.model_key({"型号": right}))

        different_pairs = [
            ("OPPO Find X8s(16GB/1TB)", "OPPO Find X8s+(16GB+1TB)"),
            ("荣耀70 Pro（8GB/256GB）", "荣耀70 Pro+(8+256GB)"),
        ]
        for left, right in different_pairs:
            with self.subTest(left=left, right=right):
                self.assertNotEqual(self.merge.model_key({"型号": left}), self.merge.model_key({"型号": right}))

    def test_rsr_porsche_marketing_suffix_matches_plain_rsr_model(self) -> None:
        base = [
            {
                "型号": "荣耀Magic6 RSR保时捷设计",
                "内存": "24GB",
                "存储": "1TB",
                "数据来源": "太平洋电脑网",
                "验证状态": "单源",
            }
        ]
        extra = [
            {
                "型号": "荣耀Magic6 RSR(24+1T)",
                "数据来源": "CNMO",
                "验证状态": "单源",
            }
        ]

        self.assertEqual(self.merge.model_key(base[0]), self.merge.model_key(extra[0]))
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual([], appended)
        self.assertEqual(1, matched)
        self.assertEqual("太平洋电脑网+CNMO", base[0]["数据来源"])
        self.assertNotEqual(
            self.merge.model_key({"型号": "荣耀Magic6 RSR保时捷设计"}),
            self.merge.model_key({"型号": "荣耀Magic7 RSR"}),
        )

        different_capacity_base = [
            {
                "型号": "荣耀Magic7 RSR保时捷设计",
                "内存": "16GB",
                "存储": "512GB",
                "数据来源": "太平洋电脑网",
                "验证状态": "单源",
            }
        ]
        different_capacity = [
            {
                "型号": "荣耀Magic7 RSR(24+1T)",
                "数据来源": "CNMO",
                "验证状态": "单源",
            }
        ]
        appended, matched = self.merge.append_unique_single_source(
            different_capacity_base, different_capacity, "CNMO"
        )

        self.assertEqual(1, len(appended))
        self.assertEqual(0, matched)
        self.assertEqual("太平洋电脑网", different_capacity_base[0]["数据来源"])

    def test_storage_signature_reads_irregular_and_field_capacity_formats(self) -> None:
        cases = {
            "vivo X300s()16GB/+512GB": (16, 512),
            "vivo X300s(16GB+512GB)": (16, 512),
            "一加11（12GB/256GB/5G版）": (12, 256),
            "华为Pura 90 12GB+512GB": (12, 512),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(expected, self.merge.model_storage_signature({"型号": name}))
        self.assertEqual((16, 512), self.merge.model_storage_signature({"型号": "测试 Pro", "内存": "16GB", "存储": "512GB"}))

    def test_model_key_keeps_t_suffix_that_is_part_of_model_name(self) -> None:
        oneplus_13t = {"型号": "一加13T(12GB+256GB)"}
        oneplus_15t = {"型号": "一加15T(12GB+256GB)"}

        self.assertEqual("oneplus13t", self.merge.model_key(oneplus_13t))
        self.assertEqual("oneplus15t", self.merge.model_key(oneplus_15t))
        self.assertNotEqual(self.merge.model_key(oneplus_13t), self.merge.model_key(oneplus_15t))
        self.assertEqual((12, 256), self.merge.model_storage_signature(oneplus_13t))

    def test_ambiguous_or_different_capacity_stays_as_independent_cnmo_row(self) -> None:
        base = [
            {"型号": "测试 Pro（8GB/256GB）", "数据来源": "中关村在线", "验证状态": "单源"},
            {"型号": "测试 Pro（12GB/512GB）", "数据来源": "太平洋电脑网", "验证状态": "单源"},
        ]
        extra = [{"型号": "测试 Pro(16GB+1TB)", "数据来源": "CNMO", "验证状态": "单源"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")

        self.assertEqual(0, matched)
        self.assertEqual(1, len(appended))
        self.assertEqual("CNMO", appended[0]["数据来源"])
        self.assertTrue(all("CNMO" not in row["数据来源"] for row in base))

    def test_cnmo_load_all_prefers_latest_dated_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            data_dir.mkdir()
            old_path = data_dir / "cnmo_phones_20260710.json"
            new_path = data_dir / "cnmo_phones_20260711.json"
            old_path.write_text(json.dumps([{"手机ID": "same", "价格": "old"}]), encoding="utf-8")
            new_path.write_text(json.dumps([{"手机ID": "same", "价格": "new"}]), encoding="utf-8")
            original_root = getattr(self.merge, "ROOT")
            setattr(self.merge, "ROOT", str(root))
            try:
                rows = self.merge.load_all("data/cnmo_phones_*.json", prefer_latest=True)
            finally:
                setattr(self.merge, "ROOT", original_root)

            self.assertEqual(1, len(rows))
            self.assertEqual("new", rows[0]["价格"])

    def test_publish_guard_drops_future_rows_and_sanitizes_cnmo_price(self) -> None:
        run_day = self.merge.date(2026, 7, 12)
        rows = [
            {"型号": "今天", "上市时间": "2026年07月12日", "价格": "￥3999", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "未来月", "上市时间": "2026年08月", "价格": "2026年08月", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "未知", "上市时间": "待定", "价格": "暂无报价", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
        ]
        guarded = self.merge.guard_publish_rows(rows, source="CNMO", today=run_day)
        self.assertEqual(["今天", "未知"], [row["型号"] for row in guarded])
        self.assertEqual(["3999", ""], [row["价格"] for row in guarded])


class PagesPaginationContractTests(unittest.TestCase):
    def test_pages_keep_adjacent_buttons_and_add_jump_controls(self) -> None:
        html = (ROOT / "docs/phones/index.html").read_text(encoding="utf-8")
        script = (ROOT / "docs/phones/app.js").read_text(encoding="utf-8")
        self.assertIn('id="prevPage"', html)
        self.assertIn('id="nextPage"', html)
        self.assertIn('id="pageJump"', html)
        self.assertIn('id="goPage"', html)
        self.assertIn("function jumpToPage()", script)

    def test_pages_expose_coverage_and_evidence_separately(self) -> None:
        html = (ROOT / "docs/phones/index.html").read_text(encoding="utf-8")
        for field in ("coverageCount", "verifiedCount", "conflictCount", "uncheckedCount", "versionCount"):
            self.assertIn(f'id="{field}"', html)
        self.assertLess(html.index('src="catalogue.js"'), html.index('src="phone-core.js"'))
        self.assertLess(html.index('src="phone-core.js"'), html.index('src="app.js"'))


class CnmoDatasetValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = load_script_module(
            "validate_cnmo_dataset_regression",
            ROOT / "scripts" / "validate_cnmo_dataset.py",
        )

    @staticmethod
    def complete_raw_row(index: int) -> dict[str, str]:
        return {
            "型号": f"测试手机 {index}",
            "处理器": "处理器",
            "内存": "12GB",
            "存储": "256GB",
            "屏幕": "6.7英寸",
            "电池类型": "锂聚合物电池,5000mAh",
            "后置相机": "5000万像素",
            "上市时间": "2026年07月",
        }

    def test_raw_cnmo_aliases_satisfy_normalized_key_fields(self) -> None:
        rows = [self.complete_raw_row(index) for index in range(20)]

        report = self.validator.dataset_quality(rows)

        self.assertEqual(100, report["valid_rate"])
        self.assertEqual(20, report["model_count"])
        self.assertEqual(20, report["field_counts"]["电池"])
        self.assertEqual(20, report["field_counts"]["摄像头参数"])
        self.assertTrue(self.validator.is_valid_dataset(rows, debug=True))

    def test_debug_dataset_rejects_model_and_date_only_rows(self) -> None:
        rows = [
            {"型号": f"测试手机 {index}", "上市时间": "2026年07月"}
            for index in range(20)
        ]

        self.assertFalse(self.validator.is_valid_dataset(rows, debug=True))

    def test_debug_dataset_enforces_twenty_to_thirty_rows(self) -> None:
        self.assertFalse(
            self.validator.is_valid_dataset(
                [self.complete_raw_row(index) for index in range(19)],
                debug=True,
            )
        )
        self.assertFalse(
            self.validator.is_valid_dataset(
                [self.complete_raw_row(index) for index in range(31)],
                debug=True,
            )
        )


class CnmoWorkflowTests(unittest.TestCase):
    def test_workflow_targets_cnmo_proxy_and_marks_done_only_on_complete_scan(self) -> None:
        text = (ROOT / ".github/workflows/crawl-cnmo.yml").read_text(encoding="utf-8")
        self.assertIn(
            'scripts/setup_proxy_runtime.py --github-env "$GITHUB_ENV" --test-url "https://product.cnmo.com/all/product_t1_p1.html"',
            text,
        )
        mark_step = text.split("- name: Mark crawl complete and commit", 1)[1].split("- name: Upload crawl data", 1)[0]
        self.assertIn("steps.validate_data.outputs.has_data", mark_step)
        self.assertIn("MIN_CNMO_COMPLETE_ROWS=200", mark_step)
        self.assertIn('CNMO_ROW_COUNT="${{ steps.validate_data.outputs.cnmo_row_count }}"', mark_step)
        self.assertIn('if [ "$CNMO_ROW_COUNT" -ge "$MIN_CNMO_COMPLETE_ROWS" ] && [ "${{ steps.validate_data.outputs.has_data }}" = "true" ]; then', mark_step)
        self.assertIn('if [ "$DEBUG_LIMIT" = "0" ]; then DEBUG_LIMIT=30; fi', text)
        configure_step = text.split("- name: Configure crawl window", 1)[1].split("- name: Set up Python", 1)[0]
        self.assertIn("DEBUG_MODE: ${{ github.event.inputs.debug_mode || 'false' }}", configure_step)
        validate_step = text.split("- name: Validate generated CNMO data", 1)[1].split("- name: Generate summary", 1)[0]
        self.assertIn('if [ "${{ github.event.inputs.debug_mode || \'false\' }}" = "true" ]; then', validate_step)
        self.assertIn('python3 scripts/validate_cnmo_dataset.py "$DATA_FILE" --debug', validate_step)
        self.assertIn('python3 scripts/validate_cnmo_dataset.py "$DATA_FILE"', validate_step)
        self.assertIn("七个关键字段完整率不低于 70%", validate_step)
        self.assertIn("p['incremental_scan_page']=1", text)
        resumable_block = text.split("if [ $EXIT_CODE -eq 10 ]; then", 1)[1].split("elif [ $EXIT_CODE -ne 0 ]; then", 1)[0]
        self.assertNotIn("git add", resumable_block)
        self.assertNotIn("git_sync_progress.sh", resumable_block)

    def test_merge_completion_requires_cnmo_done_marker(self) -> None:
        text = (ROOT / ".github/workflows/merge-and-deploy.yml").read_text(encoding="utf-8")
        check_step = text.split("- name: 检查半月周期是否完成", 1)[1].split("  merge-data:", 1)[0]
        self.assertIn('CNMO_DONE="crawl_state/cnmo_${CRAWL_PERIOD}.done"', check_step)
        self.assertIn('[ -f "$ZOL_DONE" ] && [ -f "$PCONLINE_DONE" ] && [ -f "$CNMO_DONE" ]', check_step)
        self.assertIn("三个爬虫都已完成", check_step)
        self.assertIn("CNMO完成:", check_step)

    def test_pages_deploy_rejects_tiny_or_shrinking_release(self) -> None:
        text = (ROOT / ".github/workflows/merge-and-deploy.yml").read_text(encoding="utf-8")
        merge_check = text.split("- name: 检查合并结果", 1)[1].split(
            "- name: 发布前校验线上基线超集", 1
        )[0]
        self.assertIn('if [ "$ROWS" -lt 10 ]; then', merge_check)
        self.assertIn("疑似爬虫数据不完整，拒绝发布", merge_check)
        self.assertIn("exit 1", merge_check)
        self.assertIn("scripts/verify_publish_superset.py", text)
        self.assertIn("/tmp/phones-pages-baseline.json", text)
        self.assertIn('"data/merged_phones_${DATE}.json"', text)
        # Pages 部署已拆分为独立工作流（与 Release 经 release:published 事件衔接），
        # deploy-pages job 不再写在 merge-and-deploy.yml 里，改从拆分后的文件取部署段。
        deploy_text = (ROOT / ".github/workflows/deploy-pages.yml").read_text(encoding="utf-8")
        deploy_job = deploy_text.split("  deploy-pages:", 1)[1]
        self.assertIn("scripts/download_verified_release.py", deploy_job)
        self.assertIn("--archive release-files/verified-site.zip", deploy_job)
        self.assertIn("scripts/check_phone_pages.js site", deploy_job)
        self.assertIn('--verify-url "$PAGE_URL"', deploy_job)
        self.assertIn("scripts/verify_publish_superset.py", deploy_job)
        self.assertIn("/tmp/phones-pages-baseline.json site/data/latest.json", deploy_job)
        self.assertNotIn("跳过超集校验", text)
        self.assertNotIn("跳过超集校验", deploy_text)




class MultiSourceSortingTests(unittest.TestCase):
    """docs/phones/app.js 多源优先排序行为（默认单源在后 + 数据来源数排序选项）。"""

    EXTRACT_NODE = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync("docs/phones/app.js", "utf8");
function extractFunction(source, name) {
  const marker = "function " + name + "(";
  const start = source.indexOf(marker);
  if (start === -1) throw new Error("function not found: " + name);
  const braceIdx = source.indexOf("{", start);
  let depth = 0, i = braceIdx;
  for (; i < source.length; i++) {
    if (source[i] === "{") depth++;
    else if (source[i] === "}") { depth--; if (depth === 0) break; }
  }
  return source.slice(start, i + 1);
}
const helpers = ["normalizeText", "atomicSources", "sourceCount", "isSingleSource",
  "parseCustomOrder", "customOrderIndex", "compareRowsByLevel", "activeSortLevels", "sortRows"];
let harness = "";
helpers.forEach(function (h) { harness += extractFunction(code, h) + "\n"; });
const scfStart = code.indexOf("var SOURCE_COUNT_FIELD");
harness += code.slice(scfStart, code.indexOf(";", scfStart) + 1) + "\n";
harness += "globalThis.__t = { atomicSources, sourceCount, compareRowsByLevel, sortRows, SOURCE_COUNT_FIELD };";
const sandbox = { globalThis: {}, console, JSON, Math, Set, Array, Object, String, Number, RegExp, parseInt, parseFloat, isNaN, isFinite };
sandbox.globalThis = sandbox;
sandbox.state = { sortLevels: [], sortField: "" };
sandbox.activeSortLevels = function () {
  const lv = (sandbox.state.sortLevels || []).filter(function (l) { return l && l.field; });
  if (!lv.length && sandbox.state.sortField) lv.push({ field: sandbox.state.sortField, dir: "asc", customOrder: "" });
  return lv;
};
vm.createContext(sandbox);
sandbox.window = sandbox;
vm.runInContext(fs.readFileSync("docs/phones/catalogue.js", "utf8"), sandbox);
vm.runInContext(fs.readFileSync("docs/phones/phone-core.js", "utf8"), sandbox);
vm.runInContext(harness, sandbox);
const t = sandbox.globalThis.__t;
const rows = [
  { id: 1, "数据来源": "中关村在线" },
  { id: 2, "数据来源": "中关村在线+CNMO" },
  { id: 3, "数据来源": "太平洋电脑网" },
  { id: 4, "数据来源": "中关村在线+太平洋电脑网+CNMO" },
  { id: 5, "数据来源": "CNMO" },
];
const cases = {};
cases.defaultOrder = t.sortRows(rows).map(r => r.id);
sandbox.state.sortLevels = [{ field: t.SOURCE_COUNT_FIELD, dir: "asc", customOrder: "" }];
cases.explicitAsc = t.sortRows(rows).map(r => r.id);
sandbox.state.sortLevels = [{ field: t.SOURCE_COUNT_FIELD, dir: "desc", customOrder: "" }];
cases.explicitDesc = t.sortRows(rows).map(r => r.id);
sandbox.state.sortLevels = [{ field: "价格", dir: "asc", customOrder: "" }];
const rowsP = [
  { id: "a", "数据来源": "CNMO", "价格": "5000" },
  { id: "b", "数据来源": "中关村在线", "价格": "1000" },
  { id: "c", "数据来源": "中关村在线+CNMO", "价格": "3000" },
  { id: "d", "数据来源": "太平洋电脑网+CNMO", "价格": "9000" },
];
cases.priceSort = t.sortRows(rowsP).map(r => r.id);
cases.compareAsc = t.compareRowsByLevel(
  { "数据来源": "中关村在线" }, { "数据来源": "CNMO+太平洋电脑网" },
  { field: t.SOURCE_COUNT_FIELD, dir: "asc", customOrder: "" });
process.stdout.write(JSON.stringify(cases));
"""

    def _run_extract(self) -> dict:
        result = subprocess.run(
            ["node", "-e", self.EXTRACT_NODE],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return json.loads(result.stdout)

    def test_default_sort_places_single_source_after_all_multi_source(self) -> None:
        cases = self._run_extract()
        # 默认（无排序）：多源在前（按源数降序），单源在后且保持相对顺序
        self.assertEqual(cases["defaultOrder"], [4, 2, 1, 3, 5])

    def test_explicit_source_count_field_controls_direction(self) -> None:
        cases = self._run_extract()
        # 显式"数据来源数"升序 = 单源优先
        self.assertEqual(cases["explicitAsc"], [1, 3, 5, 2, 4])
        # 显式降序 = 多源优先（三源在最前）
        self.assertEqual(cases["explicitDesc"], [4, 2, 1, 3, 5])

    def test_user_price_sort_keeps_multi_source_first(self) -> None:
        cases = self._run_extract()
        # 用户按价格排序时，多源仍隐式排在最前（c、d 为多源）
        self.assertEqual(cases["priceSort"], ["c", "d", "b", "a"])

    def test_compare_rows_by_level_source_count(self) -> None:
        cases = self._run_extract()
        self.assertLess(cases["compareAsc"], 0)




class ValidationSemanticEquivalenceTests(unittest.TestCase):
    """validation_value_equal 语义等价回退：格式不同但含义相同不算差异，
    真实量值差异（同单位不同数值）必须判为差异。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_semantic", ROOT / "scripts" / "merge_phones.py")

    def test_capacity_detail_vs_plain_capacity_is_equal(self) -> None:
        # ZOL 存储带技术规格 vs CNMO 纯容量：交集非空视为一致
        self.assertTrue(self.merge.validation_value_equal(
            "存储", "256GB|UFS 3.1|不支持容量扩展", "256GB"))
        self.assertTrue(self.merge.validation_value_equal(
            "存储", "256GB|UFS 4.0", "256GB"))

    def test_battery_marketing_copy_vs_spec_is_equal(self) -> None:
        self.assertTrue(self.merge.validation_value_equal(
            "电池", "5000mAh大电池|不可拆卸式电池", "锂聚合物电池,5000mAh|不支持"))

    def test_memory_multi_config_intersection_is_equal(self) -> None:
        # PConline 多配置 vs CNMO 单配置：交集非空视为一致
        self.assertTrue(self.merge.validation_value_equal(
            "内存", "12GB|16GB", "16GB|LPDDR5x"))

    def test_processor_verbose_vs_short_is_equal(self) -> None:
        self.assertTrue(self.merge.validation_value_equal(
            "处理器", "骁龙 8 Elite Gen5|2×Prime 4.6GHz+6×Performance 3.62GHz|八核",
            "高通骁龙8 Elite Gen5|3nm|Cortex-X4,Cortex-A720"))

    def test_screen_verbose_vs_short_is_equal(self) -> None:
        self.assertTrue(self.merge.validation_value_equal(
            "屏幕", "6.8英寸|OLED|120Hz", "6.8英寸OLED"))

    def test_capacity_conflict_is_real_difference(self) -> None:
        self.assertFalse(self.merge.validation_value_equal("存储", "512GB", "256GB"))
        self.assertFalse(self.merge.validation_value_equal(
            "存储", "512GB|UFS 4.1|不支持容量扩展", "256GB"))

    def test_battery_capacity_conflict_is_real_difference(self) -> None:
        # 同单位数值不同且无交集：必须判为差异（关键词重叠会误判为 1.0）
        self.assertFalse(self.merge.validation_value_equal("电池", "5000mAh", "4500mAh"))
        self.assertFalse(self.merge.validation_value_equal("电池", "5000mAh大电池", "4500mAh"))

    def test_screen_size_conflict_is_real_difference(self) -> None:
        self.assertFalse(self.merge.validation_value_equal("屏幕", "6.8英寸", "6.5英寸"))

    def test_memory_conflict_is_real_difference(self) -> None:
        self.assertFalse(self.merge.validation_value_equal("内存", "8GB", "12GB"))

    def test_processor_conflict_is_real_difference(self) -> None:
        self.assertFalse(self.merge.validation_value_equal("处理器", "骁龙 8 Gen3", "天玑9400"))

    def test_camera_pixel_intersection_is_equal(self) -> None:
        # PConline 传感器描述 vs CNMO 像素列表：主摄像素集合有交集即视为格式差异
        self.assertTrue(self.merge.validation_value_equal(
            "摄像头参数",
            "红外感应,陀螺仪|5000万像素,超广角摄像头，F2.05|5000万像素,潜望长焦摄像头，F2.65",
            "5000+5000+5000万像素|3200万像素|支持20倍数字变焦",
        ))

    def test_camera_pixel_disjoint_is_real_difference(self) -> None:
        # 像素无交集（200万 vs 5000+800万）是真冲突，不得折叠
        self.assertFalse(self.merge.validation_value_equal(
            "摄像头参数", "距离感应|200万像素,黑白摄像头，F2.4", "5000+800万像素|1600万像素",
        ))

    def test_camera_video_spec_vs_pixel_list_is_real_difference(self) -> None:
        # 一侧只有视频规格文本、另一侧只有像素列表：无共同像素，不折叠
        self.assertFalse(self.merge.validation_value_equal(
            "摄像头参数", "视频: 后置最高支持8K视频拍摄，后置慢镜头最高支持1080P",
            "5000+5000+5000万像素|3200万像素",
        ))



class PublishYearFilterTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_pubyear", ROOT / "scripts" / "merge_phones.py")

    def test_old_models_are_dropped_from_publish_rows(self) -> None:
        now = 2026
        min_year = now - 2
        rows = [
            {"型号": "老款", "上市时间": f"{min_year - 2}年10月", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "临界", "上市时间": f"{min_year - 1}年12月", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "新款", "上市时间": f"{min_year}年01月", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "最新", "上市时间": f"{now}年08月", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
        ]
        guarded = self.merge.guard_publish_rows(rows, today=datetime.date(now, 12, 1))
        self.assertEqual([r["型号"] for r in guarded], ["新款", "最新"])

    def test_missing_year_is_kept(self) -> None:
        # 无年份信息不因过滤被丢弃（前端同样只过滤可解析年份的行）
        rows = [
            {"型号": "无年份", "上市时间": "", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
            {"型号": "无日期字段", "品牌": "测试", "处理器": "骁龙8", "屏幕": "6.7英寸", "内存": "12GB", "存储": "256GB"},
        ]
        guarded = self.merge.guard_publish_rows(rows)
        self.assertEqual(len(guarded), 2)

    def test_future_release_still_dropped(self) -> None:
        rows = [{"型号": "未来", "上市时间": "2099年01月", "品牌": "测试"}]
        guarded = self.merge.guard_publish_rows(rows)
        self.assertEqual(guarded, [])

    def test_min_publish_year_constant_matches_frontend(self) -> None:
        app = (ROOT / "docs/phones/app.js").read_text(encoding="utf-8")
        self.assertEqual(self.merge.MIN_PUBLISH_YEAR, self.merge.first_publish_month().year)
        self.assertIn("PhoneCore.inWindow", app)
        today = datetime.date(2026, 7, 1)
        self.assertEqual(self.merge.first_publish_month(today), datetime.date(2023, 8, 1))
        self.assertTrue(self.merge.before_publish_window({"上市时间": "2023年,7月31日"}, today))
        self.assertFalse(self.merge.before_publish_window({"上市时间": "2023年，8月"}, today))
        self.assertFalse(self.merge.before_publish_window({"上市时间": "2023年"}, today))



class BaselineYearFilterTests(unittest.TestCase):
    """preserve_baseline / verify_superset 不再向后保留三年外（<2024）旧型号。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_publish_baseline", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_publish_superset", ROOT / "scripts" / "verify_publish_superset.py")

    def test_old_baseline_rows_are_not_carried_forward(self) -> None:
        min_year = datetime.date.today().year - 3
        baseline = [
            {"型号": "老款A", "上市时间": f"{min_year - 3}年10月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "1"},
            {"型号": "老款B", "上市时间": f"{min_year - 1}年06月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "2"},
            {"型号": "新款C", "上市时间": f"{min_year + 1}年03月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "3"},
        ]
        candidate = [
            {"型号": "新款C", "上市时间": f"{min_year + 1}年03月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "3"},
        ]
        merged, missing = self.preserve.preserve_baseline(baseline, candidate)
        self.assertEqual([r["型号"] for r in merged], ["新款C"])
        self.assertEqual(missing, [])
        self.assertTrue(all(not self.verify.is_below_min_publish_year(r) for r in merged))

    def test_boundary_min_year_row_is_kept(self) -> None:
        min_year = datetime.date.today().year - 2
        baseline = [
            {"型号": "临界", "上市时间": f"{min_year}年01月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "1"},
        ]
        candidate = []
        merged, missing = self.preserve.preserve_baseline(baseline, candidate)
        self.assertEqual([r["型号"] for r in merged], ["临界"])
        self.assertEqual(len(missing), 1)

    def test_verify_superset_ignores_old_baseline_rows(self) -> None:
        # candidate 不含旧行时，verify_superset 不应报缺失（旧行已被过滤）
        min_year = datetime.date.today().year - 2
        baseline = [
            {"型号": "老款", "上市时间": f"{min_year - 2}年10月", "数据来源": "CNMO", "品牌": "测试", "手机ID": "1"},
        ]
        candidate = []
        try:
            self.verify.verify_superset(baseline, candidate)
        except ValueError as exc:
            self.fail(f"verify_superset 不应因旧行缺失失败: {exc}")



class MultiSourceRepairAnalysisTests(unittest.TestCase):
    """single_source_repair.analyze_payload 多源差异/未校验统计（朝多源一致努力）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repair = load_script_module("single_source_repair_ms", ROOT / "scripts" / "single_source_repair.py")

    def test_discrepancy_and_unverified_counts(self) -> None:
        rows = [
            {"型号": "A", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
            {"型号": "B", "品牌": "测试", "数据来源": "中关村在线+CNMO", "验证状态": "双源差异"},
            {"型号": "C", "品牌": "测试", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源差异"},
            {"型号": "D", "品牌": "测试", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异"},
            {"型号": "E", "品牌": "测试", "数据来源": "中关村在线+CNMO", "验证状态": "多源未校验"},
            {"型号": "F", "品牌": "测试", "数据来源": "中关村在线+CNMO", "验证状态": ""},
        ]
        report = self.repair.analyze_payload(rows, "phones")
        self.assertEqual(report["discrepancy_count"], 3)
        self.assertEqual(report["unverified_multi_count"], 1)
        self.assertEqual(len(report["top_discrepancies"]), 3)
        self.assertEqual(len(report["top_unverified_multi"]), 1)
        statuses = {r["status"] for r in report["top_discrepancies"]}
        self.assertEqual(statuses, {"双源差异", "三源差异"})

    def test_no_discrepancy_when_all_single(self) -> None:
        rows = [
            {"型号": "A", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
            {"型号": "B", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
        ]
        report = self.repair.analyze_payload(rows, "phones")
        self.assertEqual(report["discrepancy_count"], 0)
        self.assertEqual(report["unverified_multi_count"], 0)

    def test_multi_unverified_requires_two_sources(self) -> None:
        rows = [
            {"型号": "A", "品牌": "测试", "数据来源": "CNMO", "验证状态": "多源未校验"},
        ]
        report = self.repair.analyze_payload(rows, "phones")
        self.assertEqual(report["unverified_multi_count"], 0)



class PerSourceStatsTests(unittest.TestCase):
    """analyze_payload 的 per_source_stats 自发现诊断。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repair = load_script_module("single_source_repair_ps", ROOT / "scripts" / "single_source_repair.py")

    def test_per_source_single_rate(self) -> None:
        rows = [
            {"型号": "A", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
            {"型号": "B", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
            {"型号": "C", "品牌": "测试", "数据来源": "中关村在线+CNMO", "验证状态": "双源一致"},
            {"型号": "D", "品牌": "测试", "数据来源": "中关村在线", "验证状态": "单源"},
        ]
        r = self.repair.analyze_payload(rows, "phones")
        stats = r["per_source_stats"]
        self.assertEqual(stats["CNMO"]["covered"], 3)
        self.assertEqual(stats["CNMO"]["single"], 2)
        self.assertEqual(stats["CNMO"]["single_rate"], round(2 * 100 / 3, 2))
        self.assertEqual(stats["中关村在线"]["covered"], 2)
        self.assertEqual(stats["中关村在线"]["single"], 1)
        self.assertEqual(stats["中关村在线"]["single_rate"], 50.0)

    def test_per_source_single_row(self) -> None:
        rows = [
            {"型号": "A", "品牌": "测试", "数据来源": "CNMO", "验证状态": "单源"},
        ]
        r = self.repair.analyze_payload(rows, "phones")
        self.assertEqual(r["per_source_stats"]["CNMO"], {"covered": 1, "single": 1, "single_rate": 100.0})



class ResidueStripTests(unittest.TestCase):
    """normalize_validation_value 剥离源站页面解析残留（名词解释气泡/链接尾巴）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_residue", ROOT / "scripts" / "merge_phones.py")

    def test_pconline_explainer_bubble_stripped(self) -> None:
        # PConline 名词解释气泡：•XX是什么•查看所有XX品牌
        raw = "打孔屏,多点触摸•多点触摸是什么•查看所有多点触摸iQOO,电容屏|19.8:9|144Hz"
        cleaned = self.merge._strip_residue(raw)
        self.assertNotIn("是什么", cleaned)
        self.assertNotIn("查看所有", cleaned)
        # 气泡连前面的逗号一并被删（正则跨逗号匹配 •XX是什么•查看所有XX 段）
        self.assertEqual(cleaned, "打孔屏,多点触摸|19.8:9|144Hz")

    def test_zol_link_tail_stripped(self) -> None:
        raw = "更多骁龙 8 Elite Gen5手机>，手机性能排行>|2×Prime 4.6GHz+6×Performance 3.62GHz|八核"
        cleaned = self.merge._strip_residue(raw)
        self.assertNotIn("手机>", cleaned)
        self.assertNotIn("排行", cleaned)
        self.assertNotIn("更多", cleaned)
        self.assertIn("2×Prime 4.6GHz", cleaned)

    def test_normalize_integrates_residue_strip(self) -> None:
        a = self.merge.normalize_validation_value("处理器", "骁龙 8 Elite Gen5更多骁龙 8 Elite Gen5手机>，手机性能排行>|2×Prime 4.6GHz|八核")
        b = self.merge.normalize_validation_value("处理器", "高通骁龙8 Elite Gen5|3nm|Cortex-X4")
        # 清理后处理器核心型号语义等价
        self.assertTrue(self.merge.validation_value_equal("处理器", a, b))

    def test_clean_value_unchanged(self) -> None:
        clean = "6.85英寸|AMOLED|144Hz|支持HDR10+"
        self.assertEqual(self.merge._strip_residue(clean), clean)



class DiffTextStripTests(unittest.TestCase):
    """差异文本输出用清洗后的值；存量行差异文本也清洗。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_residue2", ROOT / "scripts" / "merge_phones.py")
        cls.preserve = load_script_module("preserve_publish_baseline2", ROOT / "scripts" / "preserve_publish_baseline.py")

    def test_classify_diff_text_stripped(self) -> None:
        # PCL 屏幕值带名词气泡、CNMO 干净——屏幕真差异（刷新率冲突 60Hz vs 144Hz），
        # 但文本输出应无残留
        rows = {
            "太平洋电脑网": {"处理器": "骁龙 8 Elite Gen5更多骁龙 8 Elite Gen5手机>|八核", "屏幕": "打孔屏,多点触摸•多点触摸是什么•查看所有多点触摸iQOO|60Hz", "存储": "512GB", "内存": "16GB", "电池": "5000mAh", "摄像头参数": "5000万", "上市时间": "2025年10月"},
            "CNMO": {"处理器": "高通骁龙8 Elite Gen5|3nm|八核", "屏幕": "6.85英寸|AMOLED|144Hz", "存储": "512GB", "内存": "16GB", "电池": "5000mAh", "摄像头参数": "5000万", "上市时间": "2025年10月"},
        }
        status, text = self.merge.classify_source_agreement(rows)
        self.assertEqual(status, "双源差异")
        self.assertNotIn("是什么", text)
        self.assertNotIn("手机>", text)
        self.assertIn("打孔屏,多点触摸|60Hz", text)

    def test_preserve_baseline_strips_carried_diff_text(self) -> None:
        baseline = [{
            "型号": "某手机", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源差异",
            "交叉验证差异": "屏幕: 太平洋电脑网=打孔屏•打孔屏是什么•查看所有打孔屏X; CNMO=6.85英寸",
        }]
        candidate: list = []
        merged, _ = self.preserve.preserve_baseline(baseline, candidate)
        self.assertEqual(len(merged), 1)
        self.assertNotIn("是什么", merged[0]["交叉验证差异"])
        self.assertIn("打孔屏", merged[0]["交叉验证差异"])



class PclMergeStrategyTests(unittest.TestCase):
    """PConline 爬虫字段合并：规格值（尺寸/容量）优先，不因"保留较长"丢失。"""

    def _load_crawler(self):
        if str(ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(ROOT / "scripts"))
        spec = importlib.util.spec_from_file_location(
            "crawl_pconline_merge_tests", ROOT / "scripts" / "crawl_pconline.py")
        module = importlib.util.module_from_spec(spec)
        # 模块顶层会执行 argparse，需要 mock sys.argv
        with mock.patch.object(sys, "argv", ["crawl_pconline.py"]):
            spec.loader.exec_module(module)
        return module

    def test_screen_size_kept_ahead_of_type(self) -> None:
        module = self._load_crawler()
        phone = {
            "屏幕大小": "6.85英寸",
            "屏幕类型": "打孔屏,多点触摸",
            "屏幕比例": "19.8:9",
            "屏幕刷新率": "144Hz",
        }
        r = module.normalize_phone_fields(phone)
        self.assertIn("6.85英寸", r["屏幕"])
        self.assertTrue(r["屏幕"].startswith("6.85英寸"), r["屏幕"])

    def test_battery_capacity_kept(self) -> None:
        module = self._load_crawler()
        phone = {"电池类型": "不可拆卸式电池", "电池容量": "7400mAh"}
        r = module.normalize_phone_fields(phone)
        self.assertIn("7400mAh", r["电池"])
        self.assertTrue(r["电池"].startswith("7400mAh"), r["电池"])

    def test_memory_capacity_kept_ahead_of_type(self) -> None:
        # PConline 参数页 运行内存（容量）与 运存类型 同时映射到 内存：
        # "保留较长"会把 16GB 丢掉只剩 LPDDR5X Ultra，导致与 CNMO 的
        # 16GB|LPDDR5x 无法按容量交集判为一致（线上内存差异主因）。
        module = self._load_crawler()
        phone = {"运行内存": "16GB", "运存类型": "LPDDR5X Ultra"}
        r = module.normalize_phone_fields(phone)
        self.assertIn("16GB", r["内存"])
        self.assertTrue(r["内存"].startswith("16GB"), r["内存"])

    def test_storage_capacity_kept_ahead_of_type(self) -> None:
        module = self._load_crawler()
        phone = {"ROM容量": "256GB,512GB,1TB", "ROM存储类型": "UFS 4.0"}
        r = module.normalize_phone_fields(phone)
        self.assertIn("256GB", r["存储"])

    def test_single_value_unchanged(self) -> None:
        module = self._load_crawler()
        r = module.normalize_phone_fields({"屏幕类型": "打孔屏,多点触摸"})
        self.assertEqual(r["屏幕"], "打孔屏,多点触摸")

    def test_merged_screen_equals_cnmo_by_size(self) -> None:
        # 端到端：拼接后屏幕与 CNMO 尺寸交集一致
        sys.path.insert(0, str(ROOT / "scripts"))
        import merge_phones  # noqa: F401
        merge = load_script_module("merge_phones_pcltest", ROOT / "scripts" / "merge_phones.py")
        screen = "6.85英寸|打孔屏,多点触摸"
        self.assertTrue(merge.validation_value_equal("屏幕", screen, "6.85英寸|AMOLED|144Hz|支持HDR10+"))



class DiscrepancyPatternTests(unittest.TestCase):
    """analyze_payload 的字段级差异模式诊断（自发现根因线索）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repair = load_script_module("single_source_repair_patterns", ROOT / "scripts" / "single_source_repair.py")

    def _rows(self):
        return [
            {
                "型号": "A手机", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "屏幕: 太平洋电脑网=打孔屏,多点触摸|144Hz; CNMO=6.85英寸|AMOLED|144Hz；电池: 太平洋电脑网=不可拆卸式电池; CNMO=锂聚合物电池,7000mAh|不支持；上市时间: 太平洋电脑网=2025年,10月20日; CNMO=2025年10月",
            },
            {
                "型号": "B手机", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "电池: 太平洋电脑网=不可拆卸式电池; CNMO=锂聚合物电池,5000mAh",
            },
            {
                "型号": "C手机", "数据来源": "中关村在线+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "存储: 中关村在线=256GB|UFS 3.1; CNMO=512GB|UFS 4.0",
            },
        ]

    def test_pattern_counts(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        dp = r["discrepancy_patterns"]
        self.assertGreaterEqual(dp["patterns"].get("screen_missing_size", 0), 1)
        self.assertGreaterEqual(dp["patterns"].get("battery_missing_capacity", 0), 1)
        self.assertGreaterEqual(dp["patterns"].get("date_granularity", 0), 1)
        for field in ("电池", "屏幕", "上市时间"):
            self.assertIn(field, dp["field_discrepancies"])

    def test_pattern_samples_present(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        dp = r["discrepancy_patterns"]
        for key in ("screen_missing_size", "battery_missing_capacity", "date_granularity"):
            self.assertIn(key, dp["samples"])

    def test_camera_embedded_video_labels_are_not_field_discrepancies(self) -> None:
        # 摄像头参数值内部的全角分号子标签（"视频:/前置视频:"，derive_camera_summary 输出）
        # 不得被当作独立验证字段计数，摄像头块也不得因内部全角分号被截断。
        rows = [
            {
                "型号": "A手机", "品牌": "测试", "数据来源": "中关村在线+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "摄像头参数: 中关村在线=视频: 后置最高支持8K视频拍摄；前置视频: 最高支持4K视频拍摄; CNMO=5000+5000+5000万像素|3200万像素",
            },
        ]
        dp = self.repair.analyze_payload(rows, "phones")["discrepancy_patterns"]
        self.assertIn("摄像头参数", dp["field_discrepancies"])
        self.assertNotIn("视频", dp["field_discrepancies"])
        self.assertNotIn("前置视频", dp["field_discrepancies"])



class MergeableScanTests(unittest.TestCase):
    """analyze_payload 的 mergeable_scan：差异明细字段级可归并性扫描。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repair = load_script_module("single_source_repair_mergeable", ROOT / "scripts" / "single_source_repair.py")

    def _rows(self):
        return [
            {
                "型号": "A手机", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "摄像头参数: 太平洋电脑网=5000万像素,超广角摄像头，F2.05; CNMO=5000+5000+5000万像素|3200万像素",
            },
            {
                "型号": "B手机", "数据来源": "中关村在线+CNMO", "验证状态": "双源差异",
                "交叉验证差异": "内存: 中关村在线=16GB|LPDDR5X; CNMO=12GB|LPDDR5x",
            },
            {
                "型号": "C手机", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异",
                "交叉验证差异": "处理器: 中关村在线=骁龙 8 Elite Gen5|2×Prime; 太平洋电脑网=高通骁龙8 Elite Gen5|3nm",
            },
        ]

    def test_mergeable_signals(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        ms = r["mergeable_scan"]
        self.assertGreaterEqual(ms["mergeable_signals"].get("camera_pixel_intersect", 0), 1)
        self.assertGreaterEqual(ms["mergeable_signals"].get("proc_intersect", 0), 1)
        # B 手机 16GB vs 12GB 是真冲突
        self.assertGreaterEqual(ms["conflict_signals"].get("内存_cap_disjoint", 0), 1)

    def test_candidates_include_detail(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        ms = r["mergeable_scan"]
        self.assertTrue(ms["mergeable_candidates"])
        for cand in ms["mergeable_candidates"]:
            self.assertIn("identity", cand)
            self.assertIn("signal", cand)
            self.assertIn("detail", cand)
        self.assertTrue(ms["conflict_candidates"])



class MergeGapScanTests(unittest.TestCase):
    """merge_gap_scan：单源行的跨源可匹配检测（提升多源率）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repair = load_script_module("single_source_repair_gap", ROOT / "scripts" / "single_source_repair.py")

    def _rows(self):
        return [
            # 同型号：CNMO 容量变体 + ZOL 型号级 —— CNMO 行应被检出为 gap
            {"型号": "iQOO 15(12GB+512GB)", "品牌": "iQOO", "内存": "12GB", "存储": "512GB", "数据来源": "CNMO"},
            {"型号": "iQOO 15", "品牌": "iQOO", "内存": "16GB", "存储": "512GB", "数据来源": "中关村在线"},
            # 真单源：其他源没有
            {"型号": "AGM G1S", "品牌": "AGM", "内存": "8GB", "存储": "128GB", "数据来源": "太平洋电脑网"},
        ]

    def test_gap_count(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        mg = r["merge_gap_scan"]
        self.assertGreaterEqual(mg["merge_gap_count"], 1)
        self.assertEqual(mg["single_count"], 3)

    def test_candidates_detail(self) -> None:
        r = self.repair.analyze_payload(self._rows(), "phones")
        mg = r["merge_gap_scan"]
        self.assertTrue(mg["candidates"])
        cand = mg["candidates"][0]
        self.assertEqual(cand["current_sources"], ["CNMO"])
        self.assertIn("中关村在线", cand["other_sources"])
        self.assertIn("base_identity", cand)



class MergeRuleExtTests(unittest.TestCase):
    """4 个新增保守归并规则（年粒度/屏幕缺失侧材质/尺寸容差/内存类型）+ 防误归并。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_rules", ROOT / "scripts" / "merge_phones.py")

    def _equal(self, field, a, b):
        return self.merge._semantic_fallback_equal(field, a, b)

    def test_date_year_only_equal(self) -> None:
        self.assertTrue(self._equal("上市时间", "2026年", "2026年03月"))
        self.assertTrue(self._equal("上市时间", "2025年,12月8日", "2025年"))  # 反向

    def test_date_different_years_real(self) -> None:
        self.assertFalse(self._equal("上市时间", "2025年", "2026年03月"))
        self.assertFalse(self._equal("上市时间", "2025年03月", "2025年11月"))  # 双方都有月

    def test_screen_missing_side_material_equal(self) -> None:
        self.assertTrue(self._equal("屏幕", "6.8英寸|120Hz|AMOLED", "--|柔性AMOLED|10.7亿色数"))

    def test_screen_missing_dash_no_material_side_equal(self) -> None:
        # 缺失侧以 -- 占位符开头且无任何材质/尺寸（CNMO 屏幕字段整体缺失）→ 信息缺失非冲突
        self.assertTrue(self._equal("屏幕", "7.93英寸|打孔屏,折叠屏,多点触摸|120Hz|OLED|P3广色域", "--|10.7亿色数"))
        self.assertTrue(self._equal("屏幕", "6.94英寸|打孔屏,多点触摸|OLED|P3广色域", "--|120Hz"))
        self.assertTrue(self._equal("屏幕", "8.03英寸|打孔屏,折叠屏,多点触摸|120Hz|AMOLED|【内屏】专业原色屏", "--|120Hz"))

    def test_screen_missing_dash_side_with_spec_still_real(self) -> None:
        # 缺失侧虽是 -- 前缀但带尺寸/材质：仍按常规尺寸/材质交集判定，不因占位符一刀切
        self.assertTrue(self._equal("屏幕", "6.8英寸|120Hz|AMOLED", "--|柔性AMOLED|10.7亿色数"))
        # 一方有尺寸另一方为纯形态描述（无尺寸无材质，缺失侧）→ 信息缺失非冲突
        # （Agent 388cda3 语义：缺失侧材质/刷新率/色深任一为空即无冲突）
        self.assertTrue(self._equal("屏幕", "6.8英寸|OLED", "打孔屏,多点触摸|120Hz"))

    def test_screen_missing_side_no_material(self) -> None:
        # 缺失侧无材质（纯形态描述）→ 信息缺失非冲突（材质交集要求仅当双方都有材质）
        self.assertTrue(self._equal("屏幕", "6.8英寸|OLED", "打孔屏,多点触摸|120Hz"))
        # 双方有尺寸且不同 → 真实差异保留
        self.assertFalse(self._equal("屏幕", "6.8英寸|OLED", "6.5英寸|OLED"))
        # 双方都有材质且不同 → 真实差异保留
        self.assertFalse(self._equal("屏幕", "6.8英寸|OLED", "6.8英寸|LCD"))

    def test_screen_missing_side_pure_shape_equal(self) -> None:
        # 一侧有尺寸、另一侧无尺寸且无材质（纯形态描述）→ 信息缺失非冲突
        self.assertTrue(self._equal("屏幕", "打孔屏,多点触摸", "6.55英寸|AMOLED|10.7亿色数|120Hz"))
        # 缺失侧带刷新率且与有尺寸侧刷新率一致 → 折叠
        self.assertTrue(self._equal("屏幕", "打孔屏,多点触摸|120Hz", "6.78英寸|AMOLED|10.7亿色数|120Hz"))
        # 反向顺序
        self.assertTrue(self._equal("屏幕", "6.56英寸|TFT|120Hz", "打孔屏,多点触摸|120Hz"))

    def test_screen_missing_side_pure_shape_hz_conflict_real(self) -> None:
        # 缺失侧刷新率与有尺寸侧冲突（144Hz vs 120Hz）→ 真实差异，不得折叠
        self.assertFalse(self._equal("屏幕", "屏下摄像头全面屏,多点触摸|144Hz|100% DCI-P3", "6.85英寸|AMOLED|10.7亿色数|120Hz"))

    def test_screen_missing_side_with_material_real(self) -> None:
        # 缺失侧带材质（LCD vs POLED）→ 材质冲突，不得折叠
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|120Hz|LCD", "6.72英寸|POLED|144Hz"))

    def test_screen_missing_side_with_color_depth_real(self) -> None:
        # 缺失侧带色深数字（10.7亿色数 vs 1600万色数）→ 保留差异
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|10.7亿色数", "6.55英寸|AMOLED|1600万色数|120Hz"))

    def test_screen_missing_side_one_side_no_hz_equal(self) -> None:
        # 缺失侧有刷新率、有尺寸侧无刷新率 → 单侧信息缺失非冲突（Agent 388cda3 语义：
        # 任一侧未标刷新率即无冲突；双方都标了不同刷新率 144 vs 120 才是真实差异）
        self.assertTrue(self._equal("屏幕", "打孔屏,多点触摸|120Hz", "6.74英寸"))
        self.assertFalse(self._equal("屏幕", "6.74英寸|120Hz", "6.78英寸|144Hz"))

    def test_screen_size_tolerance_equal(self) -> None:
        self.assertTrue(self._equal("屏幕", "6.82英寸|144Hz|AMOLED", "6.83英寸|AMOLED|144Hz"))

    def test_screen_size_tolerance_no_hz_real(self) -> None:
        self.assertFalse(self._equal("屏幕", "6.82英寸|AMOLED", "6.83英寸|AMOLED"))  # 无刷新率确认
        self.assertFalse(self._equal("屏幕", "6.82英寸|144Hz", "7.0英寸|144Hz"))  # 超容差

    def test_screen_no_size_dash_with_material_equal(self) -> None:
        # 双方都无尺寸 + 一侧以 -- 占位符开头但带材质（CNMO 折叠屏尺寸缺失）+
        # 另一侧材质一致 → 信息缺失非冲突（同一屏幕）
        self.assertTrue(self._equal(
            "屏幕",
            "打孔屏,折叠屏,多点触摸|120Hz|AMOLED|主屏：100% P3 色域副屏：100% P3 色域",
            "--|柔性AMOLED|1670万色"))
        self.assertTrue(self._equal(
            "屏幕",
            "打孔屏,多点触摸|120Hz|AMOLED|【内屏】全局默认最高亮度：600尼特典型值",
            "--|柔性AMOLED|10.7亿色数"))

    def test_screen_no_size_dash_material_conflict_real(self) -> None:
        # 防误归并：双方都无尺寸时，材质无交集（LCD vs AMOLED）仍真实差异
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|120Hz|LCD", "--|AMOLED|10.7亿色数"))
        # 刷新率冲突（144Hz vs 120Hz）仍真实差异
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|144Hz|AMOLED", "--|柔性AMOLED|10.7亿色数|120Hz"))


class InfoMissingSemanticTests(unittest.TestCase):
    """信息缺失归并：电池双方无容量、存储一侧无容量、摄像头纯传感器缺失、
    屏幕尺寸容差+单侧无刷新率、处理器苹果中文/多型号/排除 Cortex 核心。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_infomissing", ROOT / "scripts" / "merge_phones.py")

    def _equal(self, field, a, b):
        return self.merge._semantic_fallback_equal(field, a, b)

    def test_battery_both_no_capacity_equal(self) -> None:
        # 双方都无容量数字，仅电池类型描述 → 信息缺失非冲突
        self.assertTrue(self._equal("电池", "不可拆卸式电池", "锂聚合物电池"))
        self.assertTrue(self._equal("电池", "不可拆卸式电池", "锂聚合物电池|不支持|支持 MagSafe 无线充电和 Qi 无线充电"))
        self.assertTrue(self._equal("电池", "锂聚合物电池", "不可拆卸式电池"))

    def test_battery_both_no_capacity_removable_conflict_real(self) -> None:
        # 可拆卸 vs 不可拆卸 互斥仍是真实差异
        self.assertFalse(self._equal("电池", "可拆卸式电池", "不可拆卸式电池"))
        self.assertFalse(self._equal("电池", "不可拆卸式电池", "可拆卸式电池"))

    def test_storage_one_side_no_capacity_equal(self) -> None:
        # 一侧无任何容量数字（仅"不支持容量扩展"）另一侧有容量 → 信息缺失非冲突
        self.assertTrue(self._equal("存储", "不支持容量扩展", "512GB"))
        self.assertTrue(self._equal("存储", "512GB", "不支持容量扩展"))

    def test_storage_capacity_disjoint_real(self) -> None:
        # 双方都有容量但无交集 → 真实冲突
        self.assertFalse(self._equal("存储", "512GB|1TB|不支持容量扩展", "256GB"))
        self.assertFalse(self._equal("存储", "128GB|UFS 2.2", "256GB"))

    def test_memory_dash_placeholder_equal(self) -> None:
        # 内存缺失占位符 -- 一侧 vs 另一侧带容量/类型 → 信息缺失非冲突
        self.assertTrue(self._equal("内存", "8GB", "--|LPDDR5x"))
        self.assertTrue(self._equal("内存", "--|LPDDR5x", "LPDDR5X|8533MT|s"))
        self.assertTrue(self._equal("内存", "LPDDR5X|9600MT|s", "--|LPDDR5x"))

    def test_memory_type_only_vs_capacity_kept_real(self) -> None:
        # 型号级类型（LPDDR5X Ultra）vs 具体容量（12GB）：既有防线，保持差异
        self.assertFalse(self._equal("内存", "LPDDR5X Ultra", "12GB|LPDDR5x"))
        # 类型冲突 LPDDR5X vs LPDDR4x 保持差异
        self.assertFalse(self._equal("内存", "LPDDR5X", "12GB|LPDDR4x"))

    def test_camera_pure_sensor_missing_equal(self) -> None:
        # 一侧仅传感器列表（无像素数字）另一侧有完整像素 → 信息缺失非冲突
        self.assertTrue(self._equal("摄像头参数", "重力感应", "5000万像素|500万像素"))
        self.assertTrue(self._equal("摄像头参数", "红外感应,电子罗盘", "1300万像素|500万像素"))
        self.assertTrue(self._equal("摄像头参数", "距离感应", "5000万像素|800万像素"))

    def test_camera_pixel_list_and_yi_equal(self) -> None:
        # CNMO "X+X+X万像素" 列表 + "X亿像素" 归一化 → 像素交集非空归并
        self.assertTrue(self._equal(
            "摄像头参数",
            "红外感应,指纹识别,陀螺仪|5000万像素,超广角摄像头，F2.0|2亿像素,潜望长焦摄像头，F2.6|第二代丹霞色彩还原镜头",
            "20000+5000+20000万像素|3200万像素"))
        self.assertTrue(self._equal(
            "摄像头参数",
            "重力感应|4000万像素,超广角摄像头,F2.2|1200万像素,潜望式长焦摄像头,F3.4|150 万多光谱通道红枫原色摄像头",
            "5000+4000+1200+150万像素|1300万像素"))

    def test_camera_pixel_disjoint_real(self) -> None:
        # 双方都有像素但无交集 → 真实冲突
        self.assertFalse(self._equal("摄像头参数", "距离感应|200万像素,黑白摄像头，F2.4", "5000+800万像素|1600万像素"))
        # 视频规格文本（带数字）≠ 像素缺失
        self.assertFalse(self._equal("摄像头参数", "视频: 后置最高支持8K视频拍摄，后置慢镜头最高支持1080P", "5000+5000+5000万像素|3200万像素"))

    def test_screen_size_tolerance_one_side_no_hz_equal(self) -> None:
        # 尺寸差 ≤0.1 且 一侧无刷新率另一侧有 + 材质交集 → 同一屏幕
        self.assertTrue(self._equal("屏幕", "6.77英寸|打孔屏,多点触摸|20.125:9|LCD|峰值亮度：850nit", "6.8英寸|LCD|1670万色数|90Hz"))
        self.assertTrue(self._equal("屏幕", "6.78英寸|打孔屏,多点触摸|19.85:9|OLED|DCI-P3广色域", "6.7英寸|OLED|10.7亿色数|120Hz"))
        self.assertTrue(self._equal("屏幕", "6.32英寸|打孔屏,多点触摸|120Hz|AMOLED|全局默认最高亮度：800尼特", "6.3英寸|柔性AMOLED|10.7亿色数"))

    def test_screen_size_tolerance_both_hz_conflict_real(self) -> None:
        # 双方都有刷新率但不同（144 vs 120）→ 真实冲突
        self.assertFalse(self._equal("屏幕", "6.82英寸|打孔屏,多点触摸|144Hz|OLED|800尼特", "6.83英寸|柔性AMOLED|10.7亿色数|120Hz"))

    def test_processor_apple_chinese_equal(self) -> None:
        # 中文苹果处理器型号
        self.assertTrue(self._equal("处理器", "苹果A16点击型号查看完整天梯图|6核中央处理器", "苹果A16|4nm"))
        self.assertTrue(self._equal("处理器", "苹果A18 Pro点击型号查看完整天梯图|6核", "苹果A18 Pro|3nm"))

    def test_processor_multi_model_list_equal(self) -> None:
        # 麒麟多型号列表（PCL 列出 9020B 与 9020A，CNMO 只有 9020A）→ 交集非空归并
        self.assertTrue(self._equal("处理器", "麒麟9020B(12GB内存版本)，麒麟9020A(16GB内存版本)点击型号查看完整天梯图", "华为麒麟9020A"))

    def test_processor_cortex_core_not_mistaken_as_model(self) -> None:
        # Cortex-A725 不是处理器型号：品牌级 vs 型号级互补归并不被阻断
        self.assertTrue(self._equal("处理器", "联发科(MTK)|1×A725 3.4GHz+3×A725 3.2GHz+4×A725 2.2GHz", "联发科天玑8500|4nm|Cortex-A725"))

    def test_processor_unisoc_brand_alias_equal(self) -> None:
        # 紫光展锐/展锐/展讯 是同一家（Unisoc）品牌别名：同 T 型号（T760）归并
        self.assertTrue(self._equal("处理器", "紫光展锐T760点击型号查看完整天梯图", "展讯展讯T760|Cortex-A76,Cortex-A55"))
        self.assertTrue(self._equal("处理器", "展讯T760|Cortex-A76,Cortex-A55", "紫光展锐T760点击型号查看完整天梯图"))

    def test_processor_unisoc_different_t_series_real(self) -> None:
        # 防误归并：Unisoc 不同 T 型号（T8200 vs T820）仍真实差异
        self.assertFalse(self._equal("处理器", "紫光展锐 T8200 Flyme 特调满血版点击型号查看完整天梯图", "紫光展锐紫光展锐T820|6nm|Cortex-A76,Cortex-A55"))

    def test_processor_helio_equal(self) -> None:
        self.assertTrue(self._equal("处理器", "联发科(MTK)|八核处理器，最高主频 2.0GHz", "联发科Helio G81-Ultra"))

    def test_processor_different_models_real(self) -> None:
        # 不同处理器型号 → 真实冲突
        self.assertFalse(self._equal("处理器", "麒麟9010点击型号查看完整天梯图", "华为麒麟9020"))
        self.assertFalse(self._equal("处理器", "麒麟9020点击型号查看完整天梯图", "华为麒麟9100"))
        self.assertFalse(self._equal("处理器", "联发科天玑8400", "联发科天玑8500"))




class TSeriesSignatureTests(unittest.TestCase):
    """model_storage_signature 不得把 T 系列型号后缀（17T/15T）误解析为 TB 容量。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_tseries", ROOT / "scripts" / "merge_phones.py")

    def test_t_series_model_level(self) -> None:
        for name in ("Xiaomi 17T", "Xiaomi 15T", "iQOO 15T", "小米 13T", "Xiaomi 17T Pro"):
            self.assertEqual(self.merge.model_storage_signature({"型号": name, "内存": "", "存储": ""}), (),
                             f"{name} 应判型号级（无容量签名）")

    def test_real_tb_suffix_still_detected(self) -> None:
        self.assertEqual(self.merge.model_storage_signature({"型号": "X 17TB", "内存": "", "存储": ""}), (17408,))
        self.assertEqual(self.merge.model_storage_signature({"型号": "X 512GB", "内存": "", "存储": ""}), (512,))

    def test_variant_merge_with_t_series_base(self) -> None:
        base = [{"型号": "Xiaomi 17T", "内存": "LPDDR5X", "存储": "256GB|512GB|UFS 4.1", "数据来源": "太平洋电脑网"}]
        extra = [
            {"型号": "小米17T(12GB+256GB)", "品牌": "小米", "内存": "12GB", "存储": "256GB", "数据来源": "CNMO"},
            {"型号": "小米17T(12GB+512GB)", "品牌": "小米", "内存": "12GB", "存储": "512GB", "数据来源": "CNMO"},
        ]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")
        self.assertEqual(matched, 0)
        self.assertEqual({row["版本键"].split("|")[-1] for row in appended}, {"12+256", "12+512"})
        self.assertNotIn("CNMO", base[0]["数据来源"])



class SpuGroupingTests(unittest.TestCase):
    """SPU 分组归并：营销后缀括号剥离 + append 的 fuzzy 兜底候选。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_spu", ROOT / "scripts" / "merge_phones.py")

    def test_hardware_edition_distinct_gift_suffix_same_spu(self) -> None:
        self.assertNotEqual(
            self.merge.model_key({"型号": "小米15 Ultra(双卫星版)", "内存": "", "存储": ""}),
            self.merge.model_key({"型号": "小米15 Ultra", "内存": "", "存储": ""}),
        )
        self.assertEqual(
            self.merge.model_key({"型号": "荣耀Magic V Flip(高定款)", "内存": "", "存储": ""}),
            self.merge.model_key({"型号": "荣耀Magic V Flip", "内存": "", "存储": ""}),
        )

    def test_unknown_parenthesis_kept(self) -> None:
        # 未知括号（可能是真实型号差异）不剥离
        self.assertNotEqual(
            self.merge.model_key({"型号": "X Phone(Pro)", "内存": "", "存储": ""}),
            self.merge.model_key({"型号": "X Phone", "内存": "", "存储": ""}),
        )

    def test_satellite_edition_remains_separate(self) -> None:
        base = [{"型号": "小米15 Ultra", "品牌": "小米", "内存": "12GB", "存储": "512GB", "数据来源": "太平洋电脑网"}]
        extra = [{"型号": "小米15 Ultra(双卫星版)", "品牌": "小米", "内存": "12GB", "存储": "512GB", "数据来源": "CNMO"}]
        appended, matched = self.merge.append_unique_single_source(base, extra, "CNMO")
        self.assertEqual(matched, 0)
        self.assertEqual(len(appended), 1)
        self.assertNotIn("CNMO", base[0]["数据来源"])



class MonthGranularityBatteryToleranceTests(unittest.TestCase):
    """上市时间月粒度（一方无日）+ 电池容量 1% 容差规则。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_mgbt", ROOT / "scripts" / "merge_phones.py")

    def test_date_month_granularity_equal(self) -> None:
        self.assertTrue(self.merge._semantic_fallback_equal("上市时间", "2025年10月30日", "2025年10月"))
        self.assertTrue(self.merge._semantic_fallback_equal("上市时间", "2025年10月", "2025年10月30日"))

    def test_date_same_month_different_day_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("上市时间", "2025年10月29日", "2025年10月30日"))

    def test_date_different_month_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("上市时间", "2025年10月30日", "2025年11月"))

    def test_battery_1pct_tolerance_equal(self) -> None:
        self.assertTrue(self.merge._semantic_fallback_equal("电池", "7025mAh大电池|不可拆卸式电池", "锂聚合物电池,7050mAh|不支持"))
        self.assertTrue(self.merge._semantic_fallback_equal("电池", "3692mAh", "3693mAh"))

    def test_battery_large_diff_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("电池", "5630mAh|不可拆卸式电池", "锂聚合物电池,5360mAh|不支持"))



class PreserveSpuCoverageTests(unittest.TestCase):
    """preserve_baseline 的 SPU+配置 覆盖：id 漂移行被同产品候选替代且 id 追溯保留。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_spu", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_spu", ROOT / "scripts" / "verify_publish_superset.py")

    def _rows(self):
        return [
            {"型号": "iQOO 13", "品牌": "iQOO", "内存": "12GB", "存储": "256GB",
             "手机ID": "1001", "数据来源": "太平洋电脑网", "验证状态": "双源差异"},
            {"型号": "iQOO 13(12GB+256GB)", "品牌": "iQOO", "内存": "12GB", "存储": "256GB",
             "手机ID": "2001", "数据来源": "中关村在线", "验证状态": "单源"},
        ]

    def test_spu_coverage_replaces_drifted_id(self) -> None:
        baseline = self._rows()
        # 候选：id 漂移（+9000000）但同 SPU+配置
        cand = [dict(r) for r in baseline]
        for i, r in enumerate(cand):
            r["手机ID"] = str(int(r["手机ID"]) + 9000000)
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        # 基线行全部被候选覆盖（无 missing），候选 id 生效
        self.assertEqual(missing, [])
        self.assertEqual(len(merged), len(cand))
        # traceability：基线 id 合并进关联手机ID（首个匹配候选行吸收，verify 可追溯）
        all_related = "|".join(str(r.get("关联手机ID") or "") for r in merged)
        self.assertIn("1001", all_related)
        self.assertIn("2001", all_related)
        # verify 铁律仍通过（id 追溯保留）
        self.verify.verify_superset(baseline, merged)

    def test_spu_key_distinguishes_configs(self) -> None:
        a = self.preserve.spu_config_key({"型号": "iQOO 13(12GB+256GB)", "内存": "12GB", "存储": "256GB"})
        b = self.preserve.spu_config_key({"型号": "iQOO 13(16GB+512GB)", "内存": "16GB", "存储": "512GB"})
        self.assertNotEqual(a, b)
        self.assertEqual(
            self.preserve.spu_config_key({"型号": "iQOO 13(12GB+256GB)", "内存": "12GB", "存储": "256GB"}),
            self.preserve.spu_config_key({"型号": "iQOO 13", "内存": "12GB", "存储": "256GB"}),
        )

    def test_spu_key_no_cross_brand_collision(self) -> None:
        a = self.preserve.spu_config_key({"型号": "X10(12GB+256GB)", "品牌": "品牌A", "内存": "12GB", "存储": "256GB"})
        b = self.preserve.spu_config_key({"型号": "X10(12GB+256GB)", "品牌": "品牌B", "内存": "12GB", "存储": "256GB"})
        self.assertNotEqual(a, b)



class ProcessorBrandModelTests(unittest.TestCase):
    """处理器品牌级 vs 型号级归并（同 SPU 信息互补）+ 防误归并。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_proc", ROOT / "scripts" / "merge_phones.py")

    def test_brand_vs_model_equal(self) -> None:
        self.assertTrue(self.merge._semantic_fallback_equal(
            "处理器", "联发科(MTK)|1×3.25GHz+3×3.0GHz+4×2.1GHz", "联发科天玑8400|4nm|Cortex-A78,A55"))
        self.assertTrue(self.merge._semantic_fallback_equal(
            "处理器", "高通(骁龙)手机性能排行>|2.63GHz", "高通 骁龙7 Gen3"))
        self.assertTrue(self.merge._semantic_fallback_equal(
            "处理器", "海思 麒麟9000S", "海思(HiSilicon)|2.62GHz"))

    def test_both_have_models_different_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("处理器", "联发科天玑8400", "联发科天玑8500"))

    def test_different_brand_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("处理器", "联发科(MTK)|频率", "高通骁龙8 Gen2"))

    def test_both_brand_only_real(self) -> None:
        self.assertFalse(self.merge._semantic_fallback_equal("处理器", "联发科(MTK)|1×2.6GHz", "联发科(MTK)|1×3.0GHz"))



class ScreenMaterialNormalizationTests(unittest.TestCase):
    """屏幕材质归一化（AMOLED⊆OLED、IPS⊆LCD）+ 刷新率/色深防冲突守卫。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_screenmat", ROOT / "scripts" / "merge_phones.py")

    def _equal(self, field, a, b):
        return self.merge._semantic_fallback_equal(field, a, b)

    def test_amoled_oled_same_refresh_equal(self) -> None:
        # 一侧无尺寸但有材质+刷新率，另一侧有尺寸，AMOLED 与 OLED 是同一屏幕
        self.assertTrue(self._equal("屏幕", "打孔屏,多点触摸|120Hz|AMOLED", "6.7英寸|OLED|120Hz|超视网膜 XDR"))
        self.assertTrue(self._equal("屏幕", "打孔屏,多点触摸|120Hz|AMOLED|支持广色域（P3）", "6.7英寸|OLED|10.7亿色数|120Hz"))

    def test_ips_lcd_equal(self) -> None:
        # IPS 是 LCD 的一种：同一屏幕
        self.assertTrue(self._equal("屏幕", "多点触摸|LCD|广色域显示 (P3)|1400:1 对比度", "4.7英寸|IPS"))

    def test_cross_notation_refresh_conflict_real(self) -> None:
        # 跨写法材质 + 刷新率冲突（AMOLED 120Hz vs OLED 144Hz）仍是真实差异
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|120Hz|AMOLED", "6.72英寸|OLED|144Hz"))
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|120Hz|IPS", "6.72英寸|LCD|144Hz"))

    def test_cross_notation_color_depth_conflict_real(self) -> None:
        # 材质归一化后双方色深不同（10.7亿色 vs 1600万色）仍保持差异
        self.assertFalse(self._equal("屏幕", "6.8英寸|LCD|1600万色数|120Hz", "IPS|10.7亿色数"))
        self.assertFalse(self._equal("屏幕", "6.8英寸|AMOLED|10.7亿色数|120Hz", "6.82英寸|OLED|1600万色数"))

    def test_same_color_depth_still_equal(self) -> None:
        # 归一化后色深一致仍归并（既有尺寸容差单侧无刷新率行为不受影响）
        self.assertTrue(self._equal(
            "屏幕", "6.32英寸|打孔屏,多点触摸|120Hz|AMOLED|全局默认最高亮度：800尼特", "6.3英寸|柔性AMOLED|10.7亿色数"))

    def test_existing_conflict_guards_unchanged(self) -> None:
        # 既有防误归用：LCD vs POLED、144Hz vs 120Hz、色深数字差异全部保持差异
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|120Hz|LCD", "6.72英寸|POLED|144Hz"))
        self.assertFalse(self._equal(
            "屏幕", "6.82英寸|打孔屏,多点触摸|144Hz|OLED|800尼特", "6.83英寸|柔性AMOLED|10.7亿色数|120Hz"))
        self.assertFalse(self._equal("屏幕", "打孔屏,多点触摸|10.7亿色数", "6.55英寸|AMOLED|1600万色数|120Hz"))


class ProcessorDashMissingTests(unittest.TestCase):
    """处理器 -- 缺失占位符归并 + 品牌冲突防误归并。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.merge = load_script_module("merge_phones_procdash", ROOT / "scripts" / "merge_phones.py")

    def _equal(self, field, a, b):
        return self.merge._semantic_fallback_equal(field, a, b)

    def test_dash_missing_side_equal(self) -> None:
        # 一侧处理器以 -- 占位符开头（型号缺失）另一侧有型号/品牌 → 信息缺失非冲突
        self.assertTrue(self._equal("处理器", "麒麟8000A点击型号查看完整天梯图", "-- ；核心数：--"))
        self.assertTrue(self._equal("处理器", "华为海思", "-- ；核心数：--|Cortex-A55,Cortex-A76"))

    def test_dash_missing_side_no_brand_model_real(self) -> None:
        # 缺失侧仍带型号/品牌（处理器信息未整体缺失）→ 与异品牌/异型号保持差异
        self.assertFalse(self._equal("处理器", "--麒麟9000", "华为麒麟9020"))
        self.assertFalse(self._equal("处理器", "--|联发科", "骁龙8Gen3"))

    def test_both_dash_real(self) -> None:
        # 两侧都是 -- 占位符：无信息可比，保持差异
        self.assertFalse(self._equal("处理器", "-- ；核心数：--", "-- ；核心数：--"))

    def test_real_model_conflicts_unchanged(self) -> None:
        self.assertFalse(self._equal("处理器", "麒麟9010点击型号查看完整天梯图", "华为麒麟9020"))
        self.assertFalse(self._equal("处理器", "联发科(MTK)|频率", "高通骁龙8 Gen2"))



class PreserveSourceProtectionTests(unittest.TestCase):
    """spu 覆盖的源数保护：ZOL 缺失时三源型号级行不被单源变体替代。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_srcprot", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_srcprot", ROOT / "scripts" / "verify_publish_superset.py")

    def _rows(self):
        return [
            {"型号": "OPPO Reno9 Pro", "品牌": "OPPO", "内存": "16GB|LPDDR5", "存储": "256GB|UFS 3.1",
             "手机ID": "1001", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异"},
            {"型号": "OPPO Reno9 Pro(16+256GB)", "品牌": "OPPO", "内存": "16GB", "存储": "256GB",
             "手机ID": "2001", "数据来源": "CNMO", "验证状态": "单源"},
        ]

    def test_richer_source_row_not_replaced(self) -> None:
        baseline = self._rows()
        # candidate 缺型号级行（ZOL 数据缺失），只有单源变体
        cand = [dict(baseline[1])]
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        self.assertEqual(len(missing), 1)
        hits = [r for r in merged if str(r.get("型号", "")) == "OPPO Reno9 Pro"]
        self.assertEqual(len(hits), 1)
        self.assertIn("中关村在线", str(hits[0].get("数据来源", "")))
        # traceability 保留（变体行关联含型号级 id）
        all_related = "|".join(str(r.get("关联手机ID") or "") for r in merged)
        self.assertIn("1001", all_related)
        self.verify.verify_superset(baseline, merged)

    def test_drifted_id_still_replaced_when_candidate_richer(self) -> None:
        baseline = self._rows()
        # 全漂移 + 同源数 → spu 覆盖替代
        cand = [dict(r) for r in baseline]
        for i, r in enumerate(cand):
            r["手机ID"] = str(int(r["手机ID"]) + 9000000)
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        self.assertEqual(missing, [])
        self.verify.verify_superset(baseline, merged)



class ModelLevelRowMergeTests(unittest.TestCase):
    """同型号的型号级行（无变体括号）按 SPU 键归并成一条（用户 vivo S19 案例）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_mlrow", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_mlrow", ROOT / "scripts" / "verify_publish_superset.py")

    def _rows(self):
        return [
            {"型号": "vivo S19", "品牌": "vivo", "内存": "8GB|LPDDR4X 双通道", "存储": "256GB|UFS 2.2",
             "手机ID": "1001", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异"},
            {"型号": "vivo S19", "品牌": "vivo",
             "内存": "LPDDR5|LPDDR4X 双通道（8GB+256GB)", "存储": "256GB|512GB|UFS 3.1",
             "手机ID": "2001", "数据来源": "太平洋电脑网+CNMO", "验证状态": "双源一致"},
            {"型号": "vivo S19(8+256GB)", "品牌": "vivo", "内存": "8GB", "存储": "256GB",
             "手机ID": "3001", "数据来源": "CNMO", "验证状态": "单源"},
        ]

    def test_model_level_rows_merge_into_one(self) -> None:
        baseline = self._rows()
        # candidate 只有一行 S19 型号级（三源）
        cand = [dict(baseline[0]), dict(baseline[2])]
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        ml = [r for r in merged if r["型号"] == "vivo S19" and not r["版本键"]]
        self.assertEqual(len(ml), 1)
        self.assertEqual(ml[0]["手机ID"], "2001")
        self.assertEqual({r["手机ID"] for r in merged if r["版本键"]}, {"1001", "3001"})
        # 变体行不受影响
        var = [r for r in merged if "8+256GB" in str(r.get("型号", ""))]
        self.assertEqual(len(var), 1)
        self.verify.verify_superset(baseline, merged)

    def test_model_level_key_distinguishes_variants(self) -> None:
        self.assertTrue(self.preserve.is_model_level_row({"型号": "vivo S19"}))
        self.assertFalse(self.preserve.is_model_level_row({"型号": "vivo S19(8+256GB)"}))
        self.assertEqual(
            self.preserve.model_level_key({"型号": "vivo S19", "品牌": "vivo"}),
            self.preserve.model_level_key({"型号": "vivo S19", "品牌": "vivo"}),
        )



class VariantTbAndMissingInputTests(unittest.TestCase):
    """TB 单位变体判定（16+1T）+ 输入缺型号时基线保留（Mate 60 Pro+ 案例）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_tbvar", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_tbvar", ROOT / "scripts" / "verify_publish_superset.py")

    def test_tb_variant_bracket_is_variant_row(self) -> None:
        self.assertFalse(self.preserve.is_model_level_row({"型号": "华为Mate60 Pro+(16+1T)"}))
        self.assertFalse(self.preserve.is_model_level_row({"型号": "华为Mate60 Pro+(16+1TB)"}))
        self.assertTrue(self.preserve.is_model_level_row({"型号": "华为Mate60 Pro+"}))

    def test_missing_input_keeps_baseline_rows(self) -> None:
        baseline = [
            {"型号": "HUAWEI Mate 60 Pro+", "品牌": "华为", "内存": "16GB", "存储": "256GB|512GB",
             "手机ID": "1001", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异"},
            {"型号": "华为Mate60 Pro+(16+1T)", "品牌": "华为", "内存": "16GB", "存储": "1TB",
             "手机ID": "2001", "数据来源": "CNMO", "验证状态": "单源"},
        ]
        # candidate 缺 Mate 60 Pro+ 型号级行（输入缺失）→ 基线行必须保留
        cand = [dict(baseline[1])]
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        self.assertEqual(len(missing), 1)
        hits = [r for r in merged if "Mate 60 Pro+" in str(r.get("型号", "")) and "(16+1T)" not in str(r.get("型号", ""))]
        self.assertEqual(len(hits), 1)
        self.verify.verify_superset(baseline, merged)



class ModelLevelDedupeTests(unittest.TestCase):
    """型号级行去重（同 ml 保留一行）+ 变体行不替代型号级行（SKU 归并——用户 X90 Pro+ 案例）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_mldedupe", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_mldedupe", ROOT / "scripts" / "verify_publish_superset.py")

    def _rows(self):
        return [
            {"型号": "vivo X90 Pro+", "品牌": "vivo", "内存": "12GB", "存储": "256GB|512GB",
             "手机ID": "1001", "数据来源": "中关村在线+太平洋电脑网+CNMO", "验证状态": "三源差异"},
            {"型号": "vivo X90 Pro+", "品牌": "vivo", "内存": "12GB", "存储": "256GB",
             "手机ID": "2001", "数据来源": "中关村在线+太平洋电脑网", "验证状态": "双源差异"},
            {"型号": "vivo X90 Pro+(12+256GB)", "品牌": "vivo", "内存": "12GB", "存储": "256GB",
             "手机ID": "3001", "数据来源": "CNMO", "验证状态": "单源"},
        ]

    def test_duplicate_model_level_rows_dedupe_to_one(self) -> None:
        baseline = self._rows()
        cand = [dict(baseline[2])]  # 候选只有变体行（输入缺型号级）
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        ml = [r for r in merged if r["型号"] == "vivo X90 Pro+" and not r["版本键"]]
        self.assertEqual(len(ml), 1)
        self.assertEqual({r["手机ID"] for r in merged if r["版本键"]}, {"2001", "3001"})
        self.assertIn("中关村在线+太平洋电脑网+CNMO", str(ml[0].get("数据来源", "")))
        self.verify.verify_superset(baseline, merged)

    def test_variant_row_never_replaces_model_level(self) -> None:
        baseline = self._rows()
        # 候选含三源变体行（源数 ≥ 型号级）——也不能替代型号级行（SKU 不同）
        var = dict(baseline[2])
        var["数据来源"] = "中关村在线+太平洋电脑网+CNMO"
        merged, missing = self.preserve.preserve_baseline(baseline, [var])
        ml = [r for r in merged if str(r.get("型号", "")) == "vivo X90 Pro+"]
        self.assertEqual(len(ml), 1)  # 型号级行保留（变体行不覆盖型号级）
        self.verify.verify_superset(baseline, merged)



class ModelLevelDedupeBoundaryTests(unittest.TestCase):
    """边界补强（Nemotron 场景矩阵评审指出）：candidate 侧型号级去重 + 全角括号变体。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.preserve = load_script_module("preserve_mldedge", ROOT / "scripts" / "preserve_publish_baseline.py")
        cls.verify = load_script_module("verify_mldedge", ROOT / "scripts" / "verify_publish_superset.py")

    def _row(self, model, mid, src, mem="12GB", sto="256GB"):
        return {"型号": model, "品牌": "vivo", "内存": mem, "存储": sto,
                "手机ID": mid, "数据来源": src, "验证状态": "单源"}

    def test_candidate_side_model_level_dedupe(self) -> None:
        # 候选自身有多个同型号级行（同 ml 不同 id）→ 候选不去重，但基线覆盖后不产生额外保留
        baseline = [self._row("vivo X90 Pro+", "1001", "中关村在线+太平洋电脑网+CNMO"),
                    self._row("vivo X90 Pro+(12+256GB)", "2001", "CNMO")]
        cand = [self._row("vivo X90 Pro+", "3001", "中关村在线+太平洋电脑网+CNMO"),
                self._row("vivo X90 Pro+", "3002", "太平洋电脑网+CNMO")]
        merged, missing = self.preserve.preserve_baseline(baseline, cand)
        ml = [r for r in merged if str(r.get("型号", "")) == "vivo X90 Pro+"]
        self.assertEqual(len(ml), 2)  # 候选 2 行 + 基线 0 保留（覆盖）——行数守恒
        self.verify.verify_superset(baseline, merged)

    def test_full_width_bracket_variant(self) -> None:
        # 全角括号变体（（12+256GB））判为变体行——不污染型号级
        self.assertFalse(self.preserve.is_model_level_row({"型号": "vivo X90 Pro+（12+256GB）"}))
        self.assertFalse(self.preserve.is_model_level_row({"型号": "vivo X90 Pro+（16+1T）"}))
        self.assertTrue(self.preserve.is_model_level_row({"型号": "vivo X90 Pro+"}))

if __name__ == "__main__":
    unittest.main()
