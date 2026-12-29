import json
import re
import unicodedata

from bs4 import BeautifulSoup


_APPLE = {
    "14pro": "111849", "14promax": "111846", "14plus": "111854",
    "16": "121029", "16plus": "121030", "16pro": "121031", "16promax": "121032", "16e": "122208",
    "17": "125089", "17pro": "125090", "17promax": "125091", "air": "125092", "17e": "126470",
    "18pro": "148590", "18promax": "148591", "duo": "148588",
}
_CDN = "https://mishop-pc.cnbj1.mi-fds.com/mishop-pc/production/mishop_pc/"
_PAIR = r"([1-9]\d?)GB\+([1-9]\d{0,3})([TG])B"


def _compact(text):
    return "".join(unicodedata.normalize("NFKC", text.replace("™", "")).split()).replace("®", "")


def _name(model):
    name = _compact(model).casefold().replace("apple(苹果)", "苹果")
    name = re.sub(r"^(?:apple|苹果)?iphone", "iphone", name)
    name = re.sub(r"^小米", "xiaomi", re.sub(r"^红米", "redmi", name))
    return re.sub(r"(?:开放式ai终端|ai手机)$", "", name)


def urls(brand, model):
    name = _name(model)
    if brand == "苹果" and name.startswith("iphone"):
        key = _APPLE.get(name[6:])
        return [f"https://support.apple.com/zh-cn/{key}"] if key else []
    if brand == "魅族" and re.fullmatch(r"魅族(?:note|lucky)?\d{1,3}(?:pro|note)?", name):
        return [f"https://www.meizu.com/{name[2:]}/spec/"]
    prefix = {"小米": "xiaomi", "红米": "redmi"}.get(brand)
    if not prefix or not name.startswith(prefix):
        return []
    tail = name[len(prefix):].replace("至尊版", "ultra").replace("+", "plus")
    match = re.fullmatch(r"(civi|note|turbo|mixflip|mixfold)?(k?\d{1,3}[strc]?)(pro|ultra)?(max|plus)?", tail)
    if not match:
        return []
    family, number, edition, suffix = match.groups()
    if family in {"mixflip", "mixfold"}:
        family, number = "mix", family[3:] + number
    slug = "-".join(filter(None, (prefix, family, number, edition, suffix)))
    return [f"https://www.mi.com/prod/{slug}/specs"]


def _page(body):
    return BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")


def _values(fields, key, text, pattern, unit=""):
    values = set(re.findall(pattern, text))
    if len(values) == 1:
        fields[key] = values.pop() + unit


def _apple(page, model):
    title = _name(model) + "-技术规格"
    if not page.h1 or _name(page.h1.get_text()) != title or _name(page.title.get_text()) != title + "-官方apple支持(中国)":
        return None
    for note in page.select("sup"):
        note.decompose()
    sections = {}
    for heading in page.select("h3"):
        key = _compact(heading.get_text())
        sections[key] = sections.get(key, "") + _compact(heading.parent.get_text())[len(key):]
    capacity = sections.get("容量", "")
    if not re.fullmatch(r"(?:\d+[GT]B(?:、|,)?)+", capacity):
        return None
    variants = [str(int(n) * (1024 if u == "T" else 1)) for n, u in re.findall(r"(\d+)([GT])B", capacity)]
    size, screen = sections.get("尺寸与重量", ""), sections.get("显示屏", "")
    fields = {}
    _values(fields, "机身宽度", size, r"宽度:(\d{2}(?:\.\d+)?)毫米", "mm")
    _values(fields, "机身重量", size, r"重量:(\d{3}(?:\.\d+)?)克", "g")
    _values(fields, "屏幕尺寸", screen, r"(\d\.\d+)英寸\(对角线\)", "英寸")
    _values(fields, "屏幕分辨率", screen.replace("×", "x"), r"(\d{3,4}x\d{3,4})像素分辨率")
    _values(fields, "屏幕刷新率", screen, r"刷新率[^。]{0,12}?(\d{2,3})Hz", "Hz")
    _values(fields, "处理器", sections.get("芯片", ""), r"^(A\d{2}(?:Pro|仿生)?)芯片")
    if re.search(r"(?<!不)支持读卡器模式的NFC", sections.get("蜂窝网络和无线连接", "")):
        fields["NFC"] = "支持"
    _values(fields, "无线充电", "".join(sections.values()), r"MagSafe无线充电\(功率最高可达(\d+)瓦", "W")
    return {"variants": variants, "fields": fields} if fields else None


def _android(lines, pairs):
    variants = set()
    for line in pairs:
        line = line.removesuffix("最高可选")
        if re.fullmatch(_PAIR + "(?:[/、,|]" + _PAIR + ")*", line):
            for ram, storage, unit in re.findall(_PAIR, line):
                gb = int(storage) * (1024 if unit == "T" else 1)
                if gb >= 32:
                    variants.add(f"{ram}+{gb}")
    if not variants:
        return None
    text = "|" + "|".join(lines).replace("×", "x")
    fields = {}
    _values(fields, "机身宽度", text, r"宽度[:|]?(\d{2}(?:\.\d+)?)mm", "mm")
    if re.search(r"重量[:|]?\d", text):
        _values(fields, "机身重量", text, r"(?<![\d.])(\d{3}(?:\.\d+)?)g(?![a-zA-Z])", "g")
    _values(fields, "屏幕尺寸", text, r'(?:尺寸[:|]?|(?<=\|))(\d\.\d{1,2})(?:英寸|′′|")', "英寸")
    _values(fields, "屏幕分辨率", text.replace("*", "x"), r"分辨率[:|]?(\d{3,4}x\d{3,4})")
    _values(fields, "屏幕刷新率", text, r"(?:刷新率|显示帧率)[:|]?(?:LTPO)?(?:最高)?(?:\d+[-~])?(\d{2,3})Hz", "Hz")
    _values(fields, "电池", text, r"(\d{4,5})mAh\((?:典型值|typ)\)", "mAh")
    _values(fields, "有线充电", text, r"(?<![\d.])(\d{1,3})W(?:小米澎湃)?有线(?:秒充|快充|闪充|\+)", "W")
    _values(fields, "无线充电", text, r"(?<![\d.])(\d{1,3})W(?:小米澎湃)?无线(?:秒充|快充|闪充)", "W")
    _values(fields, "处理器", text, r"((?:第[一二三四五六七八九\d]代)?骁龙\d+[sS]?(?:至尊版|\+|Gen\d)?|"
            r"天玑\d{3,4}(?:\+|Ultra)?|紫光展锐T\d+|玄戒O\d+)(?![A-Za-z0-9])")
    _values(fields, "内存类型", text.upper(), r"(LPDDR\d[XAT]*)")
    _values(fields, "存储类型", text.upper(), r"(UFS\d\.\d)")
    if re.search(r"多功能NFC|NFC功能|NFC\|?支持", text) and not re.search(r"不支持(?:多功能)?NFC|NFC\|?不支持", text):
        fields["NFC"] = "支持"
    _values(fields, "指纹识别", text, r"(超声波指纹|侧边指纹|光学屏下指纹|屏下光学指纹)")
    if fields.get("指纹识别") == "超声波指纹" and re.search("屏下(?:3D)?超声波|3D超声波指纹|超声波屏下", text):
        fields["指纹识别"] = "超声波屏下指纹"
    return {"variants": sorted(variants), "fields": fields} if fields else None


def parse(brand, model, url, body):
    if not body or url not in urls(brand, model):
        return None
    page = _page(body)
    if not page.title:
        return None
    if brand == "苹果":
        return _apple(page, model)
    if brand != "魅族" or _name(page.title.get_text()).replace("ai手机】", "】") != f"【{_name(model)}】参数-魅族官网":
        return None
    blocks = page.select(".desc-block .slide-block")
    if not blocks:
        return None
    entries = {}
    for p in blocks[0].select("p"):
        parts = p.find_all("span", recursive=False)
        if len(parts) == 2:
            key, value = (_compact(el.get_text()) for el in parts)
            if key in {"名称", "容量"} and key in entries:
                return None
            entries[key] = value
    if _name(entries.get("名称", "")) != _name(model):
        return None
    lines = [_compact(t) for block in [*blocks, *page.select(".paragraph")] for t in block.stripped_strings]
    return _android(lines, [entries.get("容量", "")])


def followup(brand, model, url, body, extra=None):
    if brand not in {"小米", "红米"} or not body or url not in urls(brand, model):
        return []
    page = _page(body)
    if not page.title or _name(page.title.get_text()) != _name(model):
        return []
    for node in page.select("script"):
        text = (node.string or "").partition("$GLOBAL_PAGE_INFO = ")[2]
        if not text:
            continue
        try:
            info = json.JSONDecoder().raw_decode(text)[0]["product_info"]
        except (KeyError, TypeError, ValueError):
            return []
        if not isinstance(info, dict) or not isinstance(info.get("name"), str) or _name(info["name"]) != _name(model):
            return []
        slug = url.split("/")[-2]
        index = _CDN + f"src/pages/{slug}/specs/index.html"
        if not extra or index not in extra:
            return [index]
        if not extra[index]:
            return []
        pattern = re.escape(_CDN + f"{slug}/specs/entry-") + r"\d{13}\.js"
        links = {s["src"] for s in _page(extra[index]).select("script[src]") if re.fullmatch(pattern, s["src"])}
        return sorted(links - extra.keys()) if len(links) == 1 else []
    return []


def parse_followup(brand, model, url, body, extra):
    first = followup(brand, model, url, body)
    if not first or not extra or not extra.get(first[0]):
        return None
    second = followup(brand, model, url, body, {first[0]: extra[first[0]]})
    if not second or not extra.get(second[0]):
        return None
    text = extra[second[0]].decode("utf-8", errors="replace")
    slug = url.split("/")[-2]
    names = set(re.findall(r'prodName:"([a-z0-9-]+)"', text))
    names.update(re.findall(r'prod:"https://cdn\.cnbj1\.fds\.api\.mi-img\.com/product-images/'
                            r'(?:new-product-images/)?([a-z0-9-]+)_\d+(?:/specs)?"', text))
    if names != {slug}:
        return None
    lines = []
    for span in _page(extra[second[0]]).select("span[class^=text_]"):
        if _compact(span.parent.get_text()).startswith("背屏"):
            continue
        if not span.get_text(strip=True).startswith("*"):
            lines.extend(_compact(t) for t in span.stripped_strings)
    return _android(lines, lines)
