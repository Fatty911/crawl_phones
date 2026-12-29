import json

from scripts.phone_brand_oppo import parse, urls


def document(url, title, content):
    return (f'<link rel="canonical" href="{url}"><title>{title}</title>' + content).encode()


def sections(items, css="param-detail-item"):
    return "".join(f'<section class="{css}"><h2>{key}</h2><div>{value}</div></section>'
                   for key, value in items.items())


def test_find_x8_validates_model_canonical_and_typical_battery():
    model = "OPPO Find X8"
    url, = urls("OPPO", model)
    assert url == "https://www.oppo.com/cn/smartphones/series-find-x/find-x8/specs/"
    table = sections({"存储": "12GB+256GB，16GB+1TB", "尺寸与重量": "宽<br>约 74.33 毫米<br>重量<br>约190克，约191克",
                      "电池": "5630mAh/21.79Wh（典型值）<br>5490mAh/21.25Wh（额定值）<br>快速充电<br>80W超级闪充，兼容50W超级闪充<br>50W无线闪充",
                      "显示": "分辨率<br>2760×1256 像素<br>最高支持120Hz刷新率<br>最高支持240Hz触控采样率"})
    raw = document(url, "OPPO Find X8 产品参数 | OPPO 官方网站", '<h2 class="detail-name">OPPO Find X8</h2>' + table)
    result = parse("OPPO", model, url, raw)
    assert result["variants"] == ["12+256", "16+1024"]
    assert result["fields"] == {"电池": "5630mAh", "机身宽度": "74.33mm", "屏幕刷新率": "120Hz",
                                "屏幕分辨率": "2760x1256", "有线充电": "80W", "无线充电": "50W"}
    assert parse("OPPO", model + " Pro", url, raw) is None
    assert parse("OPPO", model, url, raw.replace(b"find-x8", b"find-x8-pro")) is None
    assert parse("OPPO", model, url, raw.replace(b"X8</h2>", b"X8 Pro</h2>")) is None
    assert parse("OPPO", model, url.replace("/cn/", "/en/"), raw) is None


def test_oneplus_13t_sensor_comes_from_the_named_parameter_component():
    url, = urls("一加", "OnePlus 13T")
    assert url == "https://www.oneplus.com/cn/13t/specs"
    props = {"SPU_NAME_CN": "一加 13T", "SENSOR_TYPE": "接近感应器、屏下光学指纹传感器、霍尔传感器",
             "RAM_CAPACITIES": "12GB+256GB,16GB+1TB", "RESOLUTION": "FHD+ 2640×1216 像素",
             "BODY_WIDTH": "71.70 毫米", "NFC_FUNCTIONS": "支持读写 NFC 卡片",
             "BATTERY_CAPACITY": "2×3900mAh/29.33Wh（典型值），等效7800mAh电池能量"}
    table = [{"list": [{"propertycode": k, "propertyvalue": v} for k, v in props.items()]}]
    dsl = {"byId": {"a": {"type": "CmpParameterCn", "attr": {"parameterCn": {"parameterList": table}}},
                    "b": {"type": "CmpNavigation", "SENSOR_TYPE": "屏下超声波指纹"}}}
    page = document(url, "一加 13T 参数规格", "<script>window.pageDsl=" + json.dumps(dsl) + ";</script>")
    result = parse("一加", "一加13T", url, page)
    assert result["fields"] == {"机身宽度": "71.70mm", "屏幕分辨率": "2640x1216", "指纹识别": "屏下光学指纹",
                                "电池": "7800mAh", "NFC": "支持"}
    assert parse("一加", "一加13T", url, page.replace(b'13T"', b'15T"')) is None
    assert parse("一加", "一加13T", url, page.replace(b"window.pageDsl=", b"window.pageDsl=bad")) is None


def test_huawei_edition_columns_remain_separate():
    url, = urls("华为", "华为Mate X7")
    assert url == "https://consumer.huawei.com/cn/phones/mate-x7/specs/"

    def panels(deluxe, standard):
        return "".join(f'<div class="multi-watchGt-item"><div class="multi-watchGt-title">'
                       f'HUAWEI Mate X7 {edition}</div><p>{value}</p></div>'
                       for edition, value in [("典藏版", deluxe), ("", standard)])

    content = sections({
        "存储": panels("16GB RAM +512GB/1TB ROM<br>20GB RAM +1TB ROM（手写笔套装）", "12GB RAM +256GB/512GB ROM"),
        "尺寸与重量": panels("约236g", "约235g"),
        "电池": panels("5600mAh（典型值）", "5525mAh（典型值）"),
    }, "large-accordion__item")
    raw = document(url, "HUAWEI Mate X7 规格参数 - 华为官网", "<h1>HUAWEI Mate X7 规格参数</h1>" + content)
    standard = parse("华为", "华为Mate X7", url, raw)
    deluxe = parse("华为", "HUAWEI Mate X7 典藏版", url, raw)
    assert standard == {"variants": ["12+256", "12+512"], "fields": {"机身重量": "235g", "电池": "5525mAh"}}
    assert deluxe == {"variants": ["16+1024", "16+512"], "fields": {"机身重量": "236g", "电池": "5600mAh"}}
    assert parse("华为", "华为Mate X7", url, raw.replace(b"X7 </div>", b"X7 Ultra</div>")) is None


def test_no_cartesian_product_or_ambiguous_cpu():
    url, = urls("华为", "华为Mate 80 Pro")
    data = sections({"处理器": "麒麟9030Pro(16GB RAM版本)<br>麒麟9030(12GB RAM版本)",
                     "存储": "运行内存(RAM)<br>12GB/16GB RAM<br>机身内存(ROM)<br>256GB/512GB/1TB ROM",
                     "电池": "5750mAh（典型值）"}, "large-accordion__item")
    raw = document(url, "HUAWEI Mate 80 Pro 参数规格 - 华为官网", "<h1>HUAWEI Mate 80 Pro 参数规格</h1>" + data)
    assert parse("华为", "华为Mate80Pro", url, raw) == {"variants": [], "fields": {"电池": "5750mAh"}}


def test_realme_explicit_pair_is_not_an_independent_ram_rom_product():
    model = "真我GT Neo6"
    url = urls("真我", model)[0]
    assert url == "https://www.realme.com/cn/realme-gt-neo-6/specs"
    specs = sections({"屏幕": "屏幕尺寸：6.78英寸<br>分辨率：2780*1264",
                      "内存与容量": "最高16GB+1TB<br>RAM：12GB/16GB LPDDR5X<br>ROM：256GB/512GB/1TB UFS 4.0"},
                     "sec-params-unit")
    raw = document(url, "真我GT Neo6 立即购买-realme真我官方商城",
                   f'<nav class="sec-navbar"><a href="{url}">参数</a></nav><section class="sec-specs-params">{specs}</section>')
    result = parse("真我", model, url, raw)
    assert result["variants"] == ["16+1024"]
    assert result["fields"]["屏幕分辨率"] == "2780x1264"
    assert result["fields"]["屏幕尺寸"] == "6.78英寸"
