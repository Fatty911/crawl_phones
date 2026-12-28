import json
from pathlib import Path
import unittest

from scripts.phone_chip import processor_status


class ProcessorEvidenceTests(unittest.TestCase):
    def check_pairs(self, pairs):
        for left, right, expected in pairs:
            with self.subTest(left=left, right=right):
                self.assertEqual(processor_status(left, right), expected)
                self.assertEqual(processor_status(right, left), expected)

    def test_evidence_contract(self):
        path = Path(__file__).parent / "fixtures/spec_evidence.json"
        cases = json.loads(path.read_text(encoding="utf-8"))
        self.check_pairs(case[1:] for case in cases if case[0] == "处理器")

    def test_names_and_generation_order(self):
        self.check_pairs([
            ("第五代骁龙®8至尊版", "Qualcomm® Snapdragon™ 8 Elite Gen 5", "一致"),
            ("高通 骁龙8S Gen4|八核", "高通第四代骁龙8s移动平台|3nm", "一致"),
            ("Snapdragon 8+ Gen 1", "第一代骁龙8＋移动平台", "一致"),
            ("海思 麒麟 9020B", "Kirin 9020b", "一致"),
            ("苹果 A18 Pro", "Apple A18 Pro|6核", "一致"),
            ("玄戒 O1", "Xiaomi XRING O1", "一致"),
            ("联发科天玑9400+", "Dimensity 9400 Plus", "一致"),
            ("紫光展锐T760点击型号查看完整天梯图", "展讯展讯T760|Cortex-A76", "一致"),
            ("联发科 Helio G81-Ultra", "MediaTek Helio G81 Ultra", "一致"),
        ])

    def test_model_boundaries(self):
        self.check_pairs([
            ("骁龙8 Gen1", "高通第一代骁龙8+移动平台", "冲突"),
            ("骁龙8 Gen3", "骁龙8 Gen2", "冲突"),
            ("骁龙8s Gen4", "骁龙8 Gen4", "冲突"),
            ("骁龙8 Elite Gen5", "骁龙8 Elite", "冲突"),
            ("天玑8500-Ultra", "天玑8500 Elite", "冲突"),
            ("天玑9400+", "天玑9400", "冲突"),
            ("天玑9500S", "天玑9500", "冲突"),
            ("华为麒麟9020B", "华为麒麟9020A", "冲突"),
            ("苹果A18 Pro", "Apple A18", "冲突"),
            ("展锐 T8200", "紫光展锐T820", "冲突"),
            ("三星Exynos 2500", "骁龙 8 Elite for Galaxy", "冲突"),
            ("Tensor G4", "Google Tensor G5", "冲突"),
        ])

    def test_incomplete_or_ambiguous_signals_never_vote_equal(self):
        self.check_pairs([
            ("联发科(MTK)|频率", "联发科天玑8400|4nm|Cortex-A725", "互补"),
            ("联发科(MTK)", "高通骁龙8 Gen2", "冲突"),
            ("天玑7500满血版", "天玑7500", "互补"),
            ("骁龙8 Elite for Galaxy", "骁龙8 Elite", "互补"),
            ("高通骁龙", "高通骁龙", "互补"),
            ("-- ；核心数：--", "麒麟8000A", "互补"),
            ("3.4GHz A725*1+3.2GHz A725*3", "天玑8500 Elite", "互补"),
            ("Cortex-A15", "苹果A15", "互补"),
            ("麒麟9020B(12GB)，麒麟9020A(16GB)", "麒麟9020A", "待核"),
            ("联发科天玑8400-MAX", "高通天玑8400-MAX", "待核"),
            ("骁龙8", "骁龙8 Gen2", "待核"),
            ("未定义甲", "未定义乙", None),
        ])
