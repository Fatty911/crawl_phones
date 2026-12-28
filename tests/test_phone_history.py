from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import merge_phones as merge
from phone_history import reassess
from phone_archive import Archive, read_snapshot
from preserve_publish_baseline import preserve_baseline

CASES = json.loads((ROOT / "tests/fixtures/spec_evidence.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("field,left,right,expected", CASES)
def test_typed_evidence(field, left, right, expected):
    for a, b in ((left, right), (right, left)):
        data = {"中关村在线": {field: a}, "CNMO": {field: b}}
        assert merge.field_evidence(data)[field]["状态"] == expected
        status, _ = merge.classify_source_agreement(data)
        assert status == {"一致": "双源一致", "冲突": "双源差异", "互补": "多源未校验"}[expected]


def old(text, **changes):
    return {"型号": "测试机(12GB/256GB)", "手机ID": "100", "关联手机ID": "100|200",
            "数据来源": "中关村在线+CNMO", "验证状态": "双源差异", "交叉验证差异": text,
            "字段证据": {}, "补抓字段": ["摄像头参数", "存储"], **changes}


def test_replay_preserves_observations_without_synthesizing_missing_values():
    source = old("中关村在线缺失内存；存储: 中关村在线=256GB|UFS 4.1; CNMO=256GB；"
                 "摄像头参数: 中关村在线=视频: 4K；前置视频: 1080P; CNMO=5000+800万像素|3200万像素；"
                 "上市时间: 中关村在线=2025年,12月15日; CNMO=2025年12月", 处理器="骁龙8", 内存="12GB")
    original = deepcopy(source)
    first, _ = preserve_baseline([source], [])
    assert source == original
    row, = first
    assert (row["验证状态"], row["交叉验证差异"]) == ("双源一致", "-")
    notes = row["字段证据"]
    assert notes["摄像头参数"]["状态"] == "互补"
    assert notes["摄像头参数"]["值"]["中关村在线"].endswith("；前置视频: 1080P")
    assert notes["存储"]["原值"]["中关村在线"] == "256GB|UFS 4.1"
    assert notes["未提供的字段"]["值"] == {"中关村在线": "内存"}
    assert not {"处理器", "内存"} & notes.keys()
    assert row["_历史核验原文"] == original["交叉验证差异"]
    assert row["关联手机ID"] == original["关联手机ID"]
    assert "摄像头参数" in row["补抓字段"] and "存储" not in row["补抓字段"]
    assert preserve_baseline(deepcopy(first), [])[0] == first


@pytest.mark.parametrize("text", [
    "处理器: 中关村在线=天玑9300",
    "存储: 中关村在线=256GB; 另一站=256GB",
    "内存: 中关村在线=8GB; 中关村在线=16GB",
    "内存: 中关村在线=8GB; CNMO=",
    "存储: 中关村在线=256GB; CNMO=256GB；存储: 中关村在线=256GB; CNMO=512GB",
    "额外项目: 中关村在线=1; CNMO=2",
])
def test_malformed_or_unexpected_history_cannot_pass(text):
    row = old("电池: 中关村在线=6100mAh; CNMO=6100mAh；" + text)
    reassess(row)
    assert row["验证状态"] == "双源差异"
    assert row["字段证据"]["历史记录"]["状态"] == "待核"
    assert text in row["_历史核验原文"]


def test_compatible_details_do_not_hide_negative_examples():
    row = old("屏幕: 中关村在线=6.83英寸|OLED|185Hz|5920Hz PWM; CNMO=6.83英寸|AMOLED|120Hz；"
              "电池: 中关村在线=6100mAh; CNMO=6100mAh；"
              "处理器: 中关村在线=骁龙 8 Elite; CNMO=骁龙 8 Gen5")
    reassess(row)
    assert row["验证状态"] == "双源差异"
    assert set(row["字段证据"]) == {"屏幕", "处理器", "电池"}
    assert "电池" not in row["交叉验证差异"]
    assert "185Hz" in row["交叉验证差异"] and "120Hz" in row["交叉验证差异"]
    assert "5920Hz" not in row["交叉验证差异"]
    assert "5920Hz" in row["字段证据"]["屏幕"]["值"]["中关村在线"]


def test_partial_specs_and_disputed_versions_never_promote_weak_evidence():
    row = old("内存: 中关村在线=LPDDR5X Ultra; CNMO=16GB|LPDDR5x")
    reassess(row)
    assert row["验证状态"] == "多源未校验"
    assert row["字段证据"]["内存"]["状态"] == "单源"
    assert row["字段证据"]["内存类型"]["状态"] == "一致"
    row = old("电池: 中关村在线=6100mAh; CNMO=6100mAh", 内存="8GB", 价格="2999")
    result, _ = preserve_baseline([row], [])
    assert result[0]["验证状态"] != "双源一致"
    assert result[0]["字段证据"]["版本核对"]["状态"] == "冲突"
    assert "价格" not in result[0]


def test_missing_only_and_structured_evidence():
    row = old("中关村在线缺失电池", 验证状态="多源未校验")
    reassess(row)
    assert row["交叉验证差异"] == "-" and row["验证状态"] == "多源未校验"
    structured = old("存储: 中关村在线=256GB; CNMO=256GB", 字段证据={
        "处理器": {"状态": "冲突", "值": {"CNMO": "天玑9400", "中关村在线": "天玑9300"}}})
    before = deepcopy(structured["字段证据"])
    reassess(structured)
    assert structured["_原分源证据"] == before
    assert structured["字段证据"]["处理器"] == before["处理器"]
    assert structured["验证状态"] == "双源差异"
    assert "天玑9400" in structured["交叉验证差异"]


def test_replay_existing_structured_verdict_with_raw_values_and_no_diff_text():
    primary = "中关村在线"
    source = old("-", 验证状态="双源一致", 字段证据={
        "电池":{"状态":"一致", "值":{primary:"7000mAh","CNMO":"7050mAh"}},
        "存储类型":{"状态":"一致","值":{primary:"UFS 4.1","CNMO":"UFS 4.1"}},
    })
    checked, _ = preserve_baseline([source], [])
    assert checked[0]["验证状态"] == "双源差异"
    assert "7050mAh" in checked[0]["交叉验证差异"]
    assert preserve_baseline(deepcopy(checked), [])[0] == checked
    del source["字段证据"]["电池"]
    assert preserve_baseline([source], [])[0][0]["验证状态"] == "多源未校验"
    source["验证状态"] = "双源差异"
    source["字段证据"]["屏幕"] = {"状态":"冲突", "值":{primary:"7英寸","CNMO":"7.0英寸"}}
    assert preserve_baseline([source], [])[0][0]["验证状态"] == "双源一致"


def test_cleanup_cannot_swallow_next_source():
    row = old("屏幕: 中关村在线=打孔屏•打孔屏是什么•查看所有打孔屏测试; CNMO=6.85英寸")
    reassess(row)
    assert row["字段证据"]["屏幕"]["值"] == {"中关村在线":"打孔屏", "CNMO":"6.85英寸"}
    assert row["验证状态"] == "多源未校验"


def test_raw_photo_pixels_survive_video_summary_and_pairwise_conflicts():
    first, = merge.norm_rows([{"像素":"后置摄像头1：5000万像素前置摄像头1：800万像素",
                              "后置视频拍摄":"4K", "前置视频拍摄":"1080P"}], "中关村在线")
    assert "5000" in first["摄像头参数"] and "4K" in first["摄像头参数"]
    second, = merge.norm_rows([{"后置相机":"5000万像素","前置相机":"800万像素"}], "CNMO")
    sources = {"中关村在线":first,"CNMO":second}
    assert merge.field_evidence(sources)["摄像头参数"]["状态"] == "一致"
    sources["太平洋电脑网"] = {"摄像头参数": "前置: 1600万像素"}
    assert merge.classify_source_agreement(sources)[0] == "三源差异"


def test_multiple_dates_keep_the_ambiguity_at_common_precision():
    check = merge.comparison_status
    assert check("上市时间","2026年05月01日|2026年05月10日","2026-05") == "一致"
    assert check("上市时间","2026年05月01日|2026年06月01日","2026-05") == "待核"
    assert check("上市时间","2026年05月01日","2026年05月02日") == "冲突"
    assert check("上市时间","2026年02月29日","2026年02月") == "待核"


@pytest.mark.parametrize("placeholder", ["未提供", "暂无数据", "未知|--", " N/A ", "未披露>", "—"])
def test_missing_reports_never_supply_an_agreement_vote(placeholder):
    data = {site: dict.fromkeys(merge.VALIDATION_FIELDS, placeholder) for site in ["中关村在线", "CNMO"]}
    assert merge.classify_source_agreement(data)[0] == "多源未校验"
    assert all(item["状态"] == "缺失" for item in merge.field_evidence(data).values())


@pytest.mark.parametrize("left,right", [("FHD+", "QHD+"), ("TFT", "AMOLED"), ("HD", "FHD")])
def test_same_inches_never_override_a_different_resolution_class_or_panel(left, right):
    data = {"中关村在线":{"屏幕":"6.7英寸|" + left}, "CNMO":{"屏幕":"6.7英寸|" + right}}
    assert merge.classify_source_agreement(data)[0] == "双源差异"


def test_resolution_grades_cannot_hide_conflicts_with_explicit_pixel_counts():
    for a, b, state in [("QHD+", "2400×1080", "冲突"), ("FHD+", "2400x1080", "一致"),
                        ("QHD+", "2760×1256", "待核"), ("QHD+", "1440×3200", "一致")]:
        values = "6.7英寸|" + a, "6.7英寸|" + b
        assert merge.comparison_status("屏幕", *values) == state
        assert merge.comparison_status("屏幕", *reversed(values)) == state


@pytest.mark.parametrize("a,b", [("1.5K", "QHD+"), ("1080P", "1440×3200"), ("1.5K", "2K"), ("2K", "1080p")])
def test_distinct_display_markers_are_not_cleared_by_size(a, b):
    assert merge.comparison_status("屏幕", "6.7英寸|" + a, "6.7英寸|" + b) in ("冲突", "待核")


@pytest.mark.parametrize("sep", ["，", ",", "；", "|", " "])
def test_video_mode_and_negative_nfc_markers_survive_pairing(sep):
    sources = {"中关村在线":{"摄像头参数":"后置:5000万像素" + sep + "视频:4K", "NFC":"无>"},
               "CNMO":{"摄像头参数":"后置:5000万像素" + sep + "视频:1080P", "NFC":"支持NFC"}}
    ev = merge.field_evidence(sources)
    assert ev["后置视频"]["状态"] == ev["NFC"]["状态"] == "冲突"
    assert merge.classify_source_agreement(sources)[0] == "双源差异"


def test_optional_fields_in_older_report_are_replayed_in_their_own_scopes():
    row = old("屏幕刷新率: 中关村在线=120Hz>; CNMO=120Hz；内存类型: 中关村在线=LPDDR5X; CNMO=LPDDR5x；"
              "机身重量: 中关村在线=192克; CNMO=192g；电池额定容量: 中关村在线=4880mAh; CNMO=4880mAh；"
              "无线充电: 中关村在线=50W; CNMO=支持50瓦；NFC: 中关村在线=无; CNMO=支持NFC")
    reassess(row)
    assert row["验证状态"] == "双源差异"
    assert row["交叉验证差异"] == "NFC: 中关村在线=无; CNMO=支持NFC"
    assert row["字段证据"]["屏幕"]["状态"] == "一致"
    assert row["字段证据"]["机身重量"]["状态"] == "一致"
    assert row["字段证据"]["电池额定容量"]["状态"] == "一致"
    assert "历史记录" not in row["字段证据"]


def test_standalone_display_columns_and_compound_reports_share_a_scope():
    a = {"屏幕": "6.59英寸|10.7亿色", "屏幕材质":"柔性AMOLED>", "屏幕刷新率":"120Hz>", "屏幕分辨率":"2760x1256px"}
    b = {"屏幕": "6.59英寸|AMOLED|120Hz|10.7亿色", "屏幕分辨率":"2760×1256像素"}
    row = {}
    merge.apply_source_evidence(row, {"中关村在线":a, "CNMO":b})
    assert (row["验证状态"],row["交叉验证差异"]) == ("双源一致","-")
    for field, value, detail in [("屏幕刷新率","185Hz>", "185Hz"), ("屏幕材质","LCD", "LCD"),
                                 ("屏幕分辨率","2400x1080","1080×2400")]:
        row = {}
        merge.apply_source_evidence(row, {"中关村在线":dict(a, **{field:value}), "CNMO":b})
        assert row["验证状态"] == "双源差异"
        assert detail in row["交叉验证差异"]


def test_unassigned_rate_does_not_agree_with_a_different_inner_display_rate():
    sources = {"中关村在线": {"屏幕":"内屏:8英寸", "屏幕刷新率":"120Hz"},
               "CNMO": {"屏幕":"内屏:8英寸144Hz"}}
    row = {}
    merge.apply_source_evidence(row, sources)
    assert row["字段证据"]["屏幕"]["状态"] == "待核"
    assert row["验证状态"] == "双源差异"
    assert all(s in row["交叉验证差异"] for s in ("120Hz", "144Hz", "待核"))
    carried = old("屏幕: 中关村在线=内屏:8英寸|120Hz; CNMO=内屏:8英寸144Hz")
    reassess(carried)
    assert carried["验证状态"] == row["验证状态"]
    assert carried["交叉验证差异"] == row["交叉验证差异"]


def test_equal_photos_do_not_hide_distinct_front_or_rear_video():
    for field in ("后置视频拍摄", "前置视频拍摄"):
        def normalized(resolution):
            raw = {"后置相机":"5000万像素", "前置相机":"800万像素", field:resolution}
            return merge.norm_rows([raw], "中关村在线")[0]
        status, details = merge.classify_source_agreement({"中关村在线":normalized("4K"), "CNMO":normalized("1080P")})
        assert status == "双源差异" and field[:4] in details
        assert merge.comparison_status(field[:4], "3840×2160", "4K") == "一致"
    row = old("摄像头参数: 中关村在线=后置:5000万像素；前置视频: 4K; CNMO=后置:5000万像素；前置视频: 1080P")
    reassess(row)
    assert row["验证状态"] == "双源差异"
    assert row["字段证据"]["前置视频"]["状态"] == "冲突"


def test_identical_pixels_do_not_discard_reported_lens_counts():
    def normalized(count):
        raw = {"后置相机": "5000万像素", "摄像头总数": count, "前置相机": "1600万像素"}
        return merge.norm_rows([raw], "中关村在线")[0]
    row = {}
    merge.apply_source_evidence(row, {"中关村在线":normalized("后置三摄"), "CNMO":normalized("后置双摄")})
    assert row["验证状态"] == "双源差异"
    assert row["字段证据"]["摄像头参数"]["状态"] == "冲突"
    assert "三摄" in row["交叉验证差异"] and "双摄" in row["交叉验证差异"]
    assert merge.classify_source_agreement({"中关村在线":normalized("3"), "CNMO":normalized("2")})[0] == "双源差异"


def test_new_candidate_version_conflict_never_coexists_with_agreement():
    row = old("-", 内存="16GB", 存储="256GB", 价格="3299")
    merge.apply_source_evidence(row, {"中关村在线":{"电池":"5000mAh"}, "CNMO":{"电池":"5000mAh"}})
    assert row["验证状态"] == "多源未校验" and "版本核对" in row["交叉验证差异"]
    assert not row["版本键"] and "价格" not in row
    result, _ = preserve_baseline([], [row])
    assert result[0]["验证状态"] == "多源未校验"


@pytest.mark.parametrize("marker", ["无|--", "无|未知", "暂无；无>", "无，暂无", "无/N/A"])
@pytest.mark.parametrize("field,positive", [("NFC","支持NFC"), ("无线充电","50W")])
def test_explicit_absence_survives_placeholder_tokens(marker, field, positive):
    reports = {"中关村在线":{"电池":"6000mAh", field:marker}, "CNMO":{"电池":"6000mAh", field:positive}}
    row = {}
    merge.apply_source_evidence(row, reports)
    assert row["字段证据"][field]["状态"] == "冲突"
    assert row["验证状态"] == "双源差异" and field in row["交叉验证差异"]


@pytest.mark.parametrize("status", ["双源一致","双源差异","多源未校验","三源差异","三源一致"])
def test_legacy_verdict_without_readings_is_explicitly_unreviewed(status):
    row = old("-", 验证状态=status)
    if status.startswith("三"):
        row["数据来源"] = "中关村在线+CNMO+太平洋电脑网"
    reassess(row)
    assert row["验证状态"] == status and row["字段证据"]["历史判定"]["状态"] == "未复核"


@pytest.mark.parametrize("a,b,status", [({}, {}, "多源未校验"), ({"电池":"5000mAh"}, {"电池":"6000mAh"}, "双源差异")])
def test_version_warning_is_added_after_other_evidence(a, b, status):
    row = old("-", 内存="16GB", 存储="256GB")
    merge.apply_source_evidence(row, {"中关村在线":a, "CNMO":b})
    assert row["验证状态"] == status and "版本核对" in row["交叉验证差异"]
    if a:
        assert "电池" in row["交叉验证差异"]


def test_video_rate_is_bound_to_resolution_and_accepts_chinese_units():
    check = merge.comparison_status
    assert check("后置视频", "4K 60帧", "4K 30帧") == "冲突"
    assert check("后置视频", "4K 60帧/秒", "2160p@60fps") == "一致"
    assert check("前置视频", "4K 60帧 1080P 30帧", "4K 30fps 1080P 60fps") == "冲突"
    assert check("后置视频", "4K 60帧", "4K") == "互补"


def test_screen_panel_and_unqualified_inches_are_compared_conservatively():
    assert merge.comparison_status("屏幕", "6.5寸|120Hz", "6.7英寸|120Hz") == "冲突"
    row = old("屏幕: 中关村在线=6.7英寸|LCD; CNMO=6.7寸")
    reassess(row)
    assert row["验证状态"] == "多源未校验"
    assert row["字段证据"]["屏幕"]["状态"] == "互补"


def test_different_battery_scopes_do_not_vote_for_agreement():
    data = {"中关村在线":{"电池":"5000mAh（典型容量）"}, "CNMO":{"电池":"5000mAh (额定容量)"}}
    assert merge.classify_source_agreement(data)[0] == "多源未校验"
    data["CNMO"]["电池"] = "额定容量4900mAh 典型容量5000mAh"
    assert merge.field_evidence(data)["电池典型容量"]["状态"] == "一致"
    assert merge.field_evidence(data)["电池额定容量"]["状态"] == "单源"
    data["中关村在线"]["电池"] = "典型值5000mAh，额定容量4800mAh"
    assert merge.classify_source_agreement(data)[0] == "双源差异"


def archived_row():
    return old("内存: 中关村在线=12GB; CNMO=12GB|LPDDR5；"
               "摄像头参数: 中关村在线=视频: 4K; CNMO=5000+800万像素|1600万像素",
               摄像头参数="视频: 4K", 机身重量="190g", 屏幕分辨率="2400×1080", 价格="2999")


def archive_rows(commit, path, digest):
    common = {"型号":"测试机(12GB/256GB)", "价格":"1999", "机身重量":"190g"}
    if "zol" in path:
        return [dict(common, id="100", 后置视频拍摄="4K", 后置相机="5000+200万像素",
                     前置相机="1600万像素", 屏幕分辨率="2400×1080")]
    return [dict(common, id="200", 后置相机="5000+800万像素", 前置相机="1600万像素", 屏幕分辨率="2400x1080px")]


def test_two_unique_version_matches_reveal_hidden_dispute_without_replacing_fields():
    row = archived_row()
    reassess(row, Archive(archive_rows))
    assert row["验证状态"] == "双源差异"
    assert row["字段证据"]["历史摄像头参数"]["状态"] == "冲突"
    assert row["字段证据"]["历史屏幕分辨率"]["状态"] == "一致"
    assert row["交叉验证差异"].startswith("历史摄像头参数:")
    assert row["价格"] == "2999" and row["摄像头参数"] == "视频: 4K"
    saved = deepcopy(row)
    reassess(row)
    assert row == saved
    row["关联手机ID"] = "100|250"
    reassess(row)
    assert "_档案补证" not in row


def test_ambiguous_id_and_wrong_capacity_cannot_supply_archived_evidence():
    for extra in ({"型号":"测试机(12GB/512GB)"}, {"内存":"16GB"}, {"id":"300"}):
        row = archived_row()
        reassess(row, Archive(lambda *args: [dict(r, **extra) for r in archive_rows(*args)]))
        assert "_档案补证" not in row
    row = archived_row()
    reassess(row, Archive(lambda *args: archive_rows(*args) * 2))
    assert "_档案补证" not in row


def test_archive_outage_does_not_promote_missing_evidence_or_lose_real_conflict():
    def unavailable(*_):
        raise TimeoutError
    row = archived_row()
    reassess(row, Archive(unavailable))
    assert row["验证状态"] == "多源未校验"
    pending = deepcopy(row)
    reassess(row)
    assert row == pending
    carried, _ = preserve_baseline([pending], [])
    assert carried[0]["验证状态"] == "多源未校验"
    assert carried[0]["字段证据"]["历史档案"]["状态"] == "待核"
    reassess(row, Archive(archive_rows))
    assert row["验证状态"] == "双源差异"
    assert "历史档案" not in row["字段证据"]
    with patch("phone_archive.subprocess.check_output", return_value=b"[]"), pytest.raises(ValueError, match="checksum"):
        read_snapshot("HEAD", "archive.json", "0"*64)


def test_repair_requires_a_unique_archive_with_the_identical_previous_cleanup_result():
    before = old("处理器: 中关村在线=联发科•联发科是什么•查看所有联发科测试; CNMO=天玑9000|4nm")
    text = "处理器: 中关村在线=联发科|4nm"
    row = old(text)
    reassess(row, Archive(lambda *args: [before]))
    assert row["_缺损原文"] == text
    assert row["字段证据"]["处理器"]["值"]["CNMO"] == "天玑9000|4nm"
    assert row["验证状态"] == "多源未校验"
    for rejected in ([before,before], [dict(before,手机ID="777")], [dict(before,交叉验证差异="处理器: 中关村在线=联发科; CNMO=天玑9000")]):
        row = old(text)
        reassess(row, Archive(lambda *args: rejected))
        assert row["字段证据"]["历史记录"]["状态"] == "待核"
