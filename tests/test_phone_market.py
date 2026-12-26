import unittest

from bs4 import BeautifulSoup

from scripts.phone_market import market_fields
from scripts.merge_phones import norm_rows


def parse(html, source="中关村在线"):
    return market_fields(BeautifulSoup(html, "html.parser"), source)


def zol(status="", count=1):
    return f"""
    <h1 class="product-model__name">Mate 70 Pro(12GB/512GB)</h1>
    <div class="product-price-box"><div class="price__reference">
      <strong>参考报价：</strong><div class="price"><b class="price-type">6999</b>
      <span class="price-status">{status}</span></div>
      <ul class="price__b2c"><li class="_j_price_num">¥5699</li><li class="_j_price_num">￥4998</li></ul>
    </div></div>
    <table><tr class="model__item"><td><a>Mate 70 Pro(12GB/256GB)</a></td>
      <td><a class="b2cJumpLink">9家在售电商 &gt;</a></td></tr>
    <tr class="model__item"><td><a>Mate 70 Pro(12GB/512GB)</a></td>
      <td><a class="b2cJumpLink">{count}家在售电商 &gt;</a></td></tr></table>
    """


class PhoneMarketTests(unittest.TestCase):
    def test_quote_channels_survive_crawler_and_merge(self):
        for values in [parse(zol()), dict(parse(zol()), 价格="6999")]:
            row, = norm_rows([dict(values, 型号="Mate 70 Pro(12GB/512GB)", 首发价="7999")], "中关村在线")
            self.assertEqual(row["价格"], "6999")
            self.assertEqual(row["参考报价"], "6999")
            self.assertEqual(row["电商最低报价"], "4998")
            self.assertEqual(row["首发价"], "7999")
            self.assertEqual(row["_source_record"]["price"], "6999")
            self.assertEqual(row["销售状态"], "在售")
            self.assertIn("在售电商", row["销售状态依据"])

    def test_exact_sku_not_sibling_or_ad(self):
        result = parse(zol() + '<div class="_j_price_num">￥1</div><p>停产</p>')
        self.assertEqual(result, {"销售状态": "在售", "在售电商数": "1", "销售状态依据": "1家在售电商",
                                  "参考报价": "6999", "电商最低报价": "4998"})
        self.assertNotIn("销售状态", parse(zol(count=0)))
        self.assertNotIn("销售状态", parse(zol().replace("<h1 ", "<h2 ")))

    def test_status_needs_direct_evidence_and_no_contradiction(self):
        self.assertEqual(parse(zol("[北京 停产 2012-06-07]", 0))["销售状态"], "停产")
        self.assertEqual(parse(zol("[尚未上市]", 0))["销售状态"], "未上市")
        self.assertNotIn("销售状态", parse(zol("[北京 停产 2012-06-07]", 1)))

    def test_pc_quote_is_not_launch_price_or_sale_state(self):
        html = """<div class="product-meta__priceBlock"><div class="product-meta__priceLine">
          <span class="product-meta__label">参考报价：</span>
          <strong class="product-meta__priceStrong"><b>￥</b>8999</strong>
        </div></div><span class="panel_peers_price">¥7999</span>"""
        self.assertEqual(parse(html, "太平洋电脑网"), {"参考报价": "8999"})
        self.assertEqual(parse(html, "CNMO"), {})

    def test_cnmo_detail_parameter_and_explicit_launch_only(self):
        detail = """<div class="cell-price"><p><span>参考价格：</span><span class="red"><i>￥</i>6999</span></p>
          <p><span>电商报价：</span><a><span>--</span></a></p><p>上市时间：2024年11月</p></div>
          <p>首发价：1元</p>"""
        self.assertEqual(parse(detail, "CNMO"), {"参考报价": "6999"})
        param = """<div class="cell-price"><span>参考价格 :</span><span class="red">￥6999</span>
          <span>电商报价 :</span>--</div><p paramname="首发价" paramvalue="￥7,999"></p>
          <p paramname="销售状态" paramvalue="已停售"></p>"""
        self.assertEqual(parse(param, "CNMO"), {"参考报价": "6999", "首发价": "7999", "销售状态": "停售",
                                               "销售状态依据": "已停售"})
