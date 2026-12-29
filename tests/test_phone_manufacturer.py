import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import phone_manufacturer as makers
from merge_phones import derive_body_width, family_key, version_key
from phone_recheck import annotate, archive_width, assess, compare

NOW = datetime(2026, 12, 29, 2, tzinfo=timezone.utc)


def item(model="荣耀WIN RT", size="12+256", brand="荣耀"):
    row = {"型号":model + (f"({size}GB)" if size else ""), "品牌":brand, "验证状态":"单源",
           "手机ID":"63", "数据来源":"中关村在线", "字段证据":{}}
    row.update(型号键=family_key(row), 版本键=version_key(row))
    return row


def sample(row, fields=None):
    model = makers.model_name(row)
    return {"brand":row["品牌"], "model":model, "url":makers.eligible_urls(row["品牌"], model)[0],
            "checkedAt":NOW.isoformat(), "sha256":"4"*64, "variants":["12+256","16+512"],
            "fields":fields or {"电池":"5630mAh", "机身宽度":"71mm"}}


def test_binding_and_official_confirmation_leave_originals_intact():
    row = item()
    row.update(数据来源="中关村在线+CNMO", 验证状态="双源差异",
               字段证据={"电池":{"状态":"冲突", "值":{"中关村在线":"5630mAh", "CNMO":"5360mAh"}}})
    raw = copy.deepcopy(row)
    proof = sample(row)
    assert makers.valid_proof(row["型号键"], proof, NOW, 2)
    assert assess(row, proof)["fields"]["电池"]["状态"] == "官网支持 中关村在线"
    assert row == raw
    assert assess(item(size="12+512"), proof) is None
    assert assess(item("荣耀WIN"), proof) is None
    assert assess(dict(row, 存储="512GB"), proof) is None
    assert assess(dict(row, 版本键=""), proof) is None
    assert assess(dict(row, 字段证据={"版本核对":{"状态":"冲突"}}), proof) is None
    assert assess(item(size=""), proof)["scope"] == "型号"
    assert assess(row, dict(proof, variants=[])) is None
    assert assess(row, dict(proof, url="https://invalid.example/")) is None
    annotate([row], {row["型号键"]:[proof]})
    assert row["验证状态"] == "双源差异" and row["字段证据"] == raw["字段证据"]
    annotate([row], {})
    assert row == raw


def test_network_generation_is_not_a_capacity_suffix():
    for name in ("三星Galaxy A56 5G","三星Galaxy A57 5G","三星Galaxy A56(5G)"):
        assert makers.model_name({"型号":name}) == name
        assert makers.model_name({"型号":name+"（8GB+256GB）"}) == name
    assert makers.model_name({"型号":"甲(12+256G)"}) == "甲"
    phones = [item("三星Galaxy A56 5G","","三星"), item("三星Galaxy A57 5G","","三星")]
    assert {key for key,_,_ in makers.candidates(phones, {})} == {r["型号键"] for r in phones}


def test_source_fields_and_different_scopes():
    assert compare("电池","5490mAh额定","5630mAh") == "待核"
    assert compare("机身重量","190g/191g","190g") == "待核"
    assert compare("屏幕分辨率","1080×2392","2392x1080") == "一致"
    assert compare("屏幕刷新率","1440Hz 高频PWM调光","120Hz") == "待核"
    assert compare("内存类型","LPDDR5X","LPDDR5X Ultra") == "待核"
    assert compare("处理器","骁龙8 Gen5","骁龙8至尊版") == "冲突"
    assert compare("指纹识别","屏下指纹","屏下光学指纹") == "待核"
    assert compare("存储","512GB|1TB","1024GB") == "待核"


def test_queue_rotates_unattempted_models_and_caches_only_bound_proof(monkeypatch):
    a, b, c, d = item(), item("荣耀X70"), item("荣耀X60"), item("vivo Y500",brand="vivo")
    a["验证状态"] = b["验证状态"] = "双源差异"
    rows = [a, b, c, d, dict(a)]
    queue = makers.candidates(rows, {})
    assert len(queue) == 4 and len({r[1] for r in queue[:2]}) == 2
    assert queue[2][0] == c["型号键"]
    key = a["型号键"]
    assert makers.candidates(rows, {key:NOW.isoformat()})[-1][0] == key
    fresh = {"fresh":{key:[sample(a)]}, "pending":{}}
    state = makers.reconcile(rows, {}, fresh, NOW)
    assert key in state["history"]
    failed = {"fresh":{}, "pending":{key:"unavailable"}}
    assert key in makers.reconcile(rows, state, failed, NOW+timedelta(days=1))["proofs"]
    assert key not in makers.reconcile(rows, state, failed, NOW+timedelta(days=31))["proofs"]
    failed["pending"][key] = "unconfirmed"
    assert key not in makers.reconcile(rows, state, failed, NOW)["proofs"]
    for invalid in [{"url":"https://www.honor.com.evil.example/"}, {"variants":["16+invalid"]},
                    {"fields":{"电池":"可疑"}}, {"sha256":"bad"}, {"model":"荣耀X70"}]:
        with pytest.raises(ValueError):
            makers.validate({"fresh":{key:[dict(sample(a), **invalid)]}, "pending":{}}, NOW)
    monkeypatch.setitem(makers.SETTINGS, "maxSeconds", 0)
    fetch = Mock()
    assert set(makers.collect(rows, {}, fetch, NOW)["pending"].values()) == {"budget"}
    fetch.assert_not_called()


def test_width_is_recovered_only_from_matching_archived_id_and_version():
    row = item()
    archive = Mock()
    archive.source.return_value = ("data/old.json", dict(item(size="16+512"), 机身宽度="69mm"))
    assert not archive_width(row, archive)
    archive.source.return_value = ("data/old.json", dict(item(), 机身宽度="71.5 mm"))
    assert archive_width(row, archive) and row["机身宽度"] == "71.5 mm"
    assert not archive_width(row, archive)
    assert not archive_width(dict(item(),数据来源="CNMO"), archive)
    assert not archive_width(item(size=""), archive)
    assert derive_body_width({"机身尺寸":"152.1×71×8.15mm"}) == "71 mm"
    assert not derive_body_width({"机身尺寸":"6.7 英寸，厚 7.2mm"})
    assert not derive_body_width({"机身尺寸":"×7.94mm"})
    assert derive_body_width({"机身宽度":"5G版 72.1毫米"}) == "72.1 mm"


def test_offline_batch_distinguishes_sales_pages_and_preserves_disagreements():
    from phone_observations import observe, load_catalog
    one = item("三星Galaxy S24", "8+256", "三星")
    two = item("三星Galaxy S24", "12+256", "三星")
    family = one["型号键"]
    urls = makers.eligible_urls("三星", "三星Galaxy S24")
    a = dict(sample(one), url=urls[0], variants=["12+256"])
    b = dict(sample(two), url=urls[1], variants=["8+256"])
    batch = {"fresh": {}, "pending": {x["url"]:"budget" for x in load_catalog().values()},
             "manufacturer":{"fresh":{family:[a,b]}, "pending":{}}}
    fetch = Mock(side_effect=AssertionError("network access"))
    result = observe([one,two],None,NOW,fetch=fetch,collected=batch)
    assert annotate([one,two], result["manufacturer"]["proofs"])["SKU"] == 2
    assert one["_官网核验"]["url"] == urls[1] and two["_官网核验"]["url"] == urls[0]
    assert one["验证状态"] == two["验证状态"] == "单源"
    assert not assess(item("三星Galaxy S24","","三星"),a)
    annotate([one,two],{family:[a,dict(b,variants=["12+256"])]})
    assert "_官网核验" not in two and "_官网核验" not in one
    fetch.assert_not_called()
