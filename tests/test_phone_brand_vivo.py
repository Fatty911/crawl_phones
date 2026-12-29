import pytest

from scripts.phone_brand_vivo import parse, urls


@pytest.mark.parametrize("brand,model,slug", [
    ("vivo", "vivo Y500", "y500"),
    ("vivo", "vivo X200 Pro mini", "x200promini"),
    ("iQOO", "iQOO Neo10 Pro+", "iqooneo10proplus"),
    ("荣耀", "荣耀WIN RT", "honor-win-rt/spec/"),
    ("荣耀", "HONOR Magic V5", "honor-magic-v5/spec/"),
    ("荣耀", "荣耀畅玩80 Plus", "honor-changwan-80-plus/spec/"),
])
def test_manufacturer_slug(brand, model, slug):
    base = "https://www.honor.com/cn/phones/" if brand == "荣耀" else "https://m.vivo.com.cn/vivo/param/"
    assert urls(brand, model) == [base + slug]
    assert urls(brand, model + "/../fake") == []


def vivo_section(group, label, text):
    return (f'<li class="parameter-item"><h2>{group}</h2><ul><li class="attr-item">'
            + (f'<p class="attr-item-name">{label}</p>' if label else "")
            + f'<div class="more-text-content"><p>{text}</p></div></li></ul></li>')


def honor_section(group, label, text):
    return (f'<div class="products-spec-component-level-1"><h2>{group}</h2><div>'
            + (f"<h3>{label}</h3>" if label else "")
            + f'<div><div class="cc-product-content-container" data-value="{text}" data-class="p2"></div>'
            '<div class="cc-product-content-container" data-value="24GB+1TB" data-class="p4"></div></div></div></div>')


def test_vivo_explicit_price_pairs_and_active_model_required():
    url, = urls("vivo", "vivo X200 Pro")
    head = ('<title>vivo X200 Pro 专业影像旗舰 - vivo官方网站</title><div class="product-name-list">'
            '<span>X200 Pro mini</span><span class="active">X200 Pro</span></div>')
    price = ("vivo X200 Pro（12GB+256GB）：5299.00元<br/>vivo X200 Pro（16GB+512GB）：5999元<br/>"
             "vivo X200 Pro 卫星通信版（16GB+1TB）：6799元<br/>vivo X200 Pro mini（8GB+128GB）：3999元")
    page = head + "".join(vivo_section(*args) for args in [
        ("建议零售价", "", price), ("存储", "机身存储（ROM）", "256GB/512GB/1TB"),
        ("存储", "运行内存（RAM）", "12GB/16GB"), ("物理规格", "宽度", "75.95mm"),
        ("物理规格", "重量", "蓝：228g<br>黑：223g"), ("指纹识别", "", "3D超声波单点指纹"),
        ("数据连接", "NFC", "支持读卡器模式"), ("屏幕显示", "刷新率", "0.1~120Hz"),
        ("处理器", "CPU型号", "天玑 9400"), ("电池信息", "充电规格", "90W有线闪充&30W无线闪充"),
    ])
    def read(html, address=url):
        return parse("vivo", "vivo X200 Pro", address, html.encode())
    result = read(page)
    assert result["variants"] == ["12+256", "16+512"]
    assert result["fields"] == {"机身宽度": "75.95mm", "指纹识别": "超声波屏下指纹", "NFC": "支持",
                                "屏幕刷新率": "120Hz", "处理器": "天玑9400", "有线充电": "90W", "无线充电": "30W"}
    assert read(page.replace(price, "暂无")) is None
    assert read(page.replace('class="active">X200 Pro', 'class="active">X200 Pro mini')) is None
    assert read(page.replace('<title>vivo X200 Pro', '<title>vivo X200 Pro mini')) is None
    assert read(page, url.replace("m.vivo.com.cn", "example.org")) is None


def test_iqoo_equivalent_capacity_and_storage_types():
    url, = urls("iQOO", "iQOO Neo10 Pro")
    body = ('<title>iQOO Neo10 Pro - vivo智能手机官方网站</title><div class="product-name-list">'
            '<span class="active">iQOO Neo10 Pro</span></div>')
    body += "".join(vivo_section(*args) for args in [
        ("建议零售价", "", "全网通：<br>12GB+256GB：3199元<br>16GB+1TB：4299.00元"),
        ("电池信息", "电池容量", "典型容量：3050mAh，等效于6100mAh。<br>额定容量：2980mAh，等效于5960mAh。"),
        ("存储", "RAM类型", "LPDDR5X 四通道"), ("存储", "ROM类型", "UFS 4.1"),
        ("屏幕显示", "分辨率", "2800 × 1260"), ("屏幕显示", "尺寸（英寸）", "6.78英寸")
    ])
    result = parse("iQOO", "iQOO Neo10 Pro", url, body.encode())
    assert result == {"variants": ["12+256", "16+1024"],
                      "fields": {"电池": "6100mAh", "内存类型": "LPDDR5X", "存储类型": "UFS4.1",
                                 "屏幕分辨率": "2800x1260", "屏幕尺寸": "6.78英寸"}}


def test_honor_ignores_notes_reverse_power_and_sku_dependent_values():
    url, = urls("荣耀", "荣耀WIN RT")
    body = '<title>荣耀WIN-RT-手机参数 | 荣耀官方网站</title><h1 class="product-name">荣耀 WIN RT</h1>'
    body += "".join(honor_section(*args) for args in [
        ("存储", "", "12GB+256GB\n16GB+512GB"), ("尺寸与重量", "重量", "约225克（含电池）"),
        ("尺寸与重量", "宽度", "折叠态：74.3mm\n展开态：145.9mm"), ("屏幕", "屏幕分辨率", "1272*2800"),
        ("电池", "有线快充", "支持最大100W超级快充，支持27W有线反向快充"),
        ("电池", "无线充电", "仅512GB版本支持80W无线快充"), ("电池", "电池容量", "10000mAh（典型值）"),
        ("传感器", "传感器", "指纹传感器、接近光传感器（使用超声代替）"), ("传感器", "NFC", "不支持"),
    ])
    result = parse("荣耀", "荣耀WIN RT", url, body.encode())
    assert result == {"variants": ["12+256", "16+512"],
                      "fields": {"机身重量": "225g", "屏幕分辨率": "2800x1272", "电池": "10000mAh",
                                 "有线充电": "100W", "NFC": "不支持"}}
    assert parse("荣耀", "荣耀WIN RT", url, body.replace("荣耀 WIN RT", "荣耀 WIN").encode()) is None
    assert parse("荣耀", "荣耀WIN RT", url, body.replace("荣耀WIN-RT-", "荣耀WIN-").encode()) is None
    assert parse("荣耀", "荣耀WIN RT", url, body.replace("12GB+256GB\n16GB+512GB", "12/16GB 256/512GB").encode()) is None
