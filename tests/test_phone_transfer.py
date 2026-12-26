import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from phone_priority import candidates
from merge_phones import model_key, model_storage_signature, capacity_values, norm_rows


def test_raw_market_channels_do_not_cross_during_normalization():
    with mock.patch.object(sys, "argv", ["crawl.py"]):
        import crawl_zol
        import crawl_cnmo
        import crawl_pconline
    for crawler, source in ((crawl_zol,"中关村在线"),(crawl_cnmo,"CNMO"),(crawl_pconline,"太平洋电脑网")):
        for prices, expected in (({"价格":"6999"}, "6999"), ({"参考报价":"6999"}, "6999"), ({}, "")):
            raw = {"型号":"手机甲(8GB/128GB)", "电商报价":"￥4,998.00", "首发价":"7999", **prices}
            for candidate in (raw, crawler.normalize_phone_fields(raw)):
                row, = norm_rows([candidate], source)
                assert row["_source_record"]["price"] == expected
                assert row.get("价格", "") == expected
                assert row["首发价"] == "7999"
                assert "4,998" in row["电商最低报价"]


def test_version_and_network_generations_are_separate():
    assert model_key({"型号":"A(4G)"}) != model_key({"型号":"A(5G)"})
    assert not model_storage_signature({"型号":"A(5G)"})
    assert capacity_values("256GB UFS 4.0 不支持容量扩展") == {256}
    assert capacity_values("256GB|MicroSD卡|1TB") == {256}


def test_ranked_repair_retains_new_phones_and_bounds_rechecks(tmp_path):
    baseline = tmp_path / "latest.json"
    payload = [{"型号":"手机甲", "版本键":"a", "上市时间":"2025",
                "来源记录":[{"source":"CNMO","id":"11","url":"https://product.cnmo.com/cell_phone/index11.shtml"}]},
               {"型号":"手机乙", "版本键":"b", "上市时间":"2026", "来源记录":[]}]
    baseline.write_text(json.dumps(payload))
    (tmp_path / "phone-gaps.json").write_text(json.dumps({"schema":1,"gaps":[{"key":"a","selected":True}]}))
    phones = [{"name":"手机丙","id":"13"},{"name":"手机乙","id":"12"},{"name":"手机甲","id":"11"}]
    assert [p["id"] for p in candidates(phones,{"11"},"CNMO",3,baseline)] == ["11","13","12"]
    assert [p["id"] for p in candidates(phones,{"11","12"},"CNMO",3,baseline)] == ["11","13"]
    with mock.patch.dict("os.environ", {"PHONE_PRIORITY_BASELINE":""}):
        assert candidates(phones,{"11"},"CNMO",3) == phones[:2]


def test_cnb_schedule_and_manual_use_same_verification():
    config = yaml.safe_load((ROOT/".cnb.yml").read_text(encoding="utf-8"))["main"]
    pipeline = [jobs[0] for name,jobs in config.items() if name == "api_trigger" or name.startswith("crontab:")]
    assert len(pipeline) == 2
    for job in pipeline:
        scripts = "\n".join(stage.get("script","") for stage in job["stages"])
        markers = ["export PHONE_PRIORITY_BASELINE=", "python scripts/merge_phones.py",
                   "python scripts/preserve_publish_baseline.py", "python scripts/verify_publish_superset.py",
                   "python scripts/phone_observations.py", "python scripts/phone_manifest.py",
                   "node scripts/check_phone_pages.js site --report", "python scripts/publish_github_release.py",
                   "python scripts/prepare_cnb_pages.py --site site --verify-url"]
        indexes = [scripts.index(marker) for marker in markers]
        assert indexes == sorted(indexes)


def test_cnb_rechecks_same_site_before_proxy_cleanup_and_state_push():
    expected = json.loads((ROOT / "tests/fixtures/cnb_baseline.json").read_bytes())["verifyUrl"]
    config = yaml.safe_load((ROOT / ".cnb.yml").read_text(encoding="utf-8"))["main"]
    for name, jobs in config.items():
        if name != "api_trigger" and not name.startswith("crontab:"):
            continue
        stages = jobs[0]["stages"]
        names = [stage["name"] for stage in stages]
        assert names.index("线上验收") < names.index("清理代理环境") < names.index("回推增量状态")
        script = stages[names.index("线上验收")]["script"]
        check = "scripts/prepare_cnb_pages.py --site site --verify-url " + expected
        assert script.count(check) == 2
        for direct, enabled, fallback, passed, calls in [
            (0, "false", 1, True, 1), (1, "true", 0, True, 2),
            (1, "false", 0, False, 1), (1, "true", 1, False, 2),
        ]:
            mock_script = script.replace(". /tmp/proxy.sh", f"PROXY_ENABLED={enabled}; HTTPS_PROXY=http://127.0.0.1:7890")
            mocks = f"""
            attempt=0
            python() {{
                echo "checking $*"
                attempt=$((attempt + 1))
                if [ "$attempt" = 1 ]; then return {direct}; fi
                return {fallback}
            }}
            """
            run = subprocess.run(["sh", "-c", mocks + mock_script], capture_output=True, timeout=10)
            assert (run.returncode == 0) == passed
            assert run.stdout.count(("checking " + check).encode()) == calls


def test_catalogue_lock_and_filter_cases():
    subprocess.run(["node", "tests/phone_core.test.js"], cwd=ROOT, check=True, timeout=30)
