import re
import unicodedata


PRICE_LABELS = {"参考价格": "参考报价", "参考报价": "参考报价", "电商报价": "电商最低报价",
                "首发价": "首发价", "首发价格": "首发价", "上市价格": "首发价", "上市价": "首发价"}
STATES = {"在售": "在售", "正在销售": "在售", "停产": "停产", "已停产": "停产",
          "停售": "停售", "已停售": "停售", "已下架": "停售", "未上市": "未上市",
          "尚未上市": "未上市", "即将上市": "未上市"}


def text(node):
    return unicodedata.normalize("NFKC", node.get_text(strip=True)) if node else ""


def market_fields(soup, source):
    selectors = {"中关村在线": ".product-price-box .price__reference",
                 "太平洋电脑网": ".product-meta__priceBlock", "CNMO": ".cell-price"}
    if source not in selectors:
        return {}
    boxes = soup.select(selectors[source])
    fields, prices, status = {}, {}, {}

    def record(label, value):
        key = label.rstrip(":").strip()
        if key in {"在售状态", "销售状态", "上市状态"} and value in STATES:
            status[STATES[value]] = value
        if key in PRICE_LABELS:
            match = re.fullmatch(r"¥?\s*(\d{1,6}|\d{1,3},\d{3})(?:\.(\d{1,2}))?\s*元?", value)
            if match:
                amount = match[1].replace(",", "") + (("." + match[2]) if match[2] else "")
                if float(amount) > 0:
                    prices.setdefault(PRICE_LABELS[key], set()).add(amount)

    if len(boxes) == 1:
        box = boxes[0]
        if source == "中关村在线":
            record(text(box.select_one("strong")), text(box.select_one(".price .price-type")))
            for offer in box.select(".price__b2c ._j_price_num"):
                record("电商报价", text(offer))
            for badge in box.select(".price .price-status"):
                for token in text(badge).strip("[]").split():
                    record("销售状态", token)
            name = text(soup.select_one("h1.product-model__name"))
            rows = [tr for tr in soup.select("tr.model__item") if name and text(tr.select_one("a")) == name]
            if len(rows) == 1:
                link = text(rows[0].select_one("a.b2cJumpLink"))
                match = re.fullmatch(r"([1-9]\d*)家在售电商\s*>?", link)
                if match:
                    fields["在售电商数"] = match[1]
                    status.setdefault("在售", match[1] + "家在售电商")
        elif source == "太平洋电脑网":
            for line in box.select(".product-meta__priceLine"):
                record(text(line.select_one(".product-meta__label")), text(line.select_one(".product-meta__priceStrong")))
        else:
            for label in box.select("p > span:first-child, :scope > span:not(.red)"):
                record(text(label), text(label.find_next_sibling()))
            for line in box.find_all("p", recursive=False):
                label, _, value = text(line).partition(":")
                record(label, value.strip())
    if source == "CNMO":
        for item in soup.select("p[paramname][paramvalue]"):
            record(item["paramname"].strip(), unicodedata.normalize("NFKC", item["paramvalue"]).strip())
    if len(status) == 1:
        fields["销售状态"], fields["销售状态依据"] = next(iter(status.items()))
    for key, values in prices.items():
        if len(values) == 1 or key == "电商最低报价":
            fields[key] = min(values, key=float)
    return fields
