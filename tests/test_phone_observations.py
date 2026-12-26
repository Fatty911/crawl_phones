import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

import requests

from scripts import phone_observations as obs
from scripts.merge_phones import set_identity


NOW = datetime(2026, 12, 25, 7, tzinfo=timezone.utc)


def phone(name="荣耀Magic7 Pro（12GB/256GB）", brand="荣耀", records=()):
    row = {"型号": name, "品牌": brand, "来源记录": records}
    set_identity(row)
    return row


def page(entry, timeout):
    body = {
        "小米": '<meta name="keywords" content="小米15 Pro，6100mAh小米金沙江电池">',
        "荣耀": '存储12GB+256GB16GB+512GB16GB+1TB电池容量<div class="cc-product-content-container" '
                'data-value="5850mAh（典型值）"></div>额定容量5750mAh 无线充电80W',
        "华为": "运行内存12GB RAM 机身内存256GB/512GB/1TB ROM 电池5700mAh（典型值）",
        "OPPO": '进网设备型号：PKC110 12GB+256GB，12GB+512GB，16GB+512GB，16GB+1TB '
                '电池容量<span class="item-left-labelNum">3</span>5910 mAh/22.88 Wh（典型值）',
        "vivo": "vivo X200 Pro（12GB+256GB） vivo X200 Pro（16GB+512GB） vivo X200 Pro（16GB+1TB）"
                "典型容量：6000mAh 充电规格90W有线闪充&30W无线闪充",
        "苹果": "容量<sup>1</sup>256GB 512GB 1TB 尺寸与重量 厚度：8.75 毫米 重量：204 克",
    }[entry["brand"]]
    return f'<title>{entry["title"]}</title>{body}'.encode()


class PhoneObservationTests(unittest.TestCase):
    def test_catalogue_extracts_typed_values_without_rated_capacity_or_footnote(self):
        entries = json.loads(obs.CATALOG.read_text(encoding="utf-8"))
        fields = {entry["brand"]: obs.parse_page(entry, page(entry, 1))["fields"] for entry in entries}
        self.assertEqual({brand: v.get("电池") for brand, v in fields.items()}, {
            "荣耀": "5850mAh", "华为": "5700mAh", "OPPO": "5910mAh",
            "vivo": "6000mAh", "小米": "6100mAh", "苹果": None,
        })
        self.assertEqual(fields["苹果"]["机身重量"], "204g")
        self.assertEqual(fields["vivo"]["无线充电"], "30W")

    def test_distinct_variants_share_one_fetch_but_not_a_different_model(self):
        fetch = Mock(side_effect=page)
        rows = [phone(), phone("HONOR Magic7 Pro(16GB+512GB)"), phone("荣耀Magic7 Pro"),
                phone("荣耀Magic7 Pro(16GB/256GB)"), phone("荣耀Magic7 Pro海外版(12GB/256GB)"),
                phone("荣耀Magic7 Pro+(12GB/256GB)"), phone("荣耀Magic7 Pro(12GB/256GB)", "华为")]
        result = obs.observe(rows, None, NOW, fetch=fetch)
        self.assertEqual(set(result["rows"]), {row["版本键"] for row in rows[:2]})
        fetch.assert_called_once()
        collision = dict(phone(), 型号="荣耀Magic7 Pro(16GB+512GB)")
        self.assertEqual(obs.observe([phone(), collision], None, NOW, fetch=fetch)["rows"], {})

    def test_outages_retain_dated_evidence_only_for_seven_days(self):
        row = phone()
        key = row["版本键"]
        previous = obs.observe([row], None, NOW, fetch=page)
        later = NOW + timedelta(days=1)
        unavailable = Mock(side_effect=requests.Timeout())
        cached = obs.observe([row], previous, later, fetch=unavailable)["rows"][key]["oem"]
        self.assertTrue(cached["cached"])
        self.assertEqual(cached["checkedAt"], NOW.isoformat())
        self.assertFalse(obs.observe([row], previous, NOW + timedelta(days=7), budget=0)["rows"])
        response = requests.Response()
        response.status_code = 403
        denied = Mock(side_effect=requests.HTTPError(response=response))
        for fetch in (denied, lambda *args: b"<title>Other region</title>"):
            self.assertFalse(obs.observe([row], previous, later, fetch=fetch)["rows"])

    def test_deadline_does_not_wait_for_slow_body(self):
        event = Event()
        try:
            start = time.monotonic()
            result = obs.observe([phone()], None, NOW, 0.05, lambda *args: event.wait(3) and page(*args))
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(list(result["pending"].values()), ["budget"])
        finally:
            event.set()

    def test_quotes_are_dated_idempotent_and_isolated_by_version(self):
        old = {"price": "￥4,699.00", "date": "2026-12-01", "source": "中关村在线",
               "url": "https://detail.zol.com.cn/phone/123.shtml"}
        recent = dict(old, date="2026-12-02", price="￥3999.0￥3999.0")
        other = dict(recent, price="4088", source="CNMO")
        invalid = [dict(old, date=""), dict(old, date="2027-01-01"), dict(old, price="3000-5999")]
        one = phone(records=[old, *invalid])
        two = phone("荣耀Magic7 Pro（16GB/512GB）", records=[other])
        first = obs.observe([one, two], None, NOW, 0)
        one["来源记录"] = [recent, other]
        second = obs.observe([one], first, NOW, 0)
        rows = second["rows"]
        prices = rows[one["版本键"]]["prices"]
        self.assertEqual([q["price"] for q in prices], [4699, 4088, 3999])
        self.assertEqual(prices[0]["date"], "2026-12-01")
        self.assertEqual(prices[1]["url"], "")
        self.assertEqual(len(rows[two["版本键"]]["prices"]), 1)
        self.assertEqual(obs.observe([one], second, NOW, 0), second)
        self.assertEqual(obs.observe([dict(one, 沿用基线=True)], None, NOW, 0)["rows"], {})
