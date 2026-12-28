import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal


def _text(value):
    value = unicodedata.normalize("NFKC", str(value or "")).replace("纠错", "")
    return re.sub(r"\s+", "", value).upper()


_SIDE = re.compile(r"(后置|前置|后摄|前摄)(?:相机|摄像头?|镜头)?(?:像素)?(?:\d+(?=:))?:?")
_PIXELS = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?(?:\+\d+(?:\.\d+)?)*)"
                     r"(万|亿|MP)(?:像素|(?=$|[+,|;()]|主摄|超广角|长焦|微距|前置|后置))")
_FACTOR = {"万": 1, "亿": 10000, "MP": 100}


def _pixels(text):
    return [Decimal(n) * _FACTOR[unit] for numbers, unit in _PIXELS.findall(text)
            for n in numbers.split("+") if Decimal(n) > 0]


def _lenses(text):
    sides = defaultdict(list)
    labels = list(_SIDE.finditer(text))
    if labels:
        for index, label in enumerate(labels):
            end = labels[index + 1].start() if index + 1 < len(labels) else len(text)
            pixels = _pixels(text[label.end():end])
            if pixels:
                sides[label[1][0]].extend(pixels)
    if not sides:
        parts = text.split("|")
        if len(parts) >= 2 and all(_PIXELS.fullmatch(part) for part in parts[:2]) and not _pixels("|".join(parts[2:])):
            sides["后"], sides["前"] = _pixels(parts[0]), _pixels(parts[1])
        elif pixels := _pixels(text):
            sides["未知"] = pixels
    return dict(sides)


def camera_summary(raw):
    sides = _lenses(_text(raw.get("像素")))
    for side in ("后", "前"):
        if side in sides:
            continue
        for suffix in ("置摄像头像素", "置相机像素", "置相机", "置摄像头", "摄像素"):
            pixels = _pixels(_text(raw.get(side + suffix)))
            if pixels:
                sides[side] = pixels
                break
    if not sides:
        return ""

    def label(side):
        return (side + "置: " if side != "未知" else "") + "+".join(
            format(n.normalize(), "f") for n in sides[side]) + "万像素"
    if len(sides) > 1:
        sides.pop("未知", None)
    return "；".join(label(side) for side in ("后", "前", "未知") if side in sides)


_COUNT = re.compile(r"(后置|前置):?([单双二三四五六1-6])(?:摄|颗镜头|个摄像头|颗摄像头|镜头)")


def camera_evidence(row):
    detail = row.get("摄像头像素明细")
    if not detail:
        return row.get("摄像头参数")
    counts = [match[0] for match in _COUNT.finditer(_text(row.get("摄像头参数")))]
    return "；".join([str(detail), *dict.fromkeys(counts)])


def video_specs(row):
    sections = defaultdict(list)
    for label in ("后置视频", "前置视频"):
        for key in (label + "拍摄", label):
            if row.get(key):
                sections[label].append(str(row[key]))
    text = unicodedata.normalize("NFKC", str(row.get("摄像头参数") or ""))
    labels = list(re.finditer(r"([前后](?:置|摄)?\s*)?(?:视频|录像)(?:拍摄|录制)?\s*:?\s*", text))
    for i, match in enumerate(labels):
        end = labels[i+1].start() if i+1 < len(labels) else len(text)
        value = text[match.end():end].strip(" ,;|、")
        if value:
            label = "前置视频" if (match[1] or "").startswith("前") else "后置视频"
            sections[label].append(value)
    return {key: "|".join(dict.fromkeys(parts)) for key, parts in sections.items()}


def video_status(left, right):
    aliases = {"8K":4320, "4K":2160, "7680×4320":4320, "3840×2160":2160,
               "1920×1080":1080, "1280×720":720, "FHD":1080, "UHD":2160, "2K":1440}
    def modes(raw):
        text = _text(raw).replace("*", "×").replace("X", "×")
        tokens = list(re.finditer(r"(?<![\d.])(?:[248]K|7680×4320|3840×2160|1920×1080|1280×720|FHD|UHD|(?:4320|2160|1440|1080|720)P)", text))
        result = defaultdict(set)
        for i, token in enumerate(tokens):
            resolution = int(token[0][:-1]) if token[0].endswith("P") else aliases[token[0]]
            tail = text[token.end():tokens[i+1].start() if i+1 < len(tokens) else None]
            for numbers in re.findall(r"(\d+(?:\.\d+)?(?:[/、,]\d+(?:\.\d+)?)*)\s*(?:FPS|帧|HZ|P\b)", tail):
                result[resolution].update(map(Decimal, re.split(r"[/、,]", numbers)))
            short = re.match(r"^@?(\d{2,3})(?=$|[|;])", tail)
            if short:
                result[resolution].add(Decimal(short[1]))
            result.setdefault(resolution, set())
        return result
    x, y = modes(left), modes(right)
    if not x or not y:
        return "待核" if x or y else "互补"
    if max(x) != max(y):
        return "冲突"
    for mode in x.keys() & y.keys():
        if x[mode] and y[mode] and x[mode] != y[mode]:
            return "待核" if x[mode] & y[mode] else "冲突"
    return "一致" if x == y else "互补"


def camera_status(left, right):
    a, b = _text(left), _text(right)
    x, y = _lenses(a), _lenses(b)
    counts = []
    for text in (a, b):
        labels = defaultdict(set)
        for side, n in _COUNT.findall(text):
            labels[side[0]].add(int(n.translate(str.maketrans("单双二三四五六", "1223456"))))
        if any(len(values) > 1 for values in labels.values()):
            return "待核"
        counts.append({side: next(iter(values)) for side, values in labels.items()})
    uncertain = False
    for side in counts[0].keys() | counts[1].keys():
        if side in counts[0] and side in counts[1] and counts[0][side] != counts[1][side]:
            return "冲突"
        if any(side in spec and side in lenses and len(lenses[side]) != spec[side] for spec, lenses in zip(counts, (x, y))):
            uncertain = True
    if uncertain:
        return "待核"
    if not x and not y:
        return "互补" if re.search(r"视频|FPS|[248]K|1080P|感应|陀螺仪|镜头|摄像|[单双二三四五六]摄", a + "|" + b) else None
    if not x or not y:
        return "互补"
    if "未知" in x or "未知" in y:
        xx, yy = (Counter(n for group in sides.values() for n in group) for sides in (x, y))
        if not (xx & yy):
            return "冲突"
        if x.keys() == y.keys() and xx == yy and _PIXELS.fullmatch(a) and _PIXELS.fullmatch(b):
            return "一致"
        return "待核"
    common = x.keys() & y.keys()
    if not common:
        return "互补"
    for side in common:
        if Counter(x[side]) != Counter(y[side]):
            return "冲突"
    return "一致" if x.keys() == y.keys() else "互补"


_SCOPE = re.compile(r"([内外主副]屏(?:幕)?|[主副](?=:)):?")
_RATE = re.compile(r"(\d+(?:\.\d+)?)HZ")


def _screen_specs(text):
    specs = defaultdict(set)
    specs["尺寸"].update(map(Decimal, re.findall(r"(\d+(?:\.\d+)?)(?:英?寸|吋|\"|INCH(?:ES)?|IN\b)", text)))
    normalized = text.replace("FULLHD", "FHD").replace("QUADHD", "QHD").replace("ULTRAHD", "UHD")
    specs["分辨率等级"].update(re.findall(r"(?<![A-Z])(?:QHD|FHD|UHD|HD)(?![A-Z])\+?", normalized.replace("WQHD", "QHD")))
    grades = {720: "HD", 1080: "FHD", 1440: "QHD", 2160: "UHD"}
    for height in re.findall(r"(?<![\dX×*])(\d{3,4})P(?![A-Z])", text):
        specs["分辨率等级"].add(grades.get(int(height), height + "P"))
    for label in re.findall(r"(?<![\d.])(\d(?:\.\d+)?K\+?)(?![A-Z])", text):
        specs["分辨率等级"].add(label)
    for width, height in re.findall(r"(\d{3,5})[×X*](\d{3,5})", text):
        short, long = sorted((int(width), int(height)))
        specs["分辨率"].add((short, long))
        if short in grades:
            specs["分辨率等级"].add(grades[short] + ("+" if long * 9 > short * 16 else ""))
    for panel in re.findall(r"OLED|LCD|IPS", text):
        specs["材质"].add("LCD" if panel == "IPS" else panel)
    if "TFT" in text and not specs["材质"]:
        specs["材质"].add("TFT")
    for depth in re.findall(r"(?<!\d)(8|10|12)-?BIT", text):
        specs["色深"].add(int(depth))
    for number, unit in re.findall(r"(\d+(?:\.\d+)?)(万|亿)色", text):
        colors = float(number) * (1e4 if unit == "万" else 1e8)
        depth = next((b for b in (8, 10, 12) if abs(colors / 2 ** (b * 3) - 1) < 0.1), None)
        specs["色深"].add(depth or colors)
    for part in re.split(r"[|,;、]", text):
        if re.match(r"(?:触控|采样|触摸|PWM|调光|触点|触屏)", part) and "刷新" not in part:
            continue
        for match in _RATE.finditer(part):
            before, after = part[:match.start()], part[match.end():]
            if re.search(r"(?:触控|采样|触摸|PWM|调光|触点|触屏)[^,;|0-9]{0,8}$", before):
                continue
            if re.match(r"(?:超?高频)?(?:触控|采样|触摸|PWM|调光|触点|触屏)", after):
                continue
            hz = Decimal(match[1])
            if 0 < hz <= 500:
                specs["刷新率"].add(hz)
    return {name: values for name, values in specs.items() if values}


def _screens(value):
    chunks = defaultdict(list)
    for part in _text(value).split("|"):
        split = _SCOPE.split(part)
        chunks[""].append(split[0])
        for scope, text in zip(split[1::2], split[2::2]):
            chunks["内" if scope[0] in "内主" else "外"].append(text)
    return {scope: spec for scope, parts in chunks.items() if (spec := _screen_specs("|".join(parts)))}


def _compare_spec(name, first, second):
    if first == second:
        return "一致"
    if name == "分辨率等级":
        if {v.rstrip("+") for v in first} == {v.rstrip("+") for v in second}:
            return "待核"
        if any("K" in v for v in first | second) and not all("K" in v for v in first | second):
            return "待核"
    if name == "材质" and "TFT" in first | second:
        return "待核"
    if first & second:
        return "待核" if first < second or second < first else "冲突"
    if name == "尺寸" and len(first) == len(second) == 1:
        one, two = next(iter(first)), next(iter(second))
        if abs(one - two) <= Decimal("0.01"):
            return "待核"
        if abs(one - two) <= Decimal("0.05") and round(one, 1) == round(two, 1) and (
            one == round(one, 1) or two == round(two, 1)
        ):
            return "互补"
    return "冲突"


def screen_status(left, right):
    x, y = _screens(left), _screens(right)
    if not x and not y:
        return "互补" if re.search(r"屏|采样|触控|PWM|调光", _text(left) + "|" + _text(right)) else None
    states = set()
    scoped_x, scoped_y = x.keys() - {""}, y.keys() - {""}
    if scoped_x and scoped_y:
        for report, other in ((x, y), (y, x)):
            for name, values in report.get("", {}).items():
                assigned = [spec[name] for source in (report, other)
                            for side, spec in source.items() if side and name in spec]
                if any(items != values for items in assigned):
                    states.add("待核")
                elif name not in other.get("", {}):
                    states.add("未分屏")
    for sx, a in x.items():
        for sy, b in y.items():
            if sx and sy and sx != sy:
                continue
            if sx == sy:
                for numeric, named in ((a,b), (b,a)):
                    if ("分辨率" in numeric and "分辨率等级" not in numeric
                            and "分辨率等级" in named and "分辨率" not in named):
                        states.add("待核")
                    if "分辨率" in numeric and len(numeric.get("分辨率等级", ())) > len(numeric["分辨率"]):
                        states.add("待核")
            for name in a.keys() & b.keys():
                if sx == sy:
                    states.add(_compare_spec(name, a[name], b[name]))
                elif sx and not scoped_y:
                    states.add(_compare_spec(name, set().union(*(s.get(name, set()) for s in x.values())), b[name]))
                elif sy and not scoped_x:
                    states.add(_compare_spec(name, a[name], set().union(*(s.get(name, set()) for s in y.values()))))
    if "冲突" in states:
        return "冲突"
    if "待核" in states:
        return "待核"
    if any({"尺寸", "材质"} & (x[scope].keys() ^ y[scope].keys()) for scope in x.keys() & y.keys()):
        return "互补"
    if "一致" not in states or scoped_x != scoped_y or "未分屏" in states:
        return "互补"
    return "一致"


def screen_disputes(values):
    reports = {source: _screens(value) for source, value in values.items()}
    units = {"尺寸": "英寸", "刷新率": "Hz", "色深": "bit"}
    if not all(set(report) == {""} for report in reports.values()):
        return values
    summary = {source: [] for source in values}
    for field in ("尺寸", "材质", "刷新率", "分辨率", "分辨率等级", "色深"):
        readings = {source: report[""][field] for source, report in reports.items() if field in report[""]}
        if len({frozenset(items) for items in readings.values()}) < 2:
            continue
        for source, items in readings.items():
            labels = []
            for item in sorted(items):
                if field == "分辨率":
                    labels.append("×".join(map(str, item)))
                elif field == "色深" and item not in (8, 10, 12):
                    labels.append(f"{item / 10000:g}万色")
                else:
                    labels.append(str(item) + units.get(field, ""))
            summary[source].append(field + "/".join(labels))
    if not all(summary.values()):
        return values
    return {source: "、".join(items) for source, items in summary.items()}
