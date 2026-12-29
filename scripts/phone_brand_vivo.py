import re
import unicodedata
from collections import defaultdict

from bs4 import BeautifulSoup


def _clean(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def _name(brand, text):
    name = _clean(text).casefold()
    if brand == "荣耀":
        return re.sub("^honor", "荣耀", name)
    return name


def urls(brand, model):
    name = _name(brand, model)
    if brand in ("vivo", "iQOO") and name.startswith(brand.casefold()):
        slug = name.removeprefix("vivo").replace("+", "plus")
        slug = slug.replace("长续航版", "cxh").replace("王者荣耀十周年典藏版", "edition")
        if re.fullmatch(r"(?:[xys]|iqoo)[a-z0-9]*\d[a-z0-9]*", slug):
            return [f"https://m.vivo.com.cn/vivo/param/{slug}"]
    if brand == "荣耀" and name.startswith(brand):
        slug = name.removeprefix(brand).replace("畅玩", "changwan-").replace("焕新版", "-new")
        slug = slug.replace("magicv", "magic-v").replace("robotphone", "robot-phone")
        slug = re.sub(r"(?<=[a-z0-9])(pro|max|ultra|air|mini|flip|plus|turbo|gt|rt|rsr)", r"-\1", slug)
        if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            return [f"https://www.honor.com/cn/phones/honor-{slug}/spec/"]
    return []


def _table(page, brand, name):
    table = defaultdict(list)
    title = _name(brand, page.title.get_text())
    if brand == "荣耀":
        heads = page.select("h1.product-name")
        if len(heads) != 1 or _name(brand, heads[0].get_text()) != name:
            return {}
        if not re.match(re.escape(name) + r"(?:[\u4e00-\u9fff]|\||$)", title.replace("-", "")):
            return {}
        for section in page.select(".products-spec-component-level-1"):
            if not section.h2:
                continue
            group = _clean(section.h2.get_text())
            for node in section.select('.cc-product-content-container[data-class="p2"][data-value]'):
                label = node.parent.parent.find("h3")
                key = _clean(label.get_text()) if label else group
                table[group, key].extend(node["data-value"].splitlines())
    else:
        active = page.select(".product-name-list .active")
        if len(active) != 1 or _name(brand, active[0].get_text()) not in {name, name.removeprefix("vivo")}:
            return {}
        if not re.match(re.escape(name) + r"(?:-|[\u4e00-\u9fff]|$)", title):
            return {}
        for section in page.select(".parameter-item"):
            if not section.h2:
                continue
            group = _clean(section.h2.get_text())
            for item in section.select(".attr-item"):
                content = item.select_one(".more-text-content")
                label = item.select_one(".attr-item-name")
                if content:
                    key = _clean(label.get_text()) if label else group
                    table[group, key].extend(content.stripped_strings)
    return {pair: "\n".join(_clean(s) for s in lines if s.strip()) for pair, lines in table.items()}


def _variants(text, name):
    result = set()
    for line in text.casefold().splitlines():
        pair = re.fullmatch(r"(.*?)([1-9]\d?)gb\+(\d{1,4})([gt])b\)?(?::\d+(?:\.\d+)?元?)?", line)
        if not pair or pair[1].removesuffix("(") not in {"", name, name.removeprefix("vivo")}:
            continue
        storage = int(pair[3]) * (1024 if pair[4] == "t" else 1)
        if storage in (32, 64, 128, 256, 512, 1024, 2048):
            result.add((int(pair[2]), storage))
    return [f"{ram}+{rom}" for ram, rom in sorted(result)]


def _battery(text):
    for line in text.splitlines():
        if "典型" not in line or "额定" in line:
            continue
        segment = line.split("等效")[-1]
        yield from re.findall(r"(?<!\d)(\d{4,5})mAh", segment, re.I)


def _fields(t):
    out = {}

    def put(key, values, unit=""):
        values = set(values)
        if len(values) == 1:
            out[key] = values.pop() + unit

    def get(group, key):
        return t.get((group, key), "")

    def measure(key, text, pattern, unit):
        if not re.search(r"版本|仅|内屏|外屏|折叠|展开", text) and (
                key == "屏幕刷新率" or not re.search(r"\d[-~/至]\d", text)):
            put(key, re.findall(pattern, text, re.I), unit)

    body = "尺寸与重量" if ("尺寸与重量", "宽度") in t else "物理规格"
    measure("机身宽度", get(body, "宽度"), r"(?<![\d.])(\d{2,3}(?:\.\d+)?)mm", "mm")
    measure("机身重量", get(body, "重量"), r"(?<![\d.])(\d{2,3}(?:\.\d+)?)(?:g|克)", "g")
    size = get("屏幕", "屏幕尺寸") or get("屏幕显示", "尺寸(英寸)")
    measure("屏幕尺寸", size, r"(?<![\d.])(\d(?:\.\d+)?)英寸", "英寸")
    pixels = get("屏幕", "屏幕分辨率") or get("屏幕显示", "分辨率")
    pairs = re.findall(r"(\d{3,4})[xX×*](\d{3,4})", pixels)
    put("屏幕分辨率", ("x".join(sorted(pair, key=int, reverse=True)) for pair in pairs))
    refresh = get("屏幕", "屏幕刷新率") or get("屏幕显示", "刷新率")
    measure("屏幕刷新率", refresh, r"(?<![\d.])(\d{2,3})Hz", "Hz")
    cpu = re.sub(r"[®™\ufe0f]", "", get("处理器", "CPU型号")).removesuffix("移动平台")
    if (re.fullmatch(r"[\w+.-]{2,40}", cpu) and re.search(r"\d", cpu)
            and len(re.findall(r"骁龙|天玑|麒麟|Snapdragon|Dimensity", cpu, re.I)) == 1):
        out["处理器"] = cpu
    for label, key, pattern in (("RAM类型", "内存类型", r"LPDDR\d[XxTt]?(?:Ultra(?:Pro)?)?"),
                                ("ROM类型", "存储类型", r"(?:UFS|eMMC)\d(?:\.\d)?")):
        kind = re.sub(r"[双四八]通道$", "", get("存储", label))
        if re.fullmatch(pattern, kind, re.I):
            out[key] = kind
    battery = get("电池", "电池容量") or get("电池信息", "电池容量")
    if not re.search("版本|仅", battery):
        put("电池", _battery(battery), "mAh")
    watts = defaultdict(set)
    for label, group in [("充电规格", "电池信息"), ("有线快充", "电池"), ("有线充电", "电池"),
                         ("无线快充", "电池"), ("无线充电", "电池")]:
        text = get(group, label)
        if re.search("版本|仅|不支持", text):
            continue
        for clause in re.split("[,\n。;&、]", text):
            if re.search("反向|反充|兼容|充电器", clause):
                continue
            key = "无线充电" if "无线" in label + clause else "有线充电"
            watts[key].update(re.findall(r"(?<![\d.])([1-9]\d{0,2})W(?!h)", clause, re.I))
    for key, values in watts.items():
        put(key, values, "W")
    sensors = get("传感器", "传感器")
    nfc = "\n".join([get("数据连接", "NFC"), get("传感器", "NFC"), get("连接与定位", "NFC"),
                     sensors.partition("\nNFC\n")[2]])
    if not re.search("版本|仅", nfc):
        put("NFC", re.findall(r"^不?支持", nfc, re.M))
    fp = "\n".join([get("指纹识别", "指纹识别"), get("传感器", "指纹传感器"), sensors,
                    get("传感器", "其他传感器")])
    if "指纹" in fp and not re.search("不支持|版本|仅", fp):
        options = {r"超声波?(?:3D)?(?:单点|屏下)?指纹": "超声波屏下指纹",
                   r"屏下光学指纹|光学屏下指纹": "光学屏下指纹", r"侧[边面](?:电容)?指纹": "侧边指纹"}
        methods = [value for pattern, value in options.items() if re.search(pattern, fp, re.I)]
        if not methods and re.search("屏幕指纹|屏下指纹", fp):
            methods.append("屏下指纹")
        put("指纹识别", methods)
    return out


def parse(brand, model, url, body):
    if url not in urls(brand, model):
        return None
    try:
        page = BeautifulSoup(body.decode("utf-8"), "html.parser")
    except UnicodeDecodeError:
        return None
    canonical = page.select_one('link[rel="canonical"][href]')
    if not page.title or (canonical and canonical["href"] != url):
        return None
    name = _name(brand, model)
    table = _table(page, brand, name)
    section = "存储" if brand == "荣耀" else "建议零售价"
    variants = _variants(table.get((section, section), ""), name)
    fields = _fields(table)
    if variants and fields:
        return {"variants": variants, "fields": fields}
    return None
