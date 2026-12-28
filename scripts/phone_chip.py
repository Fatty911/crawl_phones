import re
import unicodedata


_VENDORS = {
    "qualcomm": r"高通|qualcomm|骁龙|snapdragon",
    "mediatek": r"联发科|mediatek|mtk|天玑|dimensity|helio",
    "huawei": r"海思|华为|huawei|hisilicon|麒麟|kirin",
    "apple": r"苹果|apple",
    "samsung": r"三星|samsung|exynos",
    "google": r"谷歌|google|tensor",
    "xiaomi": r"小米|xiaomi|玄戒|xring",
    "unisoc": r"紫光展锐|展锐|展讯|虎贲|unisoc|spreadtrum",
}
_FAMILIES = {
    "snapdragon": r"(?:骁龙|snapdragon|(?<![a-z])sd)\s*(\d{1,4})",
    "dimensity": r"(?:天玑|dimensity)\s*(\d{3,5})",
    "helio": r"helio\s*([agpx]\s*\d{2,3})",
    "kirin": r"(?:麒麟|kirin)\s*(\d{3,4})",
    "apple": r"(?:苹果|apple|^)\s*(a\s*[12]\d)",
    "exynos": r"exynos\s*(\d{3,5})",
    "tensor": r"tensor\s*(g\s*\d+)",
    "xring": r"(?:玄戒|xring)\s*(o\s*\d+)",
    "unisoc": r"(?:展锐|展讯|虎贲|unisoc|spreadtrum|^)\s*(t\s*\d{3,4})",
}
_MAKER = dict(snapdragon="qualcomm", dimensity="mediatek", helio="mediatek", kirin="huawei",
              exynos="samsung", tensor="google", xring="xiaomi")
_GENERATIONS = str.maketrans("一二三四五六七八九", "123456789")
_EDITIONS = {"forgalaxy", "monster版", "领先版", "满血版", "风驰版"}
_SUFFIX = re.compile(
    r"[\s(-]*(gen\s*\d+|elite|plus|pro|max|ultra|super|至尊版|for\s+galaxy|monster版|"
    r"领先版|满血版|风驰版|\+(?!\s*\d)|[a-z](?![a-z])|[a-z](?=gen\s*\d))"
)
_SIGNAL = re.compile(r"暂无|未知|待定|--|核心|[一二四六八十\d]核|cortex|频率|[mg]hz|\dnm|架构")


def _read(value):
    text = unicodedata.normalize("NFKC", str(value or "").replace("™", "")).casefold().strip()
    text = re.sub(r"(?:更多|点击型号|•)[^|;]*", "", text).replace("®", "")
    text = re.sub(r"第\s*([一二三四五六七八九\d])\s*代", lambda m: "gen" + m[1].translate(_GENERATIONS), text)
    vendors = {key for key, pattern in _VENDORS.items() if re.search(pattern, text)}
    chips = set()
    for family, pattern in _FAMILIES.items():
        for match in re.finditer(pattern + r"(?!\d)", text):
            number = re.sub(r"\s+", "", match[1])
            prefix = re.search(r"gen\s*(\d+)\s*$", text[:match.start()])
            generation = "gen" + prefix[1] if prefix else ""
            suffix, edition = [], []
            pos = match.end()
            while token := _SUFFIX.match(text, pos):
                part = re.sub(r"\s+", "", token[1])
                if part.startswith("gen"):
                    generation = part
                elif part in _EDITIONS:
                    edition.append(part)
                else:
                    suffix.append({"至尊版": "elite", "plus": "+"}.get(part, part))
                pos = token.end()
            chips.add((family, number, generation, tuple(suffix), tuple(edition)))
            vendors.add(_MAKER.get(family, family))
    return chips, vendors, not text or text in {"-", "无", "n/a"} or bool(_SIGNAL.search(text))


def processor_status(left, right):
    a, va, signal_a = _read(left)
    b, vb, signal_b = _read(right)
    if not (va or vb or signal_a or signal_b):
        return None
    if len(va) > 1 or len(vb) > 1:
        return "待核"
    if va and vb and va != vb:
        return "冲突"
    if not a or not b:
        return "互补" if (va or signal_a) and (vb or signal_b) else "待核"
    if len(a) != 1 or len(b) != 1:
        overlap = {v[:2] for v in a} & {v[:2] for v in b}
        return "待核" if overlap else "冲突"
    x, y = next(iter(a)), next(iter(b))
    if x[:2] != y[:2]:
        return "冲突"
    if x[0] == "snapdragon" and len(x[1]) == 1 and any(not v[2] and "elite" not in v[3] for v in (x, y)):
        return "互补" if x == y else "待核"
    if x[:4] != y[:4]:
        return "冲突"
    if x[4] != y[4]:
        return "待核" if x[4] and y[4] else "互补"
    return "一致"
