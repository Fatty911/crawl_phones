import json
import re
import unicodedata
from urllib.parse import urlsplit

from bs4 import BeautifulSoup


def _compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def _name(text):
    return _compact(text).lower().replace("huawei", "华为").replace("oneplus", "一加").replace(
        "realme真我", "真我").replace("realme", "真我")


def urls(brand, model):
    name = _name(model)
    if not name.startswith(brand.lower()) or len(name) > 48:
        return []
    slug = name[len(brand):].replace("+", "plus")
    if brand == "华为":
        slug = slug.removesuffix("典藏版").replace("非凡大师", "-ultimate-design")
        slug = slug.replace("畅享", "changxiang-").replace("活力版", "-huoliban").replace("尊享版", "-zunxiangban")
        slug = re.sub(r"^(mate|pura)(x)", r"\1-\2", slug).replace("xt2", "xt-2")
        slug = re.sub(r"^pocket(\d)", r"pocket-\1", slug)
        if not re.fullmatch(r"(?:pura|mate|nova|pocket|changxiang)[a-z0-9-]+", slug):
            return []
        slug = re.sub(r"(?<!-)(pro|max|plus|ultra|air|rs|flip|se)", r"-\1", slug)
        return [f"https://consumer.huawei.com/cn/phones/{slug}/specs/"]
    if brand == "OPPO":
        slug = slug.replace("卫星通信版", "-satellite").replace("活力版", "-energy-edition")
        family = re.match(r"^(findx|findn|reno|a|k)\d", slug)
        if not family or not re.fullmatch(r"[a-z0-9-]+", slug):
            return []
        slug = re.sub(r"(find|pro|plus|ultra|turbo|max|gt)", lambda m: "find-" if m[0] == "find" else "-" + m[0], slug)
        group = family[1].replace("find", "find-")
        return [f"https://www.oppo.com/cn/smartphones/series-{group}/{slug}/specs/"]
    if brand == "一加":
        slug = slug.replace("至尊版", "-ultra").replace("竞速版", "-racing-edition")
        if not re.fullmatch(r"(?:ace|turbo)?\d+[a-z-]*", slug):
            return []
        slug = re.sub(r"^(ace|turbo)", r"\1-", slug).replace("pro", "-pro")
        return [f"https://www.oneplus.com/cn/{slug}/specs"]
    if brand == "真我" and re.fullmatch(r"(?:gt|gtneo|neo|v)?\d+[a-z]*", slug):
        code = re.sub(r"^(gtneo|gt|neo|v)", r"\1-", slug).replace("gtneo", "gt-neo")
        code = re.sub(r"(pro|plus|se|turbo|(?<=\d)t$)", r"-\1", code)
        alt = code.replace("-pro", "pro")
        return [f"https://www.realme.com/cn/realme-{code}/specs",
                f"https://www.realme.com/cn/more-products/realme-{alt}/specs"]
    return []


def _oneplus(page, name):
    scripts = [s.string for s in page.select("script") if s.string and "window.pageDsl=" in s.string]
    if len(scripts) != 1:
        return {}
    dsl, _ = json.JSONDecoder().raw_decode(scripts[0].partition("window.pageDsl=")[2].lstrip())
    tables = [item["attr"]["parameterCn"]["parameterList"] for item in dsl["byId"].values()
              if item.get("type") == "CmpParameterCn"]
    if len(tables) != 1:
        return {}
    props = {}
    for section in tables[0]:
        for item in section["list"]:
            key = item["propertycode"]
            value = _compact(re.sub(r"</?br\s*/?>|\n", "|", item.get("propertyvalue") or ""))
            if key in props and value != props[key]:
                return {}
            props[key] = value
    if _name(props.get("SPU_NAME_CN", "")) != name:
        return {}
    def get(key):
        return props.get(key, "")

    return {
        "尺寸与重量": "宽|" + get("BODY_WIDTH") + "|重量|" + get("BODY_WEIGHT"),
        "存储": "|".join(get(k) for k in ("RAM_CAPACITIES", "RAM_SPECIFICATIONS", "ROM_SPECIFICATIONS")),
        "屏幕": "尺寸|" + get("SCREEN_SIZE") + "|分辨率|" + get("RESOLUTION") + "|刷新率|" + get("REFRESH_RATE"),
        "电池": get("BATTERY_CAPACITY") + "|快速充电|" + get("FAST_CHARGING"),
        "传感器": get("SENSOR_TYPE"), "NFC": get("NFC_FUNCTIONS"), "处理器": get("PROCESSING_PLATFORM"),
    }


def _sections(page, brand, name, url):
    title = _name(page.title.get_text())
    if brand == "一加":
        if title not in {name + "参数", name + "参数规格", name + "规格参数"}:
            return {}
        return _oneplus(page, name)
    if brand == "OPPO":
        if title != name + "产品参数|oppo官方网站" or {_name(h.get_text()) for h in page.select(".detail-name")} != {name}:
            return {}
        nodes = page.select(".param-detail-item")
    elif brand == "真我":
        link = urlsplit(url).path
        if (not (title.startswith(name + "立即购买") or title.startswith(name + "参数") or name + "新品手机" in title)
                or not any(a["href"] in (link, url) for a in page.select(".sec-navbar a[href]"))):
            return {}
        nodes = page.select(".sec-specs-params .sec-params-unit, .sec-specs-params .params-row")
    else:
        primary = name.removesuffix("典藏版")
        headings = {primary + suffix for suffix in ("参数规格", "规格参数")}
        if title.removesuffix("-华为官网") not in headings or not any(_name(h.get_text()) in headings for h in page.select("h1")):
            return {}
        nodes = page.select(".large-accordion__item")
    parts = {}
    edition_confirmed = not name.endswith("典藏版")
    for node in nodes:
        key, _, value = _compact(node.get_text("|", strip=True).replace("\n", "|")).partition("|")
        panels = node.select(".multi-watchGt-item")
        if panels:
            matched = [panel for panel in panels if panel.select_one(".multi-watchGt-title")
                       and _name(panel.select_one(".multi-watchGt-title").get_text()) == name]
            if len(matched) != 1:
                continue
            value = _compact(matched[0].get_text("|", strip=True)).partition("|")[2]
            if key == "存储":
                edition_confirmed = True
        parts[key] = parts.get(key, "") + "|" + value
    return parts if edition_confirmed else {}


def _variants(storage):
    def capacities(raw):
        return [str(int(n) * (1024 if u == "T" else 1)) for n, u in re.findall(r"(?<!\d)(\d{1,4})([GT])B", raw)]

    versions = set()
    for pair in re.finditer(r"(?<![\d/])(\d{1,2})GB(?:RAM)?\+(\d{1,4}[GT]B(?:/\d{1,4}[GT]B)*)(?!\+)", storage):
        if re.match(r"(?:ROM)?\([^)]*(?:套装|定制|特别版|限定版)", storage[pair.end():]):
            continue
        versions.update(pair[1] + "+" + size for size in capacities(pair[2]) if int(size) >= 32)
    if not versions:
        ram = re.findall(r"运行内存(?:\(RAM\))?\|([\dGB/]+)RAM", storage)
        rom = re.findall(r"机身内存(?:\(ROM\))?\|([\dGTB/]+)ROM", storage)
        if len(rom) == 1 and len(ram) == 1 and re.fullmatch(r"\d{1,2}GB", ram[0]):
            versions.update(ram[0][:-2] + "+" + size for size in capacities(rom[0]))
        elif len(rom) == 1 and "RAM" not in storage and "运行内存" not in storage:
            versions.update(capacities(rom[0]))
    return sorted(versions)


def _extract(parts):
    def section(*keys):
        return "|".join(parts.get(key, "") for key in keys)

    def put(key, source, pattern, unit=""):
        matches = set(re.findall(pattern, source))
        if len(matches) == 1:
            fields[key] = matches.pop() + unit

    fields = {}
    size = section("尺寸与重量", "外观尺寸")
    put("机身宽度", size, r"宽度?[:|≈]?约?(\d{2,3}(?:\.\d+)?)(?:毫米|mm)", "mm")
    put("机身重量", size, r"(?<![\d.])(\d{3}(?:\.\d+)?)(?:克|g)", "g")
    screen = section("显示", "屏幕")
    put("屏幕尺寸", screen, r"尺寸[:|](\d(?:\.\d+)?)英寸", "英寸")
    put("屏幕分辨率", re.sub(r"[×*X]", "x", screen), r"分辨率[:|](?:[A-Z]+\+,?)?(\d{3,4}x\d{3,4})")
    rates = re.findall(r"(?<!\d)(\d{2,3})Hz(?:LTPO)?(?:自适应)?刷新率", screen)
    rates.extend(re.findall(r"刷新率[:|](?:最高)?(?:\d+[-/])*(\d{2,3})Hz", screen))
    rates.extend(re.findall(r"部分场景最高支持(\d{2,3})Hz", screen))
    if len(set(rates)) == 1:
        fields["屏幕刷新率"] = rates[0] + "Hz"
    battery = section("电池", "充电与电池")
    equivalent = re.sub(r"2[×*]\d+mAh[^|,]*?\(典型值\),等效(\d+)mAh", r"\1mAh(典型值)", battery)
    put("电池", equivalent, r"(?<![×*\d])(\d{4,5})mAh(?:/[\d.]+Wh(?:/L)?|[\u4e00-\u9fa5]{2,6})?\(典型值\)", "mAh")
    charging = section("充电", "电池", "充电与电池")
    put("有线充电", charging, r"(?:快速充电[:|]|有线(?:充电|快充)[:|](?:手机)?支持最大超级快充|"
        r"\|(?=\d+W(?:超级闪充|光速秒充)))(?:最大支持:)?(\d{2,3})W(?!无线|反向)", "W")
    put("无线充电", charging, r"(?:\||无线充电[:|])(?:最大支持:|支持)?(\d{2,3})W(?:华为)?无线(?:闪充|超级快充)", "W")
    mem = section("存储", "内存与容量")
    put("内存类型", mem, r"(LPDDR\d+[A-Z]*)")
    put("存储类型", mem, r"(UFS\d+(?:\.\d+)?)")
    cpu = section("处理器", "芯片").replace("®", "")
    put("处理器", cpu, r"(?:^|\|)(?:移动平台\|)?((?:高通|MediaTek|联发科)?(?:第[一二三四五六七八九十]代)?"
        r"(?:麒麟|天玑|骁龙)\d+[A-Za-z+]*(?:至尊版|旗舰芯|移动平台)*)(?=[,|(:]|$)")
    nfc = section("NFC").strip("|")
    connections = section("数据功能", "遥控与连接", "网络与连接")
    if nfc.startswith("不支持") or re.search(r"不支持NFC(?:功能|[,|]|$)|NFC\|不支持(?:[,|]|$)", connections):
        fields["NFC"] = "不支持"
    elif nfc.startswith("支持") or re.search(r"(?<!不)支持(?:读写)?NFC|多功能NFC|NFC\|支持", connections):
        fields["NFC"] = "支持"
    finger = section("感应器", "传感器", "生物识别")
    if not re.search(r"(?:无|不支持)[^,|]{0,8}指纹", finger):
        kinds = set(re.findall(r"(超声波?|光学|侧边|侧面)(?:屏下)?指纹", finger))
        if len(kinds) == 1:
            kind = kinds.pop()
            fields["指纹识别"] = "屏下超声波指纹" if kind.startswith("超声") else "屏下光学指纹" if kind == "光学" else "侧边指纹"
    return {"fields": fields, "variants": _variants(mem)} if fields and mem.strip("|") else None


def parse(brand, model, url, body):
    if url not in urls(brand, model):
        return None
    try:
        page = BeautifulSoup(body.decode("utf-8"), "html.parser")
        if not page.title or [n.get("href") for n in page.select('link[rel="canonical"]')] != [url]:
            return None
        for node in page.select("sup,.item-left-labelNum"):
            node.decompose()
        return _extract(_sections(page, brand, _name(model), url))
    except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return None
