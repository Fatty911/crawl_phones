import json
import re
import unicodedata
from collections import defaultdict

from bs4 import BeautifulSoup


_SAMSUNG = "https://www.samsung.com.cn/"
_RETAIL = {
    "s24": ("galaxy-s24-sapphire-blue-256gb-sm-s9210lbpchc", "galaxy-s24-sapphire-blue-256gb-sm-s9210lbgchc"),
    "s24ultra": ("galaxy-s24-ultra-titanium-black-256gb-sm-s9280zkgchc",),
}
_BUSINESS = {
    "a56-5g": ("a5660zkc", "a5660zkd"), "a57-5g": ("a5760zvb", "a5760zvc"),
    "s25": ("s9310lgg", "s9310zsh"), "s25-edge": ("s9370zsd", "s9370zsg"),
    "s25-plus": ("s9360zsd", "s9360zsg"), "s25-ultra": ("s9380ztd", "s9380ztg", "s9380ztw"),
    "s26": ("s9420zwg",), "s26-plus": ("s9470zwd", "s9470zwg"),
    "s26-ultra": ("s9480zwg", "s9480zwd", "s9480zww"),
    "z-flip6": ("f7410zya", "f7410zye"), "z-flip7": ("f7660zra", "f7660zre"),
    "z-flip7-fe": ("f7610zwe",), "z-flip8": ("f7760zwa", "f7760zwe"),
    "z-fold6": ("f9560zsg", "f9560zsh"), "z-fold7": ("f9660zsd", "f9660zsg", "f9660zkh"),
    "z-fold8": ("f9710zwd", "f9710zwg"), "z-fold8-ultra": ("f9760zwd", "f9760zwg"),
}
_MOTO = {
    "x70air": ("1052621", "1052622"), "x70airpro": ("1051915",),
    "g100": ("1052614",), "razr60ultra": ("1044890",),
    "s50neo": ("1042785", "1048722"), "x50ultra": ("1042791",),
}
_NUBIA = {
    "z70ultra": "nubia-z70-ultra", "z70sultra摄影师版": "nubia-z70s-ultra",
    "z80ultra": "nubia-z80-ultra", "flip5g": "nubia-flip-5g", "flip2": "nubia-flip-2-5g",
}


def _compact(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _name(brand, model):
    name = _compact(model).casefold()
    if brand == "三星":
        name = re.sub(r"^(?:samsung(?:\(三星\))?|三星)?(?:galaxy)?", "", name)
        return re.sub(r"^(a5[67])5g$", r"\1", name.replace("plus", "+"))
    if brand == "摩托罗拉":
        return re.sub(r"^(?:联想|摩托罗拉)?(?:moto)?", "", name)
    return re.sub(r"^(?:努比亚|nubia)", "", name)


def urls(brand, model):
    name = _name(brand, model)
    if brand == "三星":
        if name in _RETAIL:
            return [f"{_SAMSUNG}smartphones/galaxy-s/{slug}/" for slug in _RETAIL[name]]
        for slug, codes in _BUSINESS.items():
            if _name(brand, slug.replace("-", "")) == name:
                return [f"{_SAMSUNG}business/smartphones/galaxy-{slug[0]}/galaxy-{slug}-sm-{code}chc/"
                        for code in codes]
    if brand == "摩托罗拉":
        return [f"https://item.lenovo.com.cn/product/{code}.html" for code in _MOTO.get(name, ())]
    if brand == "努比亚" and name in _NUBIA:
        return [f"https://www.nubia.com/cn/products/smartphones/nubia/{_NUBIA[name]}.html"]
    return []


def _specs(page, selector, label, value):
    table = defaultdict(set)
    for item in page.select(selector):
        key, val = item.select_one(label), item.select_one(value)
        if key and val:
            table[_compact(key.get_text())].add(_compact(val.get_text()))
    return {key: values.pop() for key, values in table.items() if len(values) == 1}


def _common(table, dimensions="", weight="", capacity=""):
    out = {}
    if match := re.fullmatch(r"\d+(?:\.\d+)?[x×*](\d+(?:\.\d+)?)[x×*]\d+(?:\.\d+)?", dimensions):
        out["机身宽度"] = match[1] + "mm"
    if match := re.fullmatch(r"约?(\d{2,3}(?:\.\d+)?)(?:克|g)?", weight):
        out["机身重量"] = match[1] + "g"
    if match := re.fullmatch(r"(\d{4,5})(?:mAh\(典型值\))?", capacity):
        out["电池"] = match[1] + "mAh"
    if match := re.fullmatch(r"(\d(?:\.\d+)?)(?:英寸)?(?:\(直角\)/\d(?:\.\d+)?英寸\(圆角\))?",
                             table.get("屏幕尺寸", table.get("尺寸", ""))):
        out["屏幕尺寸"] = match[1] + "英寸"
    pixels = table.get("分辨率", "")
    pairs = re.findall(r"(?<!\d)(\d{3,4})[x×*](\d{3,4})(?!\d)", pixels)
    if len(pairs) == 1:
        out["屏幕分辨率"] = "x".join(sorted(pairs[0], key=int, reverse=True))
    rate = table.get("最高刷新率") or table.get("屏幕刷新率") or pixels
    if match := re.search(r"(?<![\d.])(\d{2,3})Hz(?:,|$)", rate, re.I):
        out["屏幕刷新率"] = match[1] + "Hz"
    nfc = table.get("NFC", "")
    if nfc == "不支持":
        out["NFC"] = nfc
    elif re.fullmatch(r"支持(?:\([^()]+\)(?:、支持\([^()]+\))*)?", nfc):
        out["NFC"] = "支持"
    cpu = table.get("CPU型号", "").replace("®", "").removesuffix("处理器").removesuffix("移动平台")
    if re.fullmatch(r"[\w+.-]{2,35}", cpu) and re.search(r"(?:骁龙|天玑)\d", cpu):
        out["处理器"] = cpu
    return out


def _samsung(page, title, name, url):
    heading = page.select_one("h1.pdd39-anchor-nav__headline, h1.pd11-anchor-nav__headline")
    code = page.select_one("input#modelCode[value]")
    if (not heading or not page.select_one('input#countryCode[value="CN"]') or not code
            or not re.fullmatch(r"SM-[A-Z0-9]+CHC", code["value"])
            or not url.endswith(code["value"].lower() + "/")
            or _name("三星", title.split("|")[0]) != name
            or _name("三星", heading.get_text(strip=True).removesuffix("三星商城专属颜色")) != name):
        return None
    table = _specs(page, ".pdd32-product-spec__content-item, .spec-highlight__detail-specs .spec-highlight__item",
                   ".pdd32-product-spec__content-item-title, .spec-highlight__title",
                   ".pdd32-product-spec__content-item-desc, .spec-highlight__value")
    ram = table.get("内存(GB)", "")
    rom = table.get("存储(GB)", "")
    if not re.fullmatch("[1-9][0-9]?", ram) or not re.fullmatch("[1-9][0-9]{1,3}", rom):
        return None
    dimensions = "" if "折叠尺寸(高*宽*厚,mm)" in table else table.get("尺寸(高*宽*厚,mm)", "")
    fields = _common(table, dimensions, table.get("重量(g)", ""), table.get("电池容量(mAh,典型值)", ""))
    return {"variants": [ram + "+" + rom], "fields": fields} if fields else None


def _moto(page, title, name):
    heading = page.select_one("h1#span_product_name")
    if not heading or title.split("_")[0] != _compact(heading.get_text()):
        return None
    match = re.fullmatch(r"(?:【[^】]+】)?联想moto" + re.escape(name)
                         + r"(?:5G)?([1-9]\d?)(?:GB)?\+(\d{1,4})(GB|TB)?(?!\d)[^+]*",
                         title.split("_")[0], re.I)
    if not match or re.search("限定版|套装", title.split("_")[0]):
        return None
    ram, storage = match[1], match[2] + (match[3] or "GB").upper()
    table = _specs(page, ".good_item .item_row", ".col_one", ".col_values")
    product = _name("摩托罗拉", table.get("产品型号", "")).removesuffix("ai手机")
    if product != name and not product.startswith(name + ram + "+" + match[2]):
        return None
    for key, value in (("运行内存(RAM)", ram + "GB"), ("机身内存(ROM)", storage)):
        if key in table and value not in table[key].upper().split("/"):
            return None
    rom = int(match[2]) * (1024 if storage.endswith("TB") else 1)
    if rom not in (32, 64, 128, 256, 512, 1024, 2048):
        return None
    fields = _common(table, weight=table.get("重量", ""))
    for key, target, pattern in (
            ("宽度", "机身宽度", r"\d{2,3}(?:\.\d+)?mm"), ("RAM存储类型", "内存类型", r"LPDDR\d[Xx]?"),
            ("ROM存储类型", "存储类型", r"(?:UFS|eMMC)\d(?:\.\d)?"), ("生物识别", "指纹识别", r"(?:屏幕|侧边|屏下光学|超声波)指纹"),
            ("充电功率", "有线充电", r"\d{1,3}W(?:有线快充)?"), ("无线充电", "无线充电", r"\d{1,3}W(?:无线快充)?")):
        if re.fullmatch(pattern, table.get(key, "")):
            fields[target] = table[key].removesuffix("有线快充").removesuffix("无线快充")
    if "NFC" not in table and "NFC" in re.split(r"[,、/\\]", table.get("传输接口", "")):
        fields["NFC"] = "支持"
    return {"variants": [f"{ram}+{rom}"], "fields": fields} if fields else None


def _nubia(page, title, name):
    node = page.select_one("product-sub-menu-component[product]")
    if not node or _name("努比亚", title) != name.removesuffix("摄影师版"):
        return None
    try:
        product = json.loads(node["product"])
        info = product["specInfo"]
        path = "/smartphones/nubia/" + _NUBIA[name]
        if (node["currentpage"] != "/content/nubia/cn/cn/products" + path
                or info["dataPath"] != "/content/nubia-product/products/cn" + path
                or _name("努比亚", product["productName"]) != name):
            return None
        table = {}
        for group in info["tabList"]:
            for item in group["specs"]:
                key, value = _compact(item["key"]), _compact(item["value"])
                if key in table and table[key] != value:
                    return None
                table[key] = value
    except (ValueError, TypeError, KeyError):
        return None
    if _name("努比亚", table.get("名称", "")) != name:
        return None
    fields = _common(table, table.get("机身尺寸(mm)", ""), table.get("机身重量(g)", ""), table.get("电池", ""))
    return {"variants": [], "fields": fields} if fields else None


def parse(brand, model, url, body):
    if url not in urls(brand, model):
        return None
    try:
        page = BeautifulSoup(body.decode("utf-8"), "html.parser")
    except UnicodeDecodeError:
        return None
    if not page.title:
        return None
    title = _compact(page.title.get_text())
    name = _name(brand, model)
    if brand == "努比亚":
        return _nubia(page, title, name)
    canonical = page.select_one('link[rel="canonical"][href]')
    if not canonical or canonical["href"] != url:
        return None
    if brand == "三星":
        return _samsung(page, title, name, url)
    return _moto(page, title, name)
