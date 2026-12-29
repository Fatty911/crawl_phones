import pytest

from scripts.phone_brand_mi import followup, parse, parse_followup, urls


def test_apple_support_identifies_exact_phone_and_storage():
    model = "苹果iPhone17 Pro"
    url, = urls("苹果", model)
    assert url == "https://support.apple.com/zh-cn/125090"
    html = """<title>iPhone 17 Pro - 技术规格 - 官方 Apple 支持 (中国)</title>
    <h1>iPhone 17 Pro - 技术规格</h1>
    <div><h3>容量<sup>1</sup></h3><p>256GB</p><p>1TB</p></div>
    <div><h3>尺寸与重量</h3>宽度：71.9 毫米 高度：150 毫米 重量：204 克</div>
    <div><h3>显示屏</h3>6.3 英寸 (对角线) 2622 x 1206 像素分辨率 刷新率最高可达 120Hz</div>
    <div><h3>芯片</h3>A19 Pro 芯片</div>
    <div><h3>蜂窝网络和无线连接</h3>支持读卡器模式的 NFC</div>
    <div><h3>电源和电池</h3>40瓦适配器 MagSafe 无线充电 (功率最高可达 15 瓦)</div>"""
    result = parse("苹果", model, url, html.encode())
    assert result["variants"] == ["256", "1024"]
    assert result["fields"] == {"机身宽度": "71.9mm", "机身重量": "204g", "屏幕尺寸": "6.3英寸",
                                "屏幕分辨率": "2622x1206", "屏幕刷新率": "120Hz", "处理器": "A19Pro",
                                "NFC": "支持", "无线充电": "15W"}
    for change in [html.replace("<h1>iPhone 17 Pro", "<h1>iPhone 17 Pro Max"),
                   html.replace("<title>iPhone 17 Pro", "<title>iPhone 17"), html.replace("容量", "其他")]:
        assert parse("苹果", model, url, change.encode()) is None
    assert parse("苹果", model, urls("苹果", "iPhone 17")[0], html.encode()) is None
    assert not urls("苹果", "苹果iPhone 17 Pro 未发布版")


def test_meizu_uses_bound_pairs_and_omits_material_dependent_weights():
    model = "魅族21 Pro"
    url, = urls("魅族", model)
    html = """<title>【魅族 21 PRO】参数 - 魅族官网</title>
    <div class="desc-block"><div class="slide-block">基本信息
    <p><span>名称</span><span>魅族 21 PRO 开放式 AI 终端</span></p>
    <p><span>容量</span><span>12GB+256GB / 16GB+1TB</span></p>
    <p>宽度 74.42mm 重量 214g（玻璃）208g（有机硅）</p></div>
    <div class="slide-block">屏下 3D 超声波指纹</div></div>"""
    result = parse("魅族", model, url, html.encode())
    assert result["variants"] == ["12+256", "16+1024"]
    assert result["fields"] == {"机身宽度": "74.42mm", "指纹识别": "超声波屏下指纹"}
    assert parse("魅族", model, url, html.replace("21 PRO 开放式", "21 开放式").encode()) is None
    assert parse("魅族", model, url, html.replace("12GB+256GB / 16GB+1TB", "12GB/16GB 256GB/1TB").encode()) is None


@pytest.mark.parametrize("brand,model,slug", [("小米", "小米17 Pro", "xiaomi-17-pro"),
                                               ("红米", "REDMI K90 Pro Max", "redmi-k90-pro-max")])
def test_xiaomi_requires_same_product_and_static_official_entry(brand, model, slug):
    url, = urls(brand, model)
    body = (f"<title>{model}</title>" + '<script>var $GLOBAL_PAGE_INFO = {"product_info":{"name":"' +
            model + '"}};</script>').encode()
    args = brand, model, url, body
    index, = followup(*args)
    assert index.endswith(f"/src/pages/{slug}/specs/index.html")
    js = index.replace("src/pages/", "").replace("index.html", "entry-1778678001254.js")
    html = f'<script src="{js}"></script>'.encode()
    assert followup(*args, {index: html}) == [js]
    content = f'''report({{prodName:"{slug}"}});'<div><span class="text_1">16GB+1TB 最高可选<br>
    运行内存：12GB / 16GB LPDDR5X<br>机身存储：256GB/512GB/1TB UFS 4.1<br>
    宽度：71.8mm<br>6300mAh (typ) / 6150mAh (min)<br>100W 有线秒充<br>22.5W 无线反充</span></div>'
    '''.encode()
    extra = {index: html, js: content}
    result = parse_followup(*args, extra)
    assert result["variants"] == ["16+1024"]
    legacy = f'prod:"https://cdn.cnbj1.fds.api.mi-img.com/product-images/{slug}_199288/specs"'.encode()
    legacy_body = content.replace(f'prodName:"{slug}"'.encode(), legacy)
    assert parse_followup(*args, {**extra, js: legacy_body}) == result
    assert parse_followup(*args, {**extra, js: legacy.replace(slug.encode(), b"other") + content}) is None
    assert result["fields"] == {"机身宽度": "71.8mm", "电池": "6300mAh", "有线充电": "100W",
                                "内存类型": "LPDDR5X", "存储类型": "UFS4.1"}
    assert not followup(*args, extra)
    assert not followup(*args, {index: html.replace(b".com/", b".com.evil.test/")})
    assert not followup(*args, {index: html.replace(slug.encode(), b"other")})
    assert not followup(brand, model, url, body.replace(b'{"name":"', b'{"name":"other'))
    for data in [None, {}, {index: html}, {**extra, js: content.replace(slug.encode(), b"other")},
                 {**extra, js: content.replace(b"16GB+1TB", b"12GB/16GB+256GB/512GB")}]:
        assert parse_followup(*args, data) is None
