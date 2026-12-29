#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import csv
import glob
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from urllib.parse import urlsplit

if __package__:
    from .phone_chip import processor_status
    from .phone_optics import camera_evidence, camera_status, camera_summary, screen_disputes, screen_status, video_specs, video_status
else:
    from phone_chip import processor_status
    from phone_optics import camera_evidence, camera_status, camera_summary, screen_disputes, screen_status, video_specs, video_status

DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(DIR)

FIXED = [
    '数据来源',
    '验证状态',
    '交叉验证差异',
    '品牌',
    '型号',
    '手机ID',
    '上市时间',
    '价格',
    '机身宽度',
    '机身尺寸',
    '摄像头参数',
    '超广角缩放倍数',
]

VALIDATION_FIELDS = ('处理器', '内存', '存储', '屏幕', '电池', '摄像头参数', '上市时间')
DISPLAY_FIELDS = ('屏幕尺寸', '屏幕材质', '屏幕分辨率', '屏幕刷新率')
CHARGING_FIELDS = ('有线充电', '无线充电', '无线反向充电', '有线反向充电', '反向充电')
EXTRA_FIELDS = ('电池典型容量', '电池额定容量', '电池最小容量', '电池可拆卸性', 'NFC', '机身重量', '机身厚度', '摄像头总数')
REPORT_FIELDS = (*VALIDATION_FIELDS, *DISPLAY_FIELDS, *CHARGING_FIELDS, *EXTRA_FIELDS,
                 '内存类型', '存储类型', '后置视频', '前置视频')
VALIDATION_MISSING_VALUES = {
    '', '-', '--', '—', '–', '/', 'n/a', 'na', 'null', 'none', 'unknown', 'nan', 'undefined',
    '未知', '无', '不详', '待定', '暂无', '暂无数据', '暂无信息', '暂无资料', '未提供', '未公布', '未披露', '未说明',
}
SOURCE_VALIDATION_ROWS_FIELD = '_source_validation_rows'

AUDITED_EQUIVALENT_HEADER_ALIASES = {
    '定位系统': '定位导航',
    'WiFi(WLAN)': 'WLAN功能',
    'NFC功能': 'NFC',
    '机身颜色': '手机颜色',
}


HEADER_MAP = {
    '国内发布时间': '上市时间',
    '发布时间': '上市时间',
    '发布日期': '上市时间',
    '上市日期': '上市时间',
    '电商报价': '电商最低报价',
    '参考价格': '参考报价',
    '首发价格': '首发价',
    '上市价': '首发价',
    '售价': '价格',
    '报价': '价格',
    '手机名称': '型号',
    'name': '型号',
    '产品名称': '型号',
    'CPU型号': '处理器',
    'CPU': '处理器',
    'CPU品牌': '处理器',
    '处理器型号': '处理器',
    '处理器': '处理器',
    '屏幕尺寸': '屏幕',
    '主屏尺寸': '屏幕',
    '屏幕': '屏幕',
    '屏幕大小': '屏幕',
    '屏幕类型': '屏幕',
    '分辨率': '屏幕分辨率',
    '主屏分辨率': '屏幕分辨率',
    '屏幕分辨率': '屏幕分辨率',
    '后置摄像头': '摄像头参数',
    '后置相机': '摄像头参数',
    '后置摄像头像素': '摄像头参数',
    '前置摄像头': '摄像头参数',
    '前置相机': '摄像头参数',
    '前置摄像头像素': '摄像头参数',
    '摄像头名称': '摄像头参数',
    '摄像头总数': '摄像头参数',
    '摄像头特色': '摄像头参数',
    '变焦倍数': '摄像头参数',
    '传感器尺寸': '摄像头参数',
    '镜头片数': '摄像头参数',
    '焦距': '摄像头参数',
    '其他摄像头参数': '摄像头参数',
    '电池容量': '电池',
    '电池容量(mAh)': '电池',
    '电池': '电池',
    '电池类型': '电池',
    'RAM容量': '内存',
    '运行内存': '内存',
    '运行内存(RAM)': '内存',
    '内存': '内存',
    '运存类型': '内存',
    'RAM存储类型': '内存',
    'ROM容量': '存储',
    '机身存储': '存储',
    '机身容量': '存储',
    '存储': '存储',
    'ROM存储类型': '存储',
    '存储类型': '存储',
    '存储卡': '容量扩展',
    '扩展卡': '容量扩展',
    '机身尺寸': '机身尺寸',
    '尺寸': '机身尺寸',
    '长度': '机身长度',
    '宽度': '机身宽度',
    '厚度': '机身厚度',
    '重量': '机身重量',
    '机身重量': '机身重量',
    **AUDITED_EQUIVALENT_HEADER_ALIASES,
}


_PRICE_PATTERN = re.compile(r"¥?(\d{1,6}|\d{1,3},\d{3})(\.\d{1,2})?元?")
_RELEASE_DATE_PATTERN = re.compile(
    r"(?<!\d)((?:19|20)\d{2})(?:\s*[年\-/.][,，]?\s*(\d{1,2}))?(?:\s*[月\-/.][,，]?\s*(\d{1,2}))?"
)


def normalize_cnmo_price(value):
    if value is None:
        return ''
    text = unicodedata.normalize('NFKC', str(value)).strip()
    duplicate = re.fullmatch(r'(¥\d{1,6}(?:\.\d{1,2})?)\1', text)
    match = _PRICE_PATTERN.fullmatch(duplicate[1] if duplicate else text)
    return match[1].replace(',', '') + (match[2] or '') if match else ''


_SKIP_PHONE_IDS_CACHE = None

def load_skip_phone_ids():
    """从 scripts/data/skip_phones.json 加载要跳过的手机型号ID列表"""
    global _SKIP_PHONE_IDS_CACHE
    if _SKIP_PHONE_IDS_CACHE is not None:
        return _SKIP_PHONE_IDS_CACHE
    skip_file = os.path.join(DIR, "data", "skip_phones.json")
    if not os.path.isfile(skip_file):
        _SKIP_PHONE_IDS_CACHE = set()
        return _SKIP_PHONE_IDS_CACHE
    try:
        with open(skip_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        ids = data.get("skip_phone_ids", [])
        _SKIP_PHONE_IDS_CACHE = {str(x).strip() for x in ids if str(x).strip()}
    except (json.JSONDecodeError, IOError):
        _SKIP_PHONE_IDS_CACHE = set()
    return _SKIP_PHONE_IDS_CACHE

def beijing_today():
    return datetime.now(timezone(timedelta(hours=8))).date()


def first_publish_month(today=None):
    now = today or beijing_today()
    year, month = divmod(now.year * 12 + now.month - 1 - 35, 12)
    return date(year, month + 1, 1)


def before_publish_window(row, today=None):
    start = first_publish_month(today)
    for key in ('上市时间', '国内发布时间', '发布时间', '发布日期', '上市日期'):
        match = _RELEASE_DATE_PATTERN.search(str(row.get(key) or ''))
        if match:
            return (int(match[1]), int(match[2] or 12)) < (start.year, start.month)
    return False


def is_future_release(row, today=None):
    today = today or beijing_today()
    for key in ['上市时间', '国内发布时间', '发布时间', '发布日期', '上市日期']:
        match = _RELEASE_DATE_PATTERN.search(str(row.get(key, '') or ''))
        if not match:
            continue
        year = int(match.group(1))
        month = int(match.group(2)) if match.group(2) else None
        day = int(match.group(3)) if match.group(3) else None
        if month is None:
            return year > today.year
        if day is None:
            return (year, month) > (today.year, today.month)
        try:
            return date(year, month, day) > today
        except ValueError:
            return False
    return False


MIN_PUBLISH_YEAR = first_publish_month().year

# 极冷门/山寨品牌：不在 Pages 保留（任何来源）
SHANZHAI_BRANDS = {
    "乐视", "金立", "水月雨", "Polestar", "蔚来", "Oukitel",
}


def _release_year(row):
    for key in ['上市时间', '国内发布时间', '发布时间', '发布日期', '上市日期']:
        match = _RELEASE_DATE_PATTERN.search(str(row.get(key, '') or ''))
        if match:
            return int(match.group(1))
    return None


def guard_publish_rows(rows, source=None, today=None):
    guarded = []
    skip_ids = load_skip_phone_ids()
    for row in rows:
        phone_id = str(row.get('手机ID') or row.get('id') or '').strip()
        if phone_id and phone_id in skip_ids:
            continue
        if is_future_release(row, today) or before_publish_window(row, today):
            continue
        brand_raw = ' '.join(str(x) for x in (
            row.get('品牌'), row.get('型号'), row.get('name')) if x).strip()
        brand_l = brand_raw.lower()
        if any(b.lower() in brand_l for b in SHANZHAI_BRANDS):
            continue
        # 空壳行门禁：无任何核心规格字段键 → ZOL 只抓到型号名没抓到详情页参数
        _core_spec_fields = ("处理器", "屏幕", "内存", "电池", "摄像头参数", "屏幕分辨率", "存储")
        _core_keys = sum(1 for f in _core_spec_fields if f in row)
        if _core_keys == 0:
            continue
        clean = dict(row)
        if source == 'CNMO':
            clean['价格'] = normalize_cnmo_price(clean.get('价格'))
        guarded.append(clean)
    return guarded

# 手机品牌别名映射（归一化到标准品牌名）
BRAND_ALIASES = {
    # vivo 系列
    '步步高': 'vivo',
    'vivo': 'vivo',
    # 红米/小米系列
    '红米': '红米',
    'redmi': '红米',
    '小米': '小米',
    'xiaomi': '小米',
    'poco': '小米',
    # OPPO 系
    'oppo': 'OPPO',
    'OPPO': 'OPPO',
    '一加': '一加',
    'oneplus': '一加',
    '真我': '真我',
    'realme': '真我',
    'iqoo': 'iQOO',
    'iQOO': 'iQOO',
    # 华为/荣耀
    '华为': '华为',
    'huawei': '华为',
    '荣耀': '荣耀',
    'honor': '荣耀',
    # 三星
    '三星': '三星',
    'samsung': '三星',
    # 苹果
    '苹果': '苹果',
    'apple': '苹果',
    'iphone': '苹果',
    'ipad': '苹果',
    # 其他
    '魅族': '魅族',
    'meizu': '魅族',
    '中兴': '中兴',
    'zte': '中兴',
    '努比亚': '努比亚',
    'nubia': '努比亚',
    '联想': '联想',
    'lenovo': '联想',
    '摩托罗拉': '摩托罗拉',
    'moto': '摩托罗拉',
    'motorola': '摩托罗拉',
    '索尼': '索尼',
    'sony': '索尼',
    'xperia': '索尼',
    '谷歌': '谷歌',
    'google': '谷歌',
    'pixel': '谷歌',
    '诺基亚': '诺基亚',
    'nokia': '诺基亚',
    'nothing': 'Nothing',
    '传音': '传音',
    'tecno': '传音',
    'itel': '传音',
    'infinix': '传音',
    '乐视': '乐视',
    'letv': '乐视',
    '金立': '金立',
    'gionee': '金立',
    '蔚来': '蔚来',
    'nio': '蔚来',
    '鼎桥': '鼎桥',
    'td tech': '鼎桥',
    '魅蓝': '魅蓝',
    '酷派': '酷派',
    'coolpad': '酷派',
    '海信': '海信',
    'hisense': '海信',
    'wiko': 'WIKO',
    '麦芒': '麦芒',
    '华硕': '华硕',
    'asus': '华硕',
    'rog': '华硕',
    '黑鲨': '黑鲨',
    'black shark': '黑鲨',
    'nzone': 'NZONE',
    'lg': 'LG',
}

CNMO_SINGLE_SOURCE_ALLOWED_BRANDS = {
    '苹果', '三星', '华为', '荣耀', 'OPPO', 'vivo', '小米', '红米', 'iQOO',
    '一加', '真我', '魅族', '中兴', '努比亚', '联想', '摩托罗拉',
    '乐视', '金立', '蔚来', '鼎桥', '魅蓝', '酷派', '海信', 'WIKO',
    '麦芒', '华硕', '黑鲨', 'NZONE', 'Hi nova', '天翼铂顿',
}

# 从型号名推导品牌的模式（按优先级排序，越具体越靠前）
BRAND_PATTERNS = [
    ('苹果', ['iphone', 'ipad', 'apple']),
    ('华为', ['huawei', '华为']),
    ('荣耀', ['honor', '荣耀']),
    ('小米', ['xiaomi', '小米', 'poco']),
    ('红米', ['redmi', '红米']),
    ('OPPO', ['oppo']),
    ('一加', ['oneplus', '一加']),
    ('真我', ['realme', '真我']),
    ('vivo', ['vivo']),
    ('iQOO', ['iqoo']),
    ('三星', ['samsung', '三星']),
    ('魅族', ['meizu', '魅族']),
    ('中兴', ['zte', '中兴']),
    ('努比亚', ['nubia', '努比亚']),
    ('联想', ['lenovo', '联想']),
    ('摩托罗拉', ['moto', 'motorola', '摩托罗拉']),
    ('索尼', ['sony', '索尼', 'xperia']),
    ('谷歌', ['google', 'pixel']),
    ('诺基亚', ['nokia', '诺基亚']),
    ('Nothing', ['nothing']),
    ('传音', ['tecno', 'itel', 'infinix']),
    ('乐视', ['乐视', 'letv']),
    ('金立', ['金立', 'gionee']),
    ('蔚来', ['蔚来', 'nio phone']),
    ('鼎桥', ['鼎桥', 'td tech']),
    ('魅蓝', ['魅蓝']),
    ('酷派', ['酷派', 'coolpad', 'cool ']),
    ('海信', ['海信', 'hisense']),
    ('WIKO', ['wiko', 'hi 畅享', 'hi畅享']),
    ('麦芒', ['麦芒']),
    ('Hi nova', ['hi nova', 'hinova']),
    ('天翼铂顿', ['天翼铂顿']),
    ('华硕', ['华硕', 'asus', 'rog', 'rog游戏手机', 'rog game']),
    ('黑鲨', ['黑鲨', 'black shark']),
    ('NZONE', ['nzone']),
    ('AGM', ['agm']),
    ('康佳', ['康佳', 'konka']),
    ('酷比', ['酷比', 'koobee']),
    ('TCL', ['tcl']),
    ('多亲', ['多亲', 'qin']),
    ('LG', ['lg ']),
]

def normalize_brand(brand: str) -> str:
    """将品牌名归一化为标准名称"""
    if not brand:
        return ''
    # 先尝试直接映射
    brand_stripped = unicodedata.normalize('NFKC', str(brand)).strip()
    if brand_stripped in BRAND_ALIASES:
        return BRAND_ALIASES[brand_stripped]
    # 再尝试小写匹配
    brand_lower = brand_stripped.lower()
    if brand_lower in BRAND_ALIASES:
        return BRAND_ALIASES[brand_lower]
    # 最后用模式匹配兜底
    return derive_brand_from_name(brand_stripped)

def derive_brand_from_name(name):
    """从手机型号名称推导品牌"""
    if not name:
        return ''
    name_lower = unicodedata.normalize('NFKC', str(name)).casefold()
    if 'iqoo' in name_lower:
        return 'iQOO'
    if 'redmi' in name_lower or '红米' in name_lower:
        return '红米'
    for brand_name, patterns in BRAND_PATTERNS:
        for pat in patterns:
            if pat in name_lower:
                return brand_name
    return ''

def is_cnmo_single_source_in_publish_scope(row):
    brand = normalize_brand(row.get('品牌') or derive_brand_from_name(row.get('型号', '')))
    return brand in CNMO_SINGLE_SOURCE_ALLOWED_BRANDS


def parse_numbers(value):
    if not value or value == '-':
        return []
    return [float(n) for n in re.findall(r'\d+(?:\.\d+)?', str(value))]

def has_positive_value(value):
    if value is None:
        return False
    text = str(value).strip()
    if not text or text == '-':
        return False
    negative_values = {'无', '不支持', '否', '没有', '未配备', '不提供', '0', '0.0'}
    return text not in negative_values

def clean_value(value):
    if value is None:
        return value
    text = str(value)
    text = text.replace('纠错', '')
    text = re.sub(r'\s+', ' ', text).strip()
    return text if text else '-'


def clean_spec_value(field, value):
    text = clean_value(value)
    if field not in ('内存', '存储') or text == '-':
        return text
    if field == '内存':
        text = re.sub(r'游戏运行(?:流畅|良好|一般)', '', text)
    else:
        text = re.sub(r'(?:约)?\d+(?:\.\d+)?\s*万?\s*张照片', '', text)
        text = re.sub(r'(?:约)?\d+(?:\.\d+)?\s*万?\s*首歌曲', '', text)
        text = text.replace('无扩展卡功能', '不支持容量扩展')
    text = re.sub(r'[（(]\s*[、,，/|•>；;]*\s*[）)]', '', text)
    text = re.sub(r'\s*[、,，/|•>；;]+\s*', '|', text).strip(' |')
    return text if text else '-'

def is_missing(value):
    if value is None:
        return True
    return str(value).strip() in ('', '-')


def extract_core_keywords(text: str) -> set:
    """提取核心关键词：型号、频率、容量、尺寸、版本号等"""
    if not text:
        return set()
    text = str(text)
    keywords = set()

    # 提取型号/版本号（字母数字组合，如 SM8650, 天玑9400, 骁龙8Gen3, IMX882 等）
    model_patterns = [
        r'[A-Z]{2,}\d+[A-Z]*',  # SM8650, IMX882, LPDDR5X 等
        r'[A-Za-z]+[- ]?\d+[A-Za-z]*',  # 骁龙8Gen3, 天玑9400+, IMX882 等
        r'\d+\.?\d*[GM]Hz',  # 3.0GHz, 2.8GHz 等
        r'\d+[GM]B',  # 256GB, 12GB, 5000mAh 等
        r'\d+\.?\d*\s*(?:英寸|寸|mm|ppi|nits|Hz)',  # 6.7英寸, 120Hz, 4500nits 等
        r'\d+\.?\d*[x×]\d+',  # 2800x1260, 2750×1260 等分辨率
        r'[A-Z]{2,}\d+',  # UFS4.1, LPDDR5X 等
    ]
    for pat in model_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            keywords.add(m.group().upper().replace(' ', '').replace('×', 'X'))

    # 提取中文处理器型号（关键新增）
    cn_processor_patterns = [
        r'(骁龙|天玑|麒麟|Exynos|Tensor|A系列)\s*\d+\w*',
        r'(联发科|高通|三星|苹果)\s*[\w\s\+\-]*\d+\w*',
        r'(天玑|骁龙|麒麟)\s*\d+\s*[\w\+\-]*',
    ]
    for pat in cn_processor_patterns:
        for m in re.finditer(pat, text):
            keywords.add(m.group().replace(' ', ''))

    # 提取关键中文词汇（处理器系列、屏幕材质、系统版本等）
    chinese_keywords = [
        '骁龙', '天玑', '麒麟', 'Exynos', 'Tensor', 'A系列',
        'AMOLED', 'OLED', 'LCD', 'LTPO', 'E5', 'E6', 'E7',
        'OriginOS', 'HyperOS', 'MIUI', 'ColorOS', 'MagicOS', 'OneUI',
        'UFS', 'LPDDR', 'DDR',
        'IMX', 'HP', 'LYT', 'JN', 'OV', 'S5K',
        '潜望', '超广角', '长焦', '微距', '主摄', '前置',
        '快充', '无线充', '反向充',
        'IP68', 'IP69', '防水', '防尘',
        '超声波', '光学', '短焦', '指纹',
        '5G', 'WiFi', '蓝牙', 'NFC', '红外',
        '双卡', '单卡', 'eSIM',
    ]
    for kw in chinese_keywords:
        if kw in text:
            keywords.add(kw)

    return keywords


def keyword_overlap_score(a: str, b: str) -> float:
    """计算两个文本的核心关键词重叠度（0-1）"""
    ka = extract_core_keywords(a)
    kb = extract_core_keywords(b)
    if not ka and not kb:
        return 1.0
    if not ka or not kb:
        return 0.0
    intersection = ka & kb
    union = ka | kb
    return len(intersection) / len(union)


def length_ratio(a: str, b: str) -> float:
    """计算长度比（较短/较长），用于判断是否为详细程度差异"""
    la = len(str(a).strip())
    lb = len(str(b).strip())
    if la == 0 and lb == 0:
        return 1.0
    if la == 0 or lb == 0:
        return 0.0
    return min(la, lb) / max(la, lb)


def semantic_value_equal(a, b):
    """判断两个属性值语义是否相同（文本不完全一致但意思一样也算一致）。

    核心逻辑：
    1. 完全相等 -> True
    2. 去除空白/修饰词/HTML后缀后相等 -> True
    3. 核心关键词重叠度 ≥ 0.7 且 长度比 ≥ 0.3 -> True（视为描述详略差异）
    4. 否则 -> False（视为真实差异）
    """
    if a == b:
        return True
    if a is None or b is None:
        return False

    a_str = str(a)
    b_str = str(b)

    # 基础清理
    a_clean = re.sub(r'\s+', '', a_str)
    b_clean = re.sub(r'\s+', '', b_str)
    if a_clean == b_clean:
        return True

    # 去掉 ZOL 常见的 HTML 括号链接后缀 (如 "5G>" → "5G")
    a_clean = re.sub(r'>.*$', '', a_clean)
    b_clean = re.sub(r'>.*$', '', b_clean)
    if a_clean == b_clean:
        return True

    # 去掉常见修饰前缀
    modifiers = ['支持', '内置', '配备', '搭载', '采用', '具备', '拥有']
    for m in modifiers:
        a_stripped = re.sub(r'^' + m, '', a_clean)
        b_stripped = re.sub(r'^' + m, '', b_clean)
        if a_stripped == b_clean or a_clean == b_stripped or a_stripped == b_stripped:
            return True

    # 关键新增：基于核心关键词重叠度 + 长度比 判断是否为"描述详略差异"
    # 核心关键词重叠度高（≥0.7）且长度比不太悬殊（≥0.3）-> 视为语义一致
    overlap = keyword_overlap_score(a_str, b_str)
    ratio = length_ratio(a_str, b_str)

    if overlap >= 0.7 and ratio >= 0.3:
        return True

    # 特殊处理：存储字段（ZOL 单一配置 vs PConline 多配置列表）
    # 如 "256GB" vs "256GB,512GB" -> 取交集非空即一致
    storage_a = set(re.findall(r'\d+GB', a_str, re.IGNORECASE))
    storage_b = set(re.findall(r'\d+GB', b_str, re.IGNORECASE))
    if storage_a and storage_b and storage_a & storage_b:
        return True

    # 特殊处理：内存字段
    mem_a = set(re.findall(r'\d+GB', a_str, re.IGNORECASE))
    mem_b = set(re.findall(r'\d+GB', b_str, re.IGNORECASE))
    if mem_a and mem_b and mem_a & mem_b:
        return True

    # 特殊处理：操作系统（提取系统名+版本号比较）
    os_patterns = r'(OriginOS|Android|ColorOS|MagicOS|MIUI|HyperOS|OneUI|iOS|HarmonyOS|Flyme)\s*(\d+(?:\.\d+)?)?'
    os_a = re.search(os_patterns, a_str)
    os_b = re.search(os_patterns, b_str)
    if os_a and os_b:
        base_a = os_a.group(1)
        base_b = os_b.group(1)
        ver_a = os_a.group(2) or ''
        ver_b = os_b.group(2) or ''
        if base_a == base_b and (not ver_a or not ver_b or ver_a == ver_b):
            return True
        # 特殊：一个只有系统名，另一个有系统名+Android版本，如 "MagicOS 10" vs "Android 16,MagicOS 10"
        if base_a == base_b or base_a in b_str or base_b in a_str:
            return True

    # 特殊处理：处理器 - 提取核心型号比较
    # 如 "联发科 天玑 8550 SUPER" vs "联发科(MTK)•...|1超大核+3大核+4中核（最高频率3.4GHz）"
    proc_patterns = [
        r'(骁龙\s*8\s*Elite|骁龙\s*8\s*Gen\d+|天玑\s*\d+\w*|麒麟\s*\d+\w*|骁龙|天玑|麒麟|Exynos|Tensor|A系列|Apple\s*A\d+)',
        r'(联发科|高通|三星|苹果)\s*[\w\s\+\-]*\d+\w*',
    ]
    for pat in proc_patterns:
        proc_a = re.findall(pat, a_str, re.IGNORECASE)
        proc_b = re.findall(pat, b_str, re.IGNORECASE)
        if proc_a and proc_b:
            # 简化：取第一个匹配
            first_a = proc_a[0] if isinstance(proc_a[0], str) else ''.join(proc_a[0]).replace(' ', '')
            first_b = proc_b[0] if isinstance(proc_b[0], str) else ''.join(proc_b[0]).replace(' ', '')
            # 检查核心型号是否包含（处理 Elite/Pro/Ultra 等后缀变体）
            core_a = re.sub(r'\s*(Elite|Pro|Ultra|Plus|Super|MAX)\s*$', '', first_a, flags=re.IGNORECASE)
            core_b = re.sub(r'\s*(Elite|Pro|Ultra|Plus|Super|MAX)\s*$', '', first_b, flags=re.IGNORECASE)
            if core_a in core_b or core_b in core_a or core_a == core_b:
                return True

    # 特殊处理：价格（数值相等即一致，忽略小数点格式）
    price_a = re.search(r'[\d,]+\.?\d*', a_str.replace('￥', '').replace('¥', '').replace(',', ''))
    price_b = re.search(r'[\d,]+\.?\d*', b_str.replace('￥', '').replace('¥', '').replace(',', ''))
    if price_a and price_b:
        try:
            if abs(float(price_a.group()) - float(price_b.group())) < 0.01:
                return True
        except:
            pass

    # 特殊处理：上市时间（年月日一致即一致）
    date_a = re.search(r'(\d{4})[年\-,.\s]*(\d{1,2})[月\-,.\s]*(\d{1,2})?', a_str)
    date_b = re.search(r'(\d{4})[年\-,.\s]*(\d{1,2})[月\-,.\s]*(\d{1,2})?', b_str)
    if date_a and date_b:
        if date_a.group(1) == date_b.group(1) and date_a.group(2) == date_b.group(2):
            return True

    # 特殊处理：屏幕字段 - 核心参数一致即可
    screen_keywords_a = set(re.findall(r'(AMOLED|OLED|LCD|LTPO|E[567]|120Hz|144Hz|60Hz|LTPO|HDR|P3|杜比|nits|英寸|分辨率|\d+x\d+)', a_str, re.IGNORECASE))
    screen_keywords_b = set(re.findall(r'(AMOLED|OLED|LCD|LTPO|E[567]|120Hz|144Hz|60Hz|LTPO|HDR|P3|杜比|nits|英寸|分辨率|\d+x\d+)', b_str, re.IGNORECASE))
    if screen_keywords_a and screen_keywords_b:
        scr_overlap = len(screen_keywords_a & screen_keywords_b) / len(screen_keywords_a | screen_keywords_b)
        if scr_overlap >= 0.5:
            return True

    # 特殊处理：电池/充电字段
    battery_keywords_a = set(re.findall(r'(\d+mAh|快充|无线充|反向充|有线充|PD|QC|SuperVOOC|FlashCharge|WarpCharge)', a_str, re.IGNORECASE))
    battery_keywords_b = set(re.findall(r'(\d+mAh|快充|无线充|反向充|有线充|PD|QC|SuperVOOC|FlashCharge|WarpCharge)', b_str, re.IGNORECASE))
    if battery_keywords_a and battery_keywords_b:
        bat_overlap = len(battery_keywords_a & battery_keywords_b) / len(battery_keywords_a | battery_keywords_b)
        if bat_overlap >= 0.5:
            return True

    # 特殊处理：蓝牙版本
    bt_a = re.search(r'蓝牙\s*(\d+\.?\d*)', a_str, re.IGNORECASE)
    bt_b = re.search(r'蓝牙\s*(\d+\.?\d*)', b_str, re.IGNORECASE)
    if bt_a and bt_b and bt_a.group(1) == bt_b.group(1):
        return True

    # 特殊处理：蓝牙字段 - ZOL 列出编解码器，PConline 只说"支持蓝牙"，核心都支持蓝牙即一致
    if '蓝牙' in a_str and '蓝牙' in b_str:
        # 如果一方只有"支持蓝牙"而另一方列出编解码器，视为一致
        if ('支持蓝牙' in a_str or '支持蓝牙' in b_str) and not ('SBC' in a_str and 'SBC' not in b_str):
            return True

    # 特殊处理：SIM卡类型
    sim_a = re.search(r'(nano|micro|eSIM|双卡|单卡)', a_str, re.IGNORECASE)
    sim_b = re.search(r'(nano|micro|eSIM|双卡|单卡)', b_str, re.IGNORECASE)
    if sim_a and sim_b and sim_a.group(1).lower() == sim_b.group(1).lower():
        return True

    # 特殊处理：机身重量/尺寸（数值相等即一致）
    dim_a = re.search(r'(\d+\.?\d*)\s*(g|mm)', a_str)
    dim_b = re.search(r'(\d+\.?\d*)\s*(g|mm)', b_str)
    if dim_a and dim_b and dim_a.group(2) == dim_b.group(2):
        try:
            if abs(float(dim_a.group(1)) - float(dim_b.group(1))) < 1:
                return True
        except:
            pass

    # 特殊处理：闪光灯 - ZOL 详细类型，PConline 只说 LED 闪光灯，核心都有闪光灯即一致
    if '闪光灯' in a_str and '闪光灯' in b_str:
        if ('LED闪光灯' in a_str and 'LED' in b_str) or ('LED闪光灯' in b_str and 'LED' in a_str):
            return True
        # 都包含"闪光灯"关键词，视为一致
        return True

    # 特殊处理：电池 - 核心容量一致即可，忽略品牌名称
    bat_cap_a = set(re.findall(r'(\d+mAh)', a_str, re.IGNORECASE))
    bat_cap_b = set(re.findall(r'(\d+mAh)', b_str, re.IGNORECASE))
    if bat_cap_a and bat_cap_b and bat_cap_a & bat_cap_b:
        return True

    return False


def reading_tokens(value):
    text = unicodedata.normalize('NFKC', str(value)).casefold().replace('n/a', 'na')
    return [token.strip(' \r\n\t>') for token in re.split(r'[|,;、/]', text)]


def is_validation_missing(value):
    return value is None or all(token in VALIDATION_MISSING_VALUES for token in reading_tokens(value))


def missing_reading(field, value):
    if (field == 'NFC' or field in CHARGING_FIELDS) and '无' in reading_tokens(value):
        return False
    return is_validation_missing(value)


_RESIDUE_PATTERNS = (
    # PConline 名词解释气泡残留：•多点触摸是什么•查看所有多点触摸iQOO
    (re.compile(r'•[^•|;；]{1,24}是什么•查看所有[^•|;；]*'), ''),
    # ZOL 链接残留：更多骁龙 8 Elite Gen5手机>，手机性能排行>| / 手机>
    (re.compile(r'更多[^>|;；]{1,30}手机>'), ''),
    (re.compile(r'手机性能排行>'), ''),
    (re.compile(r'(?:，|,)?[^>|;；]{0,12}排行>'), ''),
    (re.compile(r'手机>'), ''),
    # 残留的 >| 分隔符清理
    (re.compile(r'>\s*[|｜]'), '|'),
    # 逗号+管道粘连（更多XX手机> 清理后留下）
    (re.compile(r'[，,、]\s*[|｜]'), '|'),
)


def _strip_residue(text: str) -> str:
    """清理源站页面解析残留（名词解释气泡/链接尾巴），使比对值更干净。"""
    for pattern, repl in _RESIDUE_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _camera_pixels(text: str) -> set:
    """提取摄像头像素规格集合。

    - 支持 CNMO 的 "X+X+X万像素" 多摄列表（5000+800万像素 → {5000, 800}）；
    - 支持 "X亿像素"（2亿像素 → 20000 万像素）；
    - 单个 "X万像素" 直接收录。
    """
    normalized = re.sub(
        r'(\d+(?:\.\d+)?)\s*亿\s*像素',
        lambda m: f"{int(float(m.group(1)) * 10000)}万像素",
        str(text),
    )
    pixels: set = set()
    for match in re.finditer(r'([\d+＋]+)\s*万像素', normalized):
        for part in re.split(r'[+＋]', match.group(1)):
            if part.isdigit():
                pixels.add(part)
    return pixels


def _screen_materials(text: str) -> set:
    """提取屏幕材质集合，并归一化包含关系：
    AMOLED 是 OLED 的一种（PCL 标 AMOLED vs CNMO 标 OLED 是同一屏幕），
    IPS 是 LCD 的一种（PCL 标 LCD vs CNMO 标 IPS 是同一屏幕）。
    归一化仅用于材质交集判定，不改变原始值。
    """
    mats = set(re.findall(r'AMOLED|OLED|LCD|IPS', text))
    if 'AMOLED' in mats:
        mats.add('OLED')
    if 'IPS' in mats:
        mats.add('LCD')
    return mats


def _screen_color_depth(text: str):
    """提取屏幕色深并归一化为"万色"（10.7亿色 → 107000 万色、1670万色 → 1670），
    无色深信息返回 None。用于防误归并：双方都标了不同色深（10.7亿色 vs 1600万色）
    是真实冲突，不得折叠。
    """
    match = re.search(r'(\d+(?:\.\d+)?)\s*(亿|万)\s*色', text)
    if not match:
        return None
    value = float(match.group(1))
    return value * 10000 if match.group(2) == '亿' else value


def normalize_validation_value(field, value):
    text = unicodedata.normalize('NFKC', str(value)).strip().casefold()
    text = _strip_residue(text)
    text = text.replace('纠错', '')
    if field == '上市时间':
        match = re.search(r'((?:19|20)\d{2})\D*(\d{1,2})?\D*(\d{1,2})?', text)
        if match:
            return tuple(int(part) if part else 0 for part in match.groups())
    return re.sub(r'\s+', '', text)


def _calendar_parts(value):
    match = re.fullmatch(
        r'((?:19|20)\d{2})(?:(?:年,?|[-/.])(\d{1,2})(?:(?:月|[-/.])(\d{1,2})日?|月)?|年)?',
        re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value))),
    )
    if match:
        parts = tuple(int(s) for s in match.groups() if s is not None)
        try:
            date(*parts, *([1] * (3 - len(parts))))
            return parts
        except ValueError:
            return None
    return None


def typed_status(field, left, right):
    if field == '处理器':
        return processor_status(left, right)
    if field in ('屏幕', '屏幕刷新率', '屏幕材质', '屏幕分辨率'):
        return screen_status(left, right)
    if field == '摄像头参数':
        return camera_status(left, right)
    if field in ('前置视频', '后置视频'):
        return video_status(left, right)
    if field == 'NFC' or field in CHARGING_FIELDS:
        def support(value):
            text = unicodedata.normalize('NFKC', str(value)).strip(' \r\n\t>')
            if re.search(r'不支持|未配备|不具备|没有|^(无|否|×)$', text):
                return False
            if re.search(r'支持|^(是|有|√|●)$|[1-9]\d*\s*[wW瓦]', text):
                return True
            return None
        observations = [{support(part) for part in reading_tokens(v)} - {None} for v in (left, right)]
        if any(len(items) > 1 for items in observations):
            return '待核'
        signals = tuple(next(iter(items), None) for items in observations)
        if None not in signals:
            if signals[0] != signals[1]:
                return '冲突'
            if field == 'NFC' or not signals[0]:
                return '一致'
            powers = [set(re.findall(r'(\d+(?:\.\d+)?)\s*[Ww瓦]', str(v))) for v in (left, right)]
            if bool(powers[0]) != bool(powers[1]):
                return '互补'
            if not any(powers):
                return '一致'
    if field in ('机身重量', '机身厚度'):
        pattern = r'(\d+(?:\.\d+)?)\s*' + ('(?:克|g)' if field == '机身重量' else '(?:毫米|mm)')
        a, b = ({float(n) for n in re.findall(pattern, str(v), re.I)} for v in (left, right))
        if a and b:
            if not a & b:
                return '冲突'
            return '一致' if a == b and len(a) == 1 else '待核'
        if a or b:
            return '互补'
    if field == '上市时间':
        dates = [{_calendar_parts(part) for part in str(v).split('|')} for v in (left, right)]
        if any(None in group for group in dates):
            return '待核'
        matches = {all(x == y for x, y in zip(a, b)) for a in dates[0] for b in dates[1]}
        if matches == {False}:
            return '冲突'
        return '一致' if matches == {True} or dates[0] == dates[1] else '待核'
    if field in ('电池', '电池典型容量', '电池额定容量', '电池最小容量'):
        readings = [set(re.findall(r'(\d+)\s*mAh', str(v), re.I)) for v in (left, right)]
        if all(readings):
            if not readings[0].intersection(readings[1]):
                return '冲突'
            return '一致' if readings[0] == readings[1] and len(readings[0]) == 1 else '待核'
        if any(readings):
            return '互补'
        return '互补'
    return None


def validation_value_equal(field, left, right):
    if field in ('处理器', '屏幕', '屏幕刷新率', '屏幕材质', '屏幕分辨率', '上市时间'):
        decision = typed_status(field, left, right)
        if decision in ('冲突', '一致'):
            return decision == '一致'
    if normalize_validation_value(field, left) == normalize_validation_value(field, right):
        return True
    if field.endswith('充电') or field in ('NFC', '内存类型', '存储类型', '电池额定容量', '电池典型容量'):
        if field.endswith('充电'):
            if any(re.search(r'不支持|没有|未配备', str(v)) for v in (left, right)):
                return False
            power = [set(re.findall(r'(\d+(?:\.\d+)?)\s*[Ww瓦]', str(v))) for v in (left, right)]
            return bool(power[0] and power[0] == power[1])
        return False
    if field == '屏幕':
        hz = [set(re.findall(r'(\d+)\s*hz', str(v), re.I)) for v in (left, right)]
        if hz[0] and hz[1] and hz[0].isdisjoint(hz[1]):
            return False
    if field == '上市时间':
        a = normalize_validation_value(field, left)
        b = normalize_validation_value(field, right)
        if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == 3 and len(b) == 3:
            # 一方只到年月（日=0）而另一方精确到日：年月一致即粒度差，非冲突
            if a[0] == b[0] and a[1] == b[1] and (a[2] == 0 or b[2] == 0):
                return True
    return _semantic_fallback_equal(field, left, right)


def _semantic_fallback_equal(field, left, right):
    """字段定向的保守语义回退：仅处理实测误报的格式差异模式，不做通用文本相似判断。

    实测误报样例：
      存储: ZOL="256GB|UFS 3.1|不支持容量扩展" vs CNMO="256GB"
      电池: ZOL="5000mAh大电池|不可拆卸式电池" vs CNMO="锂聚合物电池,5000mAh|不支持"
      内存: PCL="12GB|16GB" vs CNMO="16GB|LPDDR5x"
      处理器: ZOL="骁龙 8 Elite Gen5|2×Prime..." vs CNMO="高通骁龙8 Elite Gen5|3nm..."
      屏幕: ZOL="6.8英寸|OLED|120Hz" vs CNMO="6.8英寸OLED"
    规则：同单位数值集合存在交集视为一致（256GB vs 256GB|512GB），
    无交集（5000mAh vs 4500mAh、6.8英寸 vs 6.5英寸、8GB vs 12GB）视为真实差异。
    """
    if left is None or right is None:
        return False
    a_str = str(left)
    b_str = str(right)

    # 存储/内存：容量集合交集
    cap_a = set(re.findall(r'\d+\s*[GT]B', a_str, re.IGNORECASE))
    cap_b = set(re.findall(r'\d+\s*[GT]B', b_str, re.IGNORECASE))
    if cap_a and cap_b and cap_a & cap_b:
        return True
    # 存储：一侧无任何容量数字（如仅"不支持容量扩展"）另一侧有容量 → 信息缺失非冲突
    if field == '存储' and bool(cap_a) != bool(cap_b):
        return True
    # 内存：一侧以缺失占位符 -- 开头且无容量、另一侧带容量或 LPDDR 类型 → 信息缺失非冲突。
    # 注意：型号级 base 只写内存类型（如 LPDDR5X Ultra）而变体带具体容量（12GB）时
    # 保持差异（既有防线：归并不折叠"型号级类型 vs 具体容量"冲突）。
    if field == '内存':
        lpddr_a = {m.casefold() for m in re.findall(r'LPDDR\d*X?', a_str, re.IGNORECASE)}
        lpddr_b = {m.casefold() for m in re.findall(r'LPDDR\d*X?', b_str, re.IGNORECASE)}
        if re.match(r'^\s*--', a_str) and (cap_b or lpddr_b):
            return True
        if re.match(r'^\s*--', b_str) and (cap_a or lpddr_a):
            return True

    # 电池：容量交集
    bat_a = set(re.findall(r'\d+\s*mAh', a_str, re.IGNORECASE))
    bat_b = set(re.findall(r'\d+\s*mAh', b_str, re.IGNORECASE))
    if bat_a and bat_b and bat_a & bat_b:
        return True
    # 电池容量差 ≤1%：同一电池的标注差异（7025 vs 7050、3692 vs 3693 mAh——
    # 源站取整/四舍五入差异），差值更大（5630 vs 5360 ≈4.8%）是真实差异。
    if bat_a and bat_b:
        num_a = [float(n) for n in re.findall(r'(\d+)\s*mAh', a_str, re.IGNORECASE)]
        num_b = [float(n) for n in re.findall(r'(\d+)\s*mAh', b_str, re.IGNORECASE)]
        if num_a and num_b:
            for na in num_a:
                for nb in num_b:
                    if na != nb and abs(na - nb) / max(na, nb) <= 0.01:
                        return True
    # 一方无容量信息（如仅"不可拆卸式电池"）另一方有：信息缺失非冲突；
    # 但可拆卸性互斥（可拆卸 vs 不可拆卸）仍是真实差异
    if bool(bat_a) != bool(bat_b):
        def _removable(text: str) -> bool:
            return '可拆卸' in text and '不可拆卸' not in text

        if _removable(a_str) != _removable(b_str):
            return False
        return True
    # 双方都无容量数字（如 "不可拆卸式电池" vs "锂聚合物电池"）：均为电池类型
    # 描述，无容量可比；可拆卸性互斥仍是真实差异。
    if field == '电池' and not bat_a and not bat_b:
        def _removable(text: str) -> bool:
            return '可拆卸' in text and '不可拆卸' not in text

        if _removable(a_str) != _removable(b_str):
            return False
        return True

    # 屏幕：尺寸交集
    size_a = set(re.findall(r'\d+(?:\.\d+)?\s*英寸', a_str))
    size_b = set(re.findall(r'\d+(?:\.\d+)?\s*英寸', b_str))
    if size_a and size_b and size_a & size_b:
        # 防误归并：双方都标了不同材质（OLED vs LCD、AMOLED vs TFT）→ 不同屏幕，
        # 即使尺寸相同也保留差异；仅一方有材质（信息缺失）或材质交集非空 → 一致。
        mat_a = _screen_materials(a_str)
        mat_b = _screen_materials(b_str)
        if mat_a and mat_b and not (mat_a & mat_b):
            return False
        return True

    # 摄像头参数：主摄像素集合交集非空即一致。
    # 同型号两源对摄像头的描述粒度不同（PConline 传感器描述"5000万像素,超广角摄像头"
    # vs CNMO 像素列表"5000+5000+5000万像素"），只要像素集合有交集即视为格式差异；
    # 无交集（如 200万 vs 5000+800万）是真实冲突，不得折叠。
    if field == '摄像头参数':
        cam_a = _camera_pixels(a_str)
        cam_b = _camera_pixels(b_str)
        if cam_a and cam_b and cam_a & cam_b:
            return True
        # 一侧无任何像素数字（如 PCL 仅"红外感应,陀螺仪"传感器列表或"距离感应"），
        # 另一侧有完整像素列表 → 信息缺失非冲突（该侧摄像头规格整体缺失）。
        # 防误归并：无像素侧若带数字（视频规格"8K/1080P"等）则保留差异；
        # 双方都有像素但无交集（500万 vs 5000+800万）保留差异。
        if bool(cam_a) != bool(cam_b):
            no_pixel_text = a_str if not cam_a else b_str
            if not re.search(r'\d', no_pixel_text):
                return True

    # 屏幕：一侧无尺寸无刷新率（仅材质/描述）另一侧有规格，且材质（AMOLED/OLED/LCD/IPS）
    # 交集非空 → 信息缺失非冲突（材质一致即同屏幕）。
    # 防误归并：双方都有尺寸时由上方尺寸交集分支判定（不同尺寸仍差异）；材质无交集→差异。
    if field == '屏幕':
        size_a = set(re.findall(r'\d+(?:\.\d+)?\s*英寸', a_str))
        size_b = set(re.findall(r'\d+(?:\.\d+)?\s*英寸', b_str))
        mat_a = _screen_materials(a_str)
        mat_b = _screen_materials(b_str)
        # 一侧屏幕值以缺失占位符（--）开头且无尺寸无材质（如 CNMO "--|10.7亿色数"），
        # 另一侧有屏幕规格 → 信息缺失非冲突（该源屏幕字段整体缺失，非真实冲突）。
        for value, has_size, mat in ((a_str, bool(size_a), mat_a), (b_str, bool(size_b), mat_b)):
            if not has_size and not mat and re.match(r'^\s*--', value):
                other_has = bool(size_b if value == a_str else size_a) or bool(mat_b if value == a_str else mat_a)
                if other_has:
                    return True
        if bool(size_a) != bool(size_b):
            # 一侧有尺寸、另一侧无尺寸但材质交集非空 → 信息缺失非冲突。
            # 防误归并：两侧都标了不同刷新率（如 AMOLED 120Hz vs OLED 144Hz）或
            # 不同色深（10.7亿色 vs 1600万色）仍是真实冲突，不得折叠。
            hz_a_all = set(re.findall(r'\d+\s*Hz', a_str))
            hz_b_all = set(re.findall(r'\d+\s*Hz', b_str))
            hz_ok = (not hz_a_all) or (not hz_b_all) or (hz_a_all & hz_b_all)
            depth_a = _screen_color_depth(a_str)
            depth_b = _screen_color_depth(b_str)
            depth_ok = depth_a is None or depth_b is None or depth_a == depth_b
            if mat_a and mat_b and mat_a & mat_b and hz_ok and depth_ok:
                return True
            # 一侧有尺寸、另一侧无尺寸且无任何材质/色深/分辨率规格（纯形态描述如
            # "打孔屏,多点触摸"）→ 该侧不含可冲突的规格信息，信息缺失非冲突。
            # 防误归并：缺失侧刷新率与有尺寸侧冲突（如 144Hz vs 120Hz）、或缺失侧
            # 带材质（LCD vs POLED）、或带色深/分辨率数字（如 10.7亿色数 vs 1600万色）
            # 时仍保持差异，不折叠。
            no_size_text = a_str if not size_a else b_str
            size_text = b_str if not size_a else a_str
            no_size_mat = mat_a if not size_a else mat_b
            size_mat = mat_b if not size_a else mat_a
            if not re.search(r'(?:万色数|色数|像素|分辨率|PPI)', no_size_text):
                hz_no = set(re.findall(r'\d+\s*Hz', no_size_text))
                hz_size = set(re.findall(r'\d+\s*Hz', size_text))
                # 材质：任一侧无材质（信息缺失），或材质交集非空（AMOLED⊆OLED、
                # IPS⊆LCD）→ 无冲突；双方都带不同材质（LCD vs POLED）仍差异。
                mat_ok = (not no_size_mat) or (not size_mat) or bool(no_size_mat & size_mat)
                # 刷新率：任一侧未标刷新率（信息缺失），或刷新率交集非空 → 无冲突；
                # 双方都标了不同刷新率（144Hz vs 120Hz）仍差异。
                hz_ok = (not hz_no) or (not hz_size) or bool(hz_no & hz_size)
                depth_no = _screen_color_depth(no_size_text)
                depth_size = _screen_color_depth(size_text)
                depth_ok = depth_no is None or depth_size is None or depth_no == depth_size
                if mat_ok and hz_ok and depth_ok:
                    return True
        # 双方都无尺寸 + 一侧以缺失占位符（--）开头但带材质（如 CNMO
        # "--|柔性AMOLED|1670万色"）、另一侧有材质描述（如 PCL 折叠屏
        # "打孔屏,折叠屏,多点触摸|120Hz|AMOLED|..."）→ 该源屏幕尺寸整体缺失，
        # 材质交集非空即同一屏幕，信息缺失非冲突。
        # 防误归并：双方都无尺寸时，材质无交集（LCD vs OLED）、刷新率冲突
        # （120Hz vs 144Hz）、或色深不同（10.7亿色 vs 1600万色）仍保留差异。
        if not size_a and not size_b:
            a_dash = bool(re.match(r'^\s*--', a_str))
            b_dash = bool(re.match(r'^\s*--', b_str))
            if a_dash != b_dash and mat_a and mat_b and mat_a & mat_b:
                hz_a_all = set(re.findall(r'\d+\s*Hz', a_str))
                hz_b_all = set(re.findall(r'\d+\s*Hz', b_str))
                hz_ok = (not hz_a_all) or (not hz_b_all) or (hz_a_all & hz_b_all)
                depth_a = _screen_color_depth(a_str)
                depth_b = _screen_color_depth(b_str)
                depth_ok = depth_a is None or depth_b is None or depth_a == depth_b
                if hz_ok and depth_ok:
                    return True
        # 尺寸容差：两源标注的屏幕尺寸可能相差 0.05-0.1 英寸（四舍五入/取整差异，
        # 如 6.82 vs 6.83），同时刷新率一致 → 同一屏幕；容差上限 0.1 英寸（不同型号
        # 屏幕尺寸差通常 ≥0.2），刷新率交集是强确认信号。
        if size_a and size_b and not (size_a & size_b):
            nums = []
            for value in (a_str, b_str):
                match = re.search(r'(\d+(?:\.\d+)?)\s*英寸', value)
                if match:
                    nums.append(float(match.group(1)))
            hz_a = set(re.findall(r'\d+\s*Hz', a_str))
            hz_b = set(re.findall(r'\d+\s*Hz', b_str))
            if len(nums) == 2 and abs(nums[0] - nums[1]) <= 0.1 and hz_a & hz_b:
                return True
            # 尺寸差 ≤0.1 且 一方无刷新率、另一方有（信息缺失，如 PCL 不标刷新率）
            # 且材质交集（AMOLED/OLED/LCD/IPS）→ 同一屏幕。
            # 防误归并：双方都标了不同刷新率（144Hz vs 120Hz）、材质无交集、或双方
            # 色深不同（10.7亿色 vs 1600万色）时保留差异。
            if len(nums) == 2 and abs(nums[0] - nums[1]) <= 0.1:
                if bool(hz_a) != bool(hz_b):
                    mat_a = _screen_materials(a_str)
                    mat_b = _screen_materials(b_str)
                    depth_a = _screen_color_depth(a_str)
                    depth_b = _screen_color_depth(b_str)
                    depth_ok = depth_a is None or depth_b is None or depth_a == depth_b
                    if mat_a and mat_b and mat_a & mat_b and depth_ok:
                        return True

    # 上市时间：一方只有年份（"2026年"）另一方同年份带月份（"2026年03月"）→
    # 年粒度一致（源站标注粒度差异，如 PCL 上市时间只精确到年）。
    # 防误归并：双方都有月份信息时由上方日期粒度分支判定（不同月份仍差异）；年份不同→差异。
    if field == '上市时间':
        year_a = set(re.findall(r'(20\d{2})年', a_str))
        year_b = set(re.findall(r'(20\d{2})年', b_str))
        if year_a and year_b and year_a == year_b:
            month_a = re.search(r'20\d{2}年[,，]?\s*\d+月', a_str)
            month_b = re.search(r'20\d{2}年[,，]?\s*\d+月', b_str)
            if bool(month_a) != bool(month_b):
                return True
            # 月粒度：同年同月，一方无日（只有年月）另一方有日（PCL 精确到日 vs
            # CNMO 只有年月——同一上市月份，日粒度标注差异）；双方都有日但不同
            # （如 29 日 vs 30 日）保守保留差异。
            if month_a and month_b:
                mm_a = re.search(r'20\d{2}年[,，]?\s*(\d{1,2})月', a_str)
                mm_b = re.search(r'20\d{2}年[,，]?\s*(\d{1,2})月', b_str)
                if mm_a and mm_b and mm_a.group(1) == mm_b.group(1):
                    day_a = re.search(r'20\d{2}年[,，]?\s*\d{1,2}月\s*(\d{1,2})日', a_str)
                    day_b = re.search(r'20\d{2}年[,，]?\s*\d{1,2}月\s*(\d{1,2})日', b_str)
                    if bool(day_a) != bool(day_b):
                        return True

    # 处理器：核心型号提取 + 集合交集/包含。
    # 支持中英文苹果（苹果A16/Apple A16）、麒麟多型号列表（"麒麟9020B，麒麟9020A"）、
    # Helio、天玑/骁龙/Exynos/Tensor；`A1[0-9]` 只匹配苹果 A 系列（A10-A19），
    # 不会把 Cortex 核心代号（A725/A730/A55）误当成处理器型号。
    # 玄戒（小米玄戒O1）为小米自研处理器：一方带"小米"前缀、一方仅型号（玄戒O1）
    # 是同一颗芯片的品牌前缀差，纳入型号提取以归并；不同型号（玄戒O1 vs 玄戒O2）
    # 仍由包含判定保留差异。
    # 防误归并：两侧核心型号不同（天玑8400 vs 天玑8500、麒麟9010 vs 麒麟9020）保留差异。
    if field == '处理器':
        proc_patterns = [
            r'(?:苹果|Apple)\s*A\d+',
            r'A1[0-9]',
            r'骁龙\s*\d+\w*',
            r'天玑\s*\d+\w*',
            r'麒麟\s*\d+\w*',
            r'Exynos\s*\d+',
            r'Tensor\s*\w+',
            r'Helio\s*\w+',
            r'玄戒\s*\w*',
            # 紫光展锐/展锐/展讯 是同一家（Unisoc）的品牌别名：型号归一化到 T 系列，
            # 使 "紫光展锐T760" 与 "展讯T760"（CNMO 品牌词重复）判定为同一颗芯片。
            # 不同 T 型号（T8200 vs T820）仍由集合交集判定保留差异。
            r'(?:紫光展锐|展锐|展讯)\s*(T\d{3,4})',
        ]

        def _processor_models(text: str) -> set:
            models = set()
            for pat in proc_patterns:
                for match in re.finditer(pat, text, re.IGNORECASE):
                    group = match.groups()
                    selected = group[0] if group else match.group(0)
                    models.add(re.sub(r'\s+', '', selected).lower())
            return models

        models_a = _processor_models(a_str)
        models_b = _processor_models(b_str)
        if models_a and models_b:
            for ma in models_a:
                for mb in models_b:
                    if ma in mb or mb in ma or ma == mb:
                        # 展锐 T 系列型号（T8200 vs T820）数字前缀相同，子串包含
                        # 会误判为同一型号；T 型号之间只允许完全相等。
                        if re.fullmatch(r't\d{3,4}', ma) and re.fullmatch(r't\d{3,4}', mb) and ma != mb:
                            continue
                        return True

        # 一侧以缺失占位符 -- 开头（如 CNMO "--；核心数：--|Cortex-A55,A76" 处理器型号缺失），
        # 另一侧有处理器型号/品牌 → 该源处理器规格整体缺失，信息缺失非冲突（与内存/屏幕的
        # -- 占位符处理一致）。防误归并：缺失侧本身带型号（--|麒麟9000）或两侧都是占位符时
        # 保持差异；品牌级 vs 型号级互补由下方品牌分支判定。
        a_dash = bool(re.match(r'^\s*--', a_str))
        b_dash = bool(re.match(r'^\s*--', b_str))
        if a_dash != b_dash:
            missing_side = a_str if a_dash else b_str
            info_side = b_str if a_dash else a_str
            missing_model = re.search(
                r'(麒麟\s*\d+\w*|骁龙\s*\d+\w*|天玑\s*\d+\w*|Exynos\s*\d+|A1[0-9]|Tensor\s*\w+|Helio\s*\w+)',
                missing_side,
                re.IGNORECASE,
            )
            # 缺失侧若仍带品牌词（如 "--|联发科"、"高通骁龙"）则处理器信息并未整体
            # 缺失，与另一侧品牌不同（或品牌可冲突）时不得折叠，防误归并。
            missing_brand = re.search(
                r'(海思|联发科|高通|苹果|三星|谷歌|华为|小米|紫光展锐|展锐|骁龙|麒麟|天玑)',
                missing_side,
                re.IGNORECASE,
            )
            info_brand_model = re.search(
                r'(麒麟\s*\d+\w*|骁龙\s*\d+\w*|天玑\s*\d+\w*|Exynos\s*\d+|A1[0-9]|Tensor\s*\w+|Helio\s*\w+|海思|联发科|高通|苹果)',
                info_side,
                re.IGNORECASE,
            )
            if not missing_model and not missing_brand and info_brand_model:
                return True

        # 品牌级 vs 型号级（同 SPU 信息互补）：一方有具体型号（天玑8100-Max 等），
        # 另一方只有品牌（"联发科(MTK)|1×3.25GHz..."——PCL 处理器字段缺型号但带频率）——
        # 同一手机只有一颗处理器，品牌一致 + 一侧有型号 → 语义等价（信息互补非冲突）。
        # 防误归并：双方都有型号（走上方核心型号判定）、品牌不同、或双方都无型号时保持差异。
        brand_patterns = [r'(联发科|高通|海思|苹果|三星|谷歌|华为|小米|紫光展锐|展锐)']
        model_patterns = [
            r'(天玑\s*\d+\w*|骁龙\s*\d+\w*|麒麟\s*\d+\w*|Exynos\s*\d+|A1[0-9]|Tensor\s*\w*|Helio\s*\w*)',
        ]
        brand_a = re.search(brand_patterns[0], a_str)
        brand_b = re.search(brand_patterns[0], b_str)
        if brand_a and brand_b and brand_a.group(1) == brand_b.group(1):
            model_a = None
            model_b = None
            for pat in model_patterns:
                if model_a is None:
                    model_a = re.search(pat, a_str, re.IGNORECASE)
                if model_b is None:
                    model_b = re.search(pat, b_str, re.IGNORECASE)
            if bool(model_a) != bool(model_b):
                return True

    return False


def scoped_values(row):
    fields = {key: row[key] for key in VALIDATION_FIELDS if not is_validation_missing(row.get(key))}
    for key in DISPLAY_FIELDS:
        if not is_validation_missing(row.get(key)):
            fields['屏幕'] = merge_distinct_header_values(fields.get('屏幕'), row[key])
    if row.get('摄像头像素明细'):
        fields['摄像头参数'] = camera_evidence(row)
    fields.update(video_specs(row))
    for field, kind, pattern in (('内存', '内存类型', r'LPDDR\s*\d+[A-Z]*'),
                                 ('存储', '存储类型', r'UFS\s*\d+(?:\.\d+)?|eMMC\s*[\d.]*')):
        value = str(fields.get(field, ''))
        extra = [row.get(kind), row.get('闪存类型') if field == '存储' else None]
        types = re.findall(pattern, '|'.join([value, *(str(t) for t in extra if t)]), re.I)
        if types:
            fields[kind] = '|'.join(sorted({v.upper().replace(' ', '') for v in types}))
        elif not is_validation_missing(row.get(kind)):
            fields[kind] = row[kind]
        capacity_text = value
        if field == '内存':
            capacity_text = re.sub(r'[(（][^()（）]*(?:版本|套装|卫星|版)[^()（）]*[)）]', '', value)
            capacity_text = re.sub(r'(\d+\s*GB?)\s*\+\s*\d+\s*[GT]B', r'\1', capacity_text, flags=re.I)
            capacity_text = re.sub(r'\d+\s*TB\s*(?=[^|]*版)', '', capacity_text, flags=re.I)
        amounts = capacity_values(capacity_text)
        if amounts:
            fields[field] = '|'.join(f'{n}GB' for n in sorted(amounts))
        elif types or re.search(r'扩展|存储卡|micro.?sd', value, re.I):
            fields.pop(field, None)
    battery = unicodedata.normalize('NFKC', str(fields.get('电池', '')))
    battery = re.sub(r'\([^()]*双电(?:芯|池)[^()]*\)', '', battery) if re.search(
        r'\d+\s*mAh[^()]*\([^()]*双电(?:芯|池)', battery, re.I) else battery
    removable = re.search(r'不可拆卸|可拆卸', battery)
    if removable:
        fields['电池可拆卸性'] = removable[0]
    readings = re.findall(r'(?:(典型|额定|最小)(?:值|容量)?[:\s]*)?(\d+)\s*mAh(?:\s*\(\s*(典型|额定|最小)(?:值|容量)?\s*\))?', battery, re.I)
    if readings:
        fields.pop('电池')
        for before, value, after in readings:
            kind = before or after
            label = '电池额定容量' if kind == '额定' else '电池典型容量' if kind == '典型' else '电池最小容量' if kind else '电池'
            fields[label] = merge_distinct_header_values(fields.get(label), value + 'mAh')
    for field in EXTRA_FIELDS:
        if not missing_reading(field, row.get(field)):
            fields[field] = merge_distinct_header_values(fields.get(field), str(row[field]))
    for field in CHARGING_FIELDS:
        if missing_reading(field, row.get(field)):
            continue
        for part in re.split(r'[,，;；|/、]', str(row[field])):
            if not part.strip():
                continue
            label = field
            if re.search(r'OTG', part, re.I):
                label = '有线反向充电'
            elif re.search(r'反向|反充', part):
                label = '无线反向充电' if '无线' in part else '有线反向充电' if '有线' in part else (
                    field if '反向' in field else '反向充电')
            elif '无线' in part:
                label = '无线充电'
            fields[label] = merge_distinct_header_values(fields.get(label), part)
    return fields


def comparison_status(field, left, right):
    if missing_reading(field, left) or missing_reading(field, right):
        return '互补'
    decision = typed_status(field, left, right)
    if decision:
        return decision
    if field == '电池可拆卸性':
        return '一致' if left == right else '冲突'
    return '一致' if validation_value_equal(field, left, right) else '冲突'


def field_evidence(source_rows):
    scopes = {source: scoped_values(row) for source, row in source_rows.items()}
    evidence = {}
    for field in dict.fromkeys([*VALIDATION_FIELDS, *(key for scope in scopes.values() for key in scope)]):
        values = {source: _strip_residue(str(scope[field])) for source, scope in scopes.items() if field in scope}
        if len(values) < 2:
            state = '单源' if values else '缺失'
        elif field in ('内存', '存储', '内存类型', '存储类型') and len(set(values.values())) > 1 and any('|' in v for v in values.values()):
            state = '待核' if set.intersection(*(set(v.split('|')) for v in values.values())) else '冲突'
        else:
            decisions = {comparison_status(field, a, b) for a, b in combinations(values.values(), 2)}
            state = next(s for s in ('冲突', '待核', '互补', '一致') if s in decisions)
        evidence[field] = {'状态': state, '值': values}
        raw = {source: _strip_residue(str(source_rows[source][field])) for source in values
               if field != '屏幕' and field in source_rows[source] and str(source_rows[source][field]) != values[source]}
        if raw:
            evidence[field]['原值'] = raw
    return evidence


def classify_source_agreement(source_rows, evidence=None):
    if len(source_rows) < 2:
        return '单源', '-'
    if len(source_rows) > 3:
        return '多源未校验', '来源数量超过三源判定范围'
    evidence = evidence or field_evidence(source_rows)
    compared = set()
    differences = []
    missing = []
    for field, item in evidence.items():
        values = item['值']
        if field in VALIDATION_FIELDS:
            missing.extend(f'{source}缺失{field}' for source in source_rows if source not in values)
        if item['状态'] in ('冲突', '待核'):
            detail = '; '.join(f'{name}={value}' for name, value in values.items())
            differences.append(f'{field}: {detail}')
        elif item['状态'] == '一致' and field not in ('内存类型', '存储类型', '电池可拆卸性'):
            compared.update(combinations(values, 2))
    text = '；'.join(missing + differences) or '-'
    prefix = '三源' if len(source_rows) == 3 else '双源'
    if differences:
        return prefix + '差异', text
    if not compared:
        return '多源未校验', text
    return ('三源一致' if len(compared) == 3 else '双源一致'), text


def disagreement_text(evidence):
    remaining = []
    for field, item in evidence.items():
        if item['状态'] not in ('冲突', '待核') or field == '待核报价':
            continue
        entries = screen_disputes(item['值']) if field == '屏幕' else item['值']
        values = '; '.join(f'{name}={v}' for name, v in entries.items())
        pending = '（待核）' if item['状态'] == '待核' else ''
        remaining.append(f'{field}: {values}{pending}')
    return '；'.join(remaining) or '-'


def model_key(row):
    raw_name = row.get('型号') or row.get('name') or ''
    if is_missing(raw_name):
        return ''
    name = unicodedata.normalize("NFKC", clean_value(raw_name)).casefold()
    if is_missing(name):
        return ''
    # 先在保留空格的原文本中删除容量尾巴，避免把 Pura 90 12GB+512GB 误读成 Pura 9012GB+512GB。
    name = re.sub(
        r'\((?:\d+\s*(?:[gt]b)?\s*[+/]+\s*\d+\s*[gt]b?|\d+\s*[gt]b)'
        r'(?:\s*/\s*(?:全网通|([45]g版|wifi版)))?\)',
        r'\1',
        name,
        flags=re.IGNORECASE,
    )
    name = re.sub(
        r'(?<![a-z0-9])(?:\d+\s*(?:[gt]b)?\s*[+/]+\s*\d+\s*[gt]b?|\d+\s*[gt]b)$',
        '',
        name,
        flags=re.IGNORECASE,
    )
    name = name.replace('()', '')
    # 营销后缀括号（双卫星版/高定款/钛金属特别版 等）是同一 SPU 的营销变体，
    # 不剥离会把同型号判成不同 family（CNMO 无法归并）；白名单词保守剥离，
    # 未知括号（可能是真实型号差异）保留。
    name = re.sub(
        r'[（(](?:高定款|高定版|礼盒版?|套装版)[）)]',
        '',
        name,
        flags=re.IGNORECASE,
    )
    name = re.sub(r'\s+', '', name)
    # 统一品牌名：中文→英文（以 ZOL 命名为准）
    brand_map = {
        '华为': 'huawei', '荣耀': 'honor', '小米': 'xiaomi', '红米': 'redmi',
        '一加': 'oneplus', '真我': 'realme', '三星': 'samsung', '苹果': 'apple',
        '努比亚': 'nubia', '摩托罗拉': 'motorola', '魅族': 'meizu',
        '联想': 'lenovo', '索尼': 'sony', '谷歌': 'google', '中兴': 'zte',
        '华硕': 'asus', '诺基亚': 'nokia', '夏普': 'sharp',
        '步步高': 'vivo', 'vivo': 'vivo', 'oppo': 'oppo', 'iqoo': 'iqoo', 'poco': 'xiaomi',
    }
    for cn, en in brand_map.items():
        if name.startswith(cn):
            name = en + name[len(cn):]
            break
    # RSR 已唯一标识联名版本；部分来源会额外保留“保时捷设计”营销后缀。
    name = re.sub(r'(rsr)保时捷设计$', r'\1', name)
    name = re.sub(r'^(?:xiaomi|小米)(?:redmi|红米)', 'redmi', name)
    name = re.sub(r'^vivoiqoo', 'iqoo', name)
    name = re.sub(r'^apple(?=iphone|ipad)', '', name)
    name = name.removesuffix('全网通')
    # 去除末尾多余分隔符
    name = name.rstrip('/-_')
    return name


def family_key(row):
    model = model_key(row)
    if not model:
        return ''
    raw = str(row.get('品牌') or row.get('brand') or '').strip()
    brand = normalize_brand(raw) or (raw if not is_missing(raw) else derive_brand_from_name(model))
    if model.startswith(('redmi', 'iqoo')):
        brand = derive_brand_from_name(model)
    prefix = model_key({'型号': brand}) if brand else ''
    if prefix and brand in BRAND_ALIASES.values() and not model.startswith(prefix) and not derive_brand_from_name(model):
        model = prefix + model
    return f'{brand}|{model}'


def version_key(row):
    if version_conflict(row):
        return ''
    key = family_key(row)
    signature = model_storage_signature(row)
    return key + '|' + '+'.join(map(str, signature)) if key and signature else ''


def capacity_values(value):
    text = unicodedata.normalize('NFKC', _strip_residue(str(value or '').replace(',', '|').replace('，', '|')))
    amounts = set()
    card_limit = False
    for item in re.split(r'[|,，、;；]', text):
        if re.search(r'查看所有|是什么|虚拟|融合|加速', item):
            continue
        if card_limit and re.fullmatch(r'(?:最大(?:支持)?)?\s*\d+\s*[gt]b', item.strip(), re.I):
            card_limit = False
            continue
        boundary = re.search(r'(?:\d+\s*[gt]b\s*)?(?:容量扩展|扩展|拓展|存储卡|内存卡|(?:tf|sd|nm)\s*卡|micro.?sd)', item, re.I)
        main = item[:boundary.start()] if boundary else item
        for size, unit in re.findall(r'(?<![\d.])(\d+)\s*([gt])b(?![a-z0-9])', main, re.I):
            amounts.add(int(size) * (1024 if unit.lower() == 't' else 1))
        card_limit = boundary and amounts and not re.search(r'不支持|\d+\s*[gt]b', item[boundary.start():], re.I) and '不支持' not in item
    return amounts


def version_conflict(row):
    signature = model_storage_signature({'型号': row.get('型号') or row.get('name')})
    if not signature:
        return False
    memory, storage = capacity_values(row.get('内存')), capacity_values(row.get('存储'))
    return bool((storage and signature[-1] not in storage)
                or (len(signature) == 2 and memory and signature[0] not in memory))


def model_storage_signature(row):
    """Return only a concrete capacity variant encoded by the model name or fields."""
    raw_name = str(row.get('型号') or row.get('name') or '')
    name = unicodedata.normalize('NFKC', raw_name)

    def amount(value, unit):
        return int(value) * (1024 if unit and unit.lower().startswith('t') else 1)

    pairs = re.findall(r'(?<!\d)(\d{1,2})\s*(?:gb)?\s*[+/]+\s*(\d+)\s*([gt]b?)', name, re.I)
    if pairs:
        ram, rom, unit = pairs[0]
        return (int(ram), amount(rom, unit)) if len(pairs) == 1 else ()
    for group in re.findall(r'\(([^)]*)\)', name):
        capacity = re.fullmatch(r'\s*(\d+)\s*([gt]b)\s*', group, re.IGNORECASE)
        if capacity:
            return (amount(*capacity.groups()),)
    suffix = re.search(r'(\d+)\s*(gb|tb)\s*$', name, re.IGNORECASE)
    if suffix:
        return (amount(suffix.group(1), suffix.group(2)),)
    memory = capacity_values(row.get('内存'))
    storage = capacity_values(row.get('存储'))
    if len(memory) == 1 and len(storage) == 1:
        return (next(iter(memory)), next(iter(storage)))
    if not memory and len(storage) == 1:
        return (next(iter(storage)),)
    return ()


def model_storage_signatures(row):
    concrete = model_storage_signature(row)
    return {concrete} if concrete else set()


def brand_model_sort_key(row):
    brand = normalize_brand(row.get('品牌') or derive_brand_from_name(row.get('型号', '')))
    model = model_key(row) or re.sub(r'\s+', '', str(row.get('型号') or row.get('name') or '')).lower()
    return (brand.casefold(), model)


def source_match_sort_key(row):
    return brand_model_sort_key(row) + (model_storage_signature(row),)

def norm(header):
    label = header.strip().rstrip('：:').strip()
    if label in ('电商报价', '参考价格', '首发价格', '上市价', '参考报价', '首发价', '电商最低报价',
                 '最新报价', '报价日期', '上市价格', '价格', '售价', '报价'):
        return HEADER_MAP.get(label, label)
    if header in ('销售状态', '在售电商数', '销售状态依据', '有线充电', '无线充电', '无线反向充电',
                  '有线反向充电', '快充协议', '屏幕材质', '屏幕分辨率', '指纹类型', '调光方式'):
        return header
    if header in HEADER_MAP:
        return HEADER_MAP[header]
    if '报价' in header or '价格' in header:
        return header
    if header in ('额定电池容量', '电池额定容量', '额定容量'):
        return '电池额定容量'
    if header in ('典型电池容量', '电池典型容量', '典型容量'):
        return '电池典型容量'
    if header in ('屏幕刷新率', '扩展容量', '容量扩展', '内存类型', '存储类型', '电池最小容量', '屏幕亮度'):
        return header
    for key, value in HEADER_MAP.items():
        if key in header or header in key:
            return value
    return header


def merge_distinct_header_values(existing, incoming):
    pieces = []
    for value in (existing, incoming):
        if value is None or str(value).strip() in ('', '-', '--'):
            continue
        for piece in str(value).split('|'):
            piece = piece.strip()
            if piece and piece not in pieces:
                pieces.append(piece)
    if pieces:
        return '|'.join(pieces)
    return existing if existing is not None else incoming


def normalize_audited_published_headers(row):
    normalized = {}
    for key, value in row.items():
        stripped = str(key).strip()
        canonical = AUDITED_EQUIVALENT_HEADER_ALIASES.get(stripped, key)
        if canonical in normalized:
            normalized[canonical] = merge_distinct_header_values(normalized[canonical], value)
        else:
            normalized[canonical] = value
    return normalized


def first_number_text(value):
    match = re.search(r'\d+(?:\.\d+)?', str(value or ''))
    return match.group(0) if match else ''


def derive_body_size(row):
    if has_positive_value(row.get('机身尺寸')):
        return clean_value(row.get('机身尺寸'))

    length = first_number_text(row.get('机身长度'))
    width = first_number_text(row.get('机身宽度'))
    thickness = first_number_text(row.get('机身厚度'))
    if length and width and thickness:
        return f"{length} x {width} x {thickness} mm"
    return ''


def derive_body_width(row):
    if has_positive_value(row.get('机身宽度')):
        value = clean_value(row.get('机身宽度'))
        values = set(re.findall(r'(\d+(?:\.\d+)?)\s*(?:mm|毫米)', value, re.I))
        if len(values) == 1:
            return f"{values.pop()} mm"
        return f"{value} mm" if re.fullmatch(r'\d+(?:\.\d+)?', value) else value

    size = unicodedata.normalize("NFKC", str(row.get('机身尺寸') or ''))
    widths = set(re.findall(
        r'(?<![\d.])\d{2,3}(?:\.\d+)?\s*(?:mm|毫米)?\s*[x×*]\s*(\d{2,3}(?:\.\d+)?)\s*(?:mm|毫米)?'
        r'\s*[x×*]\s*\d{1,2}(?:\.\d+)?\s*(?:mm|毫米|$)', size, re.I))
    return f"{widths.pop()} mm" if len(widths) == 1 else ''


def derive_camera_summary(row):
    parts = []
    labels = [
        ('后置', '后置摄像头像素'),
        ('前置', '前置摄像头像素'),
        ('镜头', '摄像头名称'),
        ('数量', '摄像头总数'),
        ('变焦', '变焦倍数'),
        ('传感器', '传感器尺寸'),
        ('焦距', '焦距'),
        ('特色', '摄像头特色'),
        ('视频', '后置视频拍摄'),
        ('前置视频', '前置视频拍摄'),
        ('其他', '其他摄像头参数'),
    ]
    for label, key in labels:
        value = row.get(key)
        if has_positive_value(value):
            text = clean_value(value)
            if f"{label}:" not in text and f"{label}：" not in text:
                text = f"{label}: {text}"
            parts.append(text)
    return '；'.join(parts)


def derive_ultrawide_zoom(row):
    text = ' '.join(
        clean_value(row.get(key, ''))
        for key in [
            '摄像头名称',
            '变焦倍数',
            '焦距',
            '其他摄像头参数',
            '摄像头参数',
        ]
        if has_positive_value(row.get(key))
    )
    if not text:
        return ''

    patterns = [
        r'超广角.{0,24}?((?:0\.\d+|1(?:\.0+)?)\s*(?:x|X|倍))',
        r'((?:0\.\d+|1(?:\.0+)?)\s*(?:x|X|倍)).{0,24}?超广角',
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return re.sub(r'\s+', '', match.group(1))
    return ''


def add_derived_fields(row):
    body_size = derive_body_size(row)
    if body_size:
        row['机身尺寸'] = body_size

    body_width = derive_body_width(row)
    if body_width:
        row['机身宽度'] = body_width

    summary = derive_camera_summary(row)
    if summary:
        prior = row.get('摄像头参数')
        if is_missing(prior):
            row['摄像头参数'] = summary
        elif summary not in str(prior):
            row['摄像头参数'] = f'{prior}；{summary}'

    ultrawide_zoom = derive_ultrawide_zoom(row)
    if ultrawide_zoom:
        row['超广角缩放倍数'] = ultrawide_zoom


def find_latest(pattern):
    files = glob.glob(os.path.join(ROOT, pattern))
    if not files:
        files = glob.glob(os.path.join(ROOT, '**', pattern), recursive=True)
    if not files:
        return None
    data_files = [f for f in files if 'progress' not in f and 'manifest' not in f]
    if not data_files:
        data_files = files
    return max(data_files, key=os.path.getmtime)


def load_all(pattern, prefer_latest=False):
    """加载所有匹配文件并合并为去重列表（按手机ID去重）"""
    files = glob.glob(os.path.join(ROOT, pattern))
    if not files:
        files = glob.glob(os.path.join(ROOT, '**', pattern), recursive=True)
    data_files = [f for f in files if 'progress' not in f and 'manifest' not in f]
    if not data_files:
        data_files = files

    def data_file_key(path):
        basename = os.path.basename(path)
        matches = re.findall(r'(\d{8})', basename)
        crawl_date = matches[-1] if matches else ''
        canonical = not re.match(r'^\d+_', basename)
        return crawl_date, canonical, basename

    all_rows = []
    seen_positions = {}
    sort_key = data_file_key if prefer_latest else os.path.getmtime
    for path in sorted(data_files, key=sort_key):
        rows = load(path)
        for row in rows:
            phone_id = row.get('手机ID') or row.get('id') or row.get('型号', '') or row.get('name', '')
            key = str(phone_id).strip().lower().replace(' ', '')
            if key and key in seen_positions:
                if prefer_latest:
                    all_rows[seen_positions[key]] = row
                continue
            if key:
                seen_positions[key] = len(all_rows)
            all_rows.append(row)
    return all_rows


def load(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


SOURCE_HOSTS = {
    '中关村在线': 'detail.zol.com.cn',
    '太平洋电脑网': 'product.pconline.com.cn',
    'CNMO': 'product.cnmo.com',
}


def source_record(source, row):
    url = ''
    for key in ('url', 'param_url'):
        try:
            parsed = urlsplit(str(row.get(key) or ''))
        except ValueError:
            continue
        if parsed.scheme == 'https' and parsed.netloc.lower() == SOURCE_HOSTS.get(source):
            url = parsed._replace(query='', fragment='').geturl()
            break
    observed = str(row.get('crawl_time') or '')[:10]
    try:
        observed = date.fromisoformat(observed).isoformat()
    except ValueError:
        observed = ''
    source_id = str(row.get('手机ID') or row.get('id') or row.get('phone_id') or '').strip()
    price = row.get('参考报价') if is_validation_missing(row.get('价格')) else row['价格']
    record = {'source': source, 'id': source_id, 'url': url, 'date': observed,
              'price': normalize_cnmo_price(price)}
    if not url and source in SOURCE_HOSTS and re.fullmatch(r'[0-9]{1,12}', source_id):
        path = f'/mobile/{source_id}.html' if source == '太平洋电脑网' else f'/cell_phone/index{source_id}.shtml'
        record['inferredUrl'] = 'https://' + SOURCE_HOSTS[source] + path
    return record


def set_identity(row):
    row['型号键'] = family_key(row)
    row['版本键'] = version_key(row)
    brand = row['型号键'].partition('|')[0]
    if brand:
        row['品牌'] = brand
    if version_conflict(row):
        row.setdefault('字段证据', {})['版本核对'] = {
            '状态': '冲突', '值': {key: str(row.get(key) or '') for key in ('型号', '内存', '存储')}}
        pending = {}
        for field in ('价格', '参考报价', '最新报价', '电商最低报价', '首发价', '上市价格', '报价日期'):
            value = row.pop(field, None)
            if not is_validation_missing(value):
                pending[field] = str(value)
        if pending:
            row['字段证据']['待核报价'] = {'状态': '待核', '值': pending}
        if '版本核对' not in row.setdefault('补抓字段', []):
            row['补抓字段'].insert(0, '版本核对')
        if row.get('验证状态') in ('双源一致', '三源一致'):
            row['验证状态'] = '多源未校验'
        if (SOURCE_VALIDATION_ROWS_FIELD in row or is_validation_missing(row.get('交叉验证差异'))
                or row['字段证据'].keys() & set(REPORT_FIELDS)):
            row['交叉验证差异'] = disagreement_text(row['字段证据'])
        for record in row.get('来源记录', []):
            record['price'] = ''


def apply_source_evidence(row, source_rows):
    evidence = field_evidence(source_rows)
    row['验证状态'], _ = classify_source_agreement(source_rows, evidence)
    row['字段证据'] = evidence
    row['补抓字段'] = [key for key, item in evidence.items() if item['状态'] != '一致']
    row['来源记录'] = [raw.get('_source_record') or source_record(source, raw)
                      for source, raw in source_rows.items()]
    related = {record['id'] for record in row['来源记录'] if not is_missing(record['id'])}
    if len(related) > 1:
        row['关联手机ID'] = '|'.join(sorted(related))
    row['沿用基线'] = False
    row[SOURCE_VALIDATION_ROWS_FIELD] = source_rows
    set_identity(row)
    row['交叉验证差异'] = disagreement_text(evidence)
    for field in ('电池额定容量', '电池典型容量', '电池最小容量', '内存类型', '存储类型'):
        if evidence.get(field, {}).get('状态') in ('单源', '一致'):
            row[field] = next(iter(evidence[field]['值'].values()))


def norm_rows(rows, source):
    out = []
    for row in rows:
        normalized = {'数据来源': source, '_source_record': source_record(source, row)}
        for key in ['品牌', '型号', '手机ID', '上市时间', '价格']:
            if key in row:
                normalized[key] = clean_value(row[key])

        # 关键修复：品牌归一化
        if '品牌' in row:
            normalized['品牌'] = normalize_brand(row['品牌']) or normalized['品牌']

        if 'name' in row and '型号' not in normalized:
            normalized['型号'] = row['name']
        if '手机ID' not in normalized and normalized['_source_record']['id']:
            normalized['手机ID'] = normalized['_source_record']['id']

        # 品牌回填：如果爬虫未提供品牌，从型号名推导
        if not normalized.get('品牌') or normalized['品牌'] == '-':
            # 先尝试爬虫自带的brand字段
            raw_brand = row.get('brand', '')
            if raw_brand and raw_brand.strip():
                normalized['品牌'] = normalize_brand(raw_brand)
            else:
                model_name = normalized.get('型号', row.get('name', ''))
                derived = derive_brand_from_name(model_name)
                if derived:
                    normalized['品牌'] = normalize_brand(derived)

        for key, val in row.items():
            if key in ('品牌', '型号', '手机ID', '上市时间', '价格', '数据来源', '验证状态', '交叉验证差异',
                       'id', 'name', 'url', 'crawl_time', 'param_url', 'phone_id', 'brand', '_source_record',
                       SOURCE_VALIDATION_ROWS_FIELD, '来源记录', '型号键', '版本键', '补抓字段', '字段证据', '沿用基线',
                       '_历史核验原文', '_档案补证', '_缺损原文', '_原分源证据', '_原分源说明'):
                continue
            unified = norm(key)
            if unified in normalized and normalized[unified] not in ('', '-'):
                value = clean_spec_value(unified, val)
                if value not in ('', '-') and value != normalized[unified]:
                    normalized[unified] = f"{normalized[unified]}|{value}"
            else:
                normalized[unified] = clean_spec_value(unified, val)

        pixels = camera_summary(row)
        if pixels:
            normalized['摄像头像素明细'] = pixels
        if not is_validation_missing(row.get('摄像头总数')):
            normalized['摄像头总数'] = clean_value(row['摄像头总数'])
        add_derived_fields(normalized)
        if normalize_cnmo_price(normalized.get('参考报价')):
            normalized['价格'] = normalized['参考报价']
        if not is_validation_missing(normalized.get('价格')):
            normalized['_source_record']['price'] = normalize_cnmo_price(normalized['价格'])

        out.append(normalized)
    return out


def merge_verified_rows(zol_rows, pconline_rows, all_fields):
    pconline_exact = {}
    for row in sorted(pconline_rows, key=source_match_sort_key):
        exact = family_key(row)
        if exact and not version_conflict(row):
            pconline_exact.setdefault(exact, []).append(row)
    used_pconline = set()

    def row_identity(row):
        return (
            family_key(row),
            model_storage_signature(row),
            str(row.get('手机ID') or row.get('id') or row.get('型号') or row.get('name') or ''),
        )

    def pick_matching_pconline(candidates, zol_row):
        if not candidates:
            return None
        available = [row for row in candidates if row_identity(row) not in used_pconline]
        if not available:
            return None
        zol_signature = model_storage_signature(zol_row)
        same_signature = [row for row in available if model_storage_signature(row) == zol_signature]
        if zol_signature:
            return same_signature[0] if len(same_signature) == 1 else None
        no_signature = [row for row in available if not model_storage_signature(row)]
        return no_signature[0] if len(no_signature) == 1 else None
    merged = []

    def combine_rows(zol_row, pconline_row):
        combined = {}
        aggregate = not model_storage_signature(zol_row)
        group = ('内存', '存储', '价格')
        owner = max((zol_row, pconline_row), key=lambda r: sum(not is_missing(r.get(k)) for k in group))
        # 跳过比较的字段（数据结构差异大，不适合语义比较）
        skip_compare_fields = {
            '摄像头参数', '前置视频', '后置视频', '摄像头特色', '其他摄像头参数',
            '传感器尺寸', '镜头片数', '焦距', '变焦倍数', '摄像头名称',
            '后置摄像头像素', '前置摄像头像素', '后置摄像头', '前置摄像头'
        }
        for field in all_fields:
            if field in ('数据来源', '验证状态', '交叉验证差异'):
                continue
            if aggregate and field in group:
                if not is_missing(owner.get(field)):
                    combined[field] = owner[field]
                continue
            zol_val = clean_value(zol_row.get(field, '-'))
            pc_val = clean_value(pconline_row.get(field, '-'))
            if is_missing(zol_val) and is_missing(pc_val):
                continue
            if is_missing(zol_val):
                combined[field] = pc_val
            elif is_missing(pc_val):
                combined[field] = zol_val
            elif field in ('型号', '手机ID', '价格', '品牌', '内存', '存储'):
                combined[field] = zol_val
            elif field in skip_compare_fields:
                # 结构差异字段，直接取 ZOL 值，不标记为差异
                combined[field] = zol_val
            elif validation_value_equal(field, zol_val, pc_val):
                combined[field] = zol_val  # 优先保留简洁版（通常ZOL更规范）
            else:
                combined[field] = f"中关村在线: {zol_val} | 太平洋电脑网: {pc_val}"

        source_rows = {
            '中关村在线': zol_row,
            '太平洋电脑网': pconline_row,
        }
        combined['数据来源'] = '中关村在线+太平洋电脑网'
        apply_source_evidence(combined, source_rows)
        return combined

    for zol_row in sorted(zol_rows, key=source_match_sort_key):
        key = family_key(zol_row)
        pconline_row = None if version_conflict(zol_row) else pick_matching_pconline(pconline_exact.get(key), zol_row)
        if pconline_row:
            used_pconline.add(row_identity(pconline_row))
            merged.append(combine_rows(zol_row, pconline_row))
            continue
        row = dict(zol_row)
        row['数据来源'] = '中关村在线'
        row['验证状态'] = '单源'
        row.setdefault('交叉验证差异', '-')
        apply_source_evidence(row, {'中关村在线': zol_row})
        merged.append(row)

    for pconline_row in sorted(pconline_rows, key=source_match_sort_key):
        if row_identity(pconline_row) in used_pconline:
            continue
        row = dict(pconline_row)
        # 关键：单源记录也要品牌归一化
        if '品牌' in row:
            row['品牌'] = normalize_brand(row['品牌']) or row['品牌']
        row['数据来源'] = '太平洋电脑网'
        row['验证状态'] = '单源'
        row.setdefault('交叉验证差异', '-')
        apply_source_evidence(row, {'太平洋电脑网': pconline_row})
        merged.append(row)

    return merged


def append_unique_single_source(base_rows, extra_rows, source):
    family_index = {}
    for index, row in enumerate(base_rows):
        family = family_key(row)
        if family and not version_conflict(row):
            family_index.setdefault((family, model_storage_signature(row)), []).append(index)
    appended = []
    matched = 0
    appended_keys = set()
    for extra_row in extra_rows:
        family = family_key(extra_row)
        signature = model_storage_signature(extra_row)
        candidates = [] if version_conflict(extra_row) else family_index.get((family, signature), [])
        matched_index = candidates[0] if len(candidates) == 1 else None
        if matched_index is not None and source in base_rows[matched_index].get("数据来源", "").split("+"):
            matched_index = None
        if matched_index is not None:
            row = base_rows[matched_index]
            sources = [item for item in str(row.get('数据来源', '')).split('+') if item]
            if source not in sources:
                sources.append(source)
                row['数据来源'] = '+'.join(sources)
            source_rows = dict(row.get(SOURCE_VALIDATION_ROWS_FIELD) or {})
            if not source_rows:
                source_rows = {name: dict(row) for name in sources if name != source}
            source_rows[source] = extra_row
            for key, value in extra_row.items():
                if not signature and key in ('内存', '存储', '价格'):
                    continue
                if key not in ('数据来源', '手机ID', '型号', '验证状态', '交叉验证差异', '_source_record') and is_missing(row.get(key)):
                    row[key] = value
            apply_source_evidence(row, source_rows)
            matched += 1
            continue

        identity = str(extra_row.get('手机ID') or extra_row.get('id') or '').strip()
        if not identity:
            identity = re.sub(r'\s+', '', str(extra_row.get('型号') or extra_row.get('name') or '')).lower()
        if identity and identity in appended_keys:
            continue
        row = dict(extra_row)
        if '品牌' in row:
            row['品牌'] = normalize_brand(row['品牌']) or row['品牌']
        row['数据来源'] = source
        row['验证状态'] = '单源'
        row.setdefault('交叉验证差异', '-')
        apply_source_evidence(row, {source: extra_row})
        appended.append(row)
        if identity:
            appended_keys.add(identity)
    return appended, matched


def diff(zol_rows, pconline_rows, all_fields):
    index = {
        row.get('型号', '').replace(' ', ''): row
        for row in pconline_rows
        if row.get('型号')
    }
    out = []
    for row in zol_rows:
        name = row.get('型号', '')
        if not name:
            continue
        pconline_row = index.get(name.replace(' ', ''))
        if not pconline_row:
            continue
        for field in all_fields:
            zol_val = row.get(field, '-')
            pconline_val = pconline_row.get(field, '-')
            if zol_val != pconline_val and zol_val != '-' and pconline_val != '-':
                out.append({
                    '手机': name,
                    '配置项': field,
                    '中关村在线': zol_val,
                    '太平洋电脑网': pconline_val,
                })
    return out


def collect_fields(rows):
    fields = []
    for row in rows:
        for key in row:
            if key not in FIXED and key not in fields and key not in ('_source_record', SOURCE_VALIDATION_ROWS_FIELD):
                fields.append(key)
    return FIXED + fields


def csv_row(row):
    return {key: json.dumps(v, ensure_ascii=False, separators=(',', ':')) if isinstance(v, (dict, list)) else v
            for key, v in row.items()}


def write_csv(path, rows, fieldnames):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(csv_row({key: row.get(key, '-') for key in fieldnames}))


def write_json(path, rows):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def main():
    today = os.environ.get("MERGE_DATE") or date.today().strftime("%Y%m%d")

    zol_files = sorted(glob.glob(os.path.join(ROOT, "data/zol_phones_*.json")))
    pconline_files = sorted(glob.glob(os.path.join(ROOT, "data/pconline_phones_*.json")))
    cnmo_files = sorted(glob.glob(os.path.join(ROOT, "data/cnmo_phones_*.json")))
    print(f"中关村在线数据文件 ({len(zol_files)}): {[os.path.basename(f) for f in zol_files]}")
    print(f"太平洋电脑网数据文件 ({len(pconline_files)}): {[os.path.basename(f) for f in pconline_files]}")
    print(f"CNMO数据文件 ({len(cnmo_files)}): {[os.path.basename(f) for f in cnmo_files]}")

    zol_rows = guard_publish_rows(norm_rows(load_all("data/zol_phones_*.json"), '中关村在线'))
    pconline_rows = guard_publish_rows(norm_rows(load_all("data/pconline_phones_*.json", prefer_latest=True), '太平洋电脑网'))
    raw_cnmo_rows = norm_rows(load_all("data/cnmo_phones_*.json", prefer_latest=True), 'CNMO')
    cnmo_rows = guard_publish_rows(raw_cnmo_rows, source='CNMO')
    print(f"发布防御丢弃未来上市: CNMO {len(raw_cnmo_rows) - len(cnmo_rows)} 条；CNMO价格仅保留数值或空")

    if not zol_rows and not pconline_rows and not cnmo_rows:
        print("错误: 没有找到任何数据文件")
        return
    if not zol_rows and not pconline_rows:
        print("错误: 仅找到 CNMO 数据，缺少 ZOL/PConline 主来源，拒绝生成发布数据")
        return

    source_rows = zol_rows + pconline_rows + cnmo_rows
    print(f"中关村在线:{len(zol_rows)} 太平洋电脑网:{len(pconline_rows)} CNMO:{len(cnmo_rows)} 合计:{len(source_rows)}")

    source_header = collect_fields(source_rows)
    all_rows = merge_verified_rows(zol_rows, pconline_rows, source_header)
    cnmo_appended, cnmo_matched = append_unique_single_source(all_rows, cnmo_rows, 'CNMO')
    cnmo_appended_in_scope = [row for row in cnmo_appended if is_cnmo_single_source_in_publish_scope(row)]
    cnmo_out_of_scope = len(cnmo_appended) - len(cnmo_appended_in_scope)
    all_rows.extend(cnmo_appended_in_scope)
    all_rows.sort(key=source_match_sort_key)
    for row in all_rows:
        row.pop(SOURCE_VALIDATION_ROWS_FIELD, None)
        row.pop('_source_record', None)
    before_final_guard = len(all_rows)
    all_rows = guard_publish_rows(all_rows)
    print(f"CNMO单源追加:{len(cnmo_appended_in_scope)} 范围外丢弃:{cnmo_out_of_scope} 来源覆盖匹配:{cnmo_matched}")
    print(f"最终发布防御再次丢弃未来上市: {before_final_guard - len(all_rows)} 条")
    header = collect_fields(all_rows)
    dual_source_count = sum(1 for row in all_rows if row.get('验证状态', '').startswith('双源'))
    print(f"交叉验证后机型:{len(all_rows)} 双源记录:{dual_source_count} 非双源记录:{len(all_rows) - dual_source_count}")

    merged_csv_path = os.path.join(ROOT, f"data/merged_phones_{today}.csv")
    merged_json_path = os.path.join(ROOT, f"data/merged_phones_{today}.json")
    write_csv(merged_csv_path, all_rows, header)
    write_json(merged_json_path, all_rows)

    diffs = []
    if zol_rows and pconline_rows:
        diffs = diff(zol_rows, pconline_rows, source_header)
        if diffs:
            diff_path = os.path.join(ROOT, f"data/diff_phones_{today}.csv")
            with open(diff_path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=['手机', '配置项', '中关村在线', '太平洋电脑网'])
                writer.writeheader()
                writer.writerows(diffs)
            print(f"差异: {len(diffs)} 处")
        else:
            print("无差异")
    else:
        print("跳过差异比较: 只有一个数据源")

    print("完成")
    print(f"  全部合并: {merged_csv_path}")
    print(f"  全部合并: {merged_json_path}")


if __name__ == "__main__":
    main()
