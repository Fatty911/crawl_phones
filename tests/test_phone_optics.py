import json
from pathlib import Path

import pytest

from scripts.phone_optics import camera_status, camera_summary, screen_status


def test_optics_contract():
    samples = json.loads((Path(__file__).parent / "fixtures/spec_evidence.json").read_text(encoding="utf-8"))
    comparators = {"屏幕": screen_status, "摄像头参数": camera_status}
    for field, left, right, expected in samples:
        if field in comparators:
            assert comparators[field](left, right) == expected
            assert comparators[field](right, left) == expected


@pytest.mark.parametrize("left,right,result", [
    ("6.78英寸|1080×2400", "6.78英寸|2400*1080", "一致"),
    ("6.78英寸|1080x2400", "6.78英寸|1440x3200", "冲突"),
    ("6.78英寸|10-bit", "6.78英寸|10.7亿色", "一致"),
    ("6.7英寸|FHD+|HDR10", "6.7英寸|FHD+", "一致"),
    ("HDR10+", "HD", "互补"),
    ("HDMI", "HD", "互补"),
    ("LCD|120Hz|6.68英寸", "AMOLED|120Hz|6.77英寸", "冲突"),
    ("6.73英寸|12bit", "6.73英寸|8bit", "冲突"),
    ("AMOLED|触控采样率240Hz|120Hz", "OLED|240Hz", "冲突"),
    ("6.59英寸|2160Hz 高频 PWM调光|触控采样率：240Hz/300Hz", "6.59英寸|120Hz", "一致"),
    ("6.82英寸|144Hz", "6.83英寸|144Hz", "待核"),
    ("内屏8英寸外屏6.5英寸", "主：8英寸副：6.3英寸", "冲突"),
    ("内屏: 120Hz 外屏: 90Hz", "内屏: 90Hz 外屏: 120Hz", "冲突"),
    ("内屏:8英寸|120Hz", "内屏:8英寸144Hz", "待核"),
    ("内屏:8英寸|120Hz", "内屏:8英寸120Hz", "互补"),
    ("主:8英寸副:6英寸|120Hz", "内屏:8英寸144Hz外屏:6英寸120Hz", "待核"),
    ("主:8英寸副:6英寸|120Hz", "内屏:8英寸外屏:6英寸|120Hz", "一致"),
    ("内屏:8英寸|120Hz", "内屏:7英寸144Hz", "冲突"),
    ("外屏:6英寸|LCD", "外屏:6英寸OLED", "待核"),
    ("内屏: 8英寸", "外屏: 6.5英寸", "互补"),
    ("主：8英寸副：6.5英寸", "8英寸|6.1英寸", "冲突"),
    ("8.12英寸", "--|柔性AMOLED|10.7亿色数", "互补"),
    ("未提供", "未知", None),
])
def test_screen_scope_and_units(left, right, result):
    assert screen_status(left, right) == screen_status(right, left) == result


@pytest.mark.parametrize("left,right,result", [
    ("后置:5000万像素；前置:800万像素", "800万像素|5000万像素", "冲突"),
    ("后置:5000+800+200万像素；前置:1600万像素", "5000+800+1600万像素|1600万像素", "冲突"),
    ("后置:5000+5000万像素", "后置:5000万像素", "冲突"),
    ("前置:1200万像素", "后置:1200万像素", "互补"),
    ("后置三摄:5000万像素", "后置双摄:5000万像素", "冲突"),
    ("后置:2亿像素", "后置:200MP", "一致"),
    ("后置摄像头1：5000万像素前置摄像头1：3200万像素纠错", "5000万像素|3200万像素|视频: 8K", "一致"),
    ("视频: 最大支持3840×2160像素；前置视频: 1080P", "5000万像素|800万像素", "互补"),
    ("距离感应|800万像素,超广角摄像头", "5000+800万像素|3200万像素", "待核"),
    ("未提供", "未知", None),
])
def test_camera_sides_and_lens_counts(left, right, result):
    assert camera_status(left, right) == camera_status(right, left) == result


def test_camera_summary_normalizes_sides_not_pixel_density_or_video():
    value = "后置摄像头1：5000万像素后置摄像头2：800万像素后置摄像头3：5000万像素前置摄像头1：5000万像素纠错"
    raw = {"像素": value, "后置视频拍摄": "4K", "前置视频拍摄": "1080P", "像素密度": "400ppi"}
    assert camera_summary(raw) == "后置: 5000+800+5000万像素；前置: 5000万像素"
    assert camera_summary({"后置相机": "2亿像素", "前置摄像头像素": "3200万像素"}) == "后置: 20000万像素；前置: 3200万像素"
    assert camera_summary({"后置视频拍摄": "4K", "像素密度": "400ppi"}) == ""
