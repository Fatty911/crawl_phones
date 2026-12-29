import json

import pytest

from scripts.phone_brand_extra import parse, urls


def test_samsung_verifies_single_mainland_sku():
    url, other = urls("三星", "三星Galaxy S24")
    assert url != other and urls("三星", "三星S24") == [url, other]
    code = url.rstrip("/").split("-sm-")[-1].upper()
    page = (f'<title>Samsung Galaxy S24 | 三星电子 中国</title><link rel="canonical" href="{url}">'
            f'<input id="countryCode" value="CN"><input id="modelCode" value="SM-{code}">'
            '<h1 class="pdd39-anchor-nav__headline">Galaxy S24 三星商城专属颜色\n</h1>')
    for key, value in [("内存(GB)", "12"), ("存储 (GB)", "256"), ("用户可用存储(GB)", "219.1"),
                       ("尺寸 (高*宽*厚, mm)", "147.0 x 70.6 x 7.6"), ("重量 (g)", "167"), ("NFC", "支持"),
                       ("电池容量 (mAh, 典型值)", "4000"), ("尺寸", "6.2英寸(直角)/6.0英寸(圆角)")]:
        page += (f'<li class="pdd32-product-spec__content-item"><p class="pdd32-product-spec__content-item-title">{key}</p>'
                 f'<p class="pdd32-product-spec__content-item-desc">{value}</p></li>')
    def read(html, address=url):
        return parse("三星", "三星S24", address, html.encode())
    assert read(page) == {"variants": ["12+256"], "fields": {"机身宽度": "70.6mm", "机身重量": "167g",
                                                             "屏幕尺寸": "6.2英寸", "NFC": "支持", "电池": "4000mAh"}}
    assert read(page, other) is None
    assert read(page.replace('value="CN"', 'value="US"')) is None
    assert read(page.replace("CHC", "TGY")) is None
    assert read(page.replace("Galaxy S24 三星", "Galaxy S24+ 三星")) is None
    assert read(page.replace("存储 (GB)", "不可用")) is None
    assert read(page, url.replace(".com.cn", ".com")) is None


def test_moto_declared_pair_is_checked_against_ram_rom():
    url = urls("摩托罗拉", "Moto g100")[0]
    heading = "联想moto g100 8GB+256GB 青峰绿"
    page = (f'<link rel="canonical" href="{url}"><title>{heading}_联想商城</title>'
            f'<h1 id="span_product_name">{heading}</h1><div class="good_item">')
    for key, value in [("产品型号", "g100"), ("运行内存(RAM)", "8GB/12GB"), ("机身内存(ROM)", "256GB/512GB"),
                       ("宽度", "76.5mm"), ("充电功率", "30W有线快充"), ("生物识别", "侧边指纹"),
                       ("无线充电", "20W及以下"), ("传输接口", "蓝牙,NFC"), ("电池容量", "7000mAh")]:
        page += f'<div class="item_row"><div class="col_one">{key}</div><div class="col_values">{value}</div></div>'
    page += "</div>"
    def read(html):
        return parse("摩托罗拉", "摩托罗拉moto g100", url, html.encode())
    assert read(page) == {"variants": ["8+256"], "fields": {"机身宽度": "76.5mm", "有线充电": "30W",
                                                          "指纹识别": "侧边指纹", "NFC": "支持"}}
    assert read(page.replace("8GB/12GB", "12GB")) is None
    assert read(page.replace("g100 8GB", "g100 Pro 8GB")) is None
    assert read(page.replace(">g100<", ">g100s<")) is None
    assert read(page.replace(heading, heading + "限定版")) is None


def test_nubia_china_without_storage_is_only_a_model_observation():
    url, = urls("努比亚", "努比亚Z70 Ultra")
    path = "/smartphones/nubia/nubia-z70-ultra"
    product = {"productName": "nubia Z70 Ultra", "specInfo": {
        "dataPath": "/content/nubia-product/products/cn" + path,
        "tabList": [{"specs": [{"key": "名称", "value": "nubia Z70 Ultra"},
                               {"key": "电池", "value": "6150mAh（典型值）"},
                               {"key": "机身尺寸（mm）", "value": "164.3*77.1*8.6"}]}]}}
    page = (f'<title>nubia Z70 Ultra</title><product-sub-menu-component currentpage="/content/nubia/cn/cn/products{path}" '
            f"product='{json.dumps(product)}'></product-sub-menu-component>")
    def read(html):
        return parse("努比亚", "nubia Z70 Ultra", url, html.encode())
    assert read(page) == {"variants": [], "fields": {"机身宽度": "77.1mm", "电池": "6150mAh"}}
    assert read(page.replace("products/cn", "products/en")) is None
    assert read(page.replace("Z70 Ultra", "Z70S Ultra", 1)) is None
    assert read(page.replace("Z70 Ultra", "Z70 Ultra 特别版")) is None


@pytest.mark.parametrize("brand,name", [("努比亚", "红魔11Pro"), ("三星", "三星S24 FE"),
                                          ("摩托罗拉", "moto X70 Air 限定版"), ("三星", "../S24")])
def test_models_without_a_confirmed_directory_are_not_inferred(brand, name):
    assert urls(brand, name) == []
