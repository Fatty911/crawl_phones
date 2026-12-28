from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import aws_phone_collect as worker
import aws_phone_runner as runner
import phone_batch as batch
from phone_observations import load_catalog, observe


TAG = "aws-raw-20261201T190000Z"
SHA = "a" * 40


def example():
    return {"zol": [{"id": "13", "型号": "测试手机", "source": "中关村在线",
                     "url": "https://detail.zol.com.cn/cell_phone/index13.shtml",
                     "crawl_time": "2026-12-02T03:00:09"}],
            "cnmo": [], "pconline": [],
            "oem": {"fresh": {}, "pending": {item["url"]: "budget" for item in load_catalog().values()}}}


def test_sealed_artifacts_are_exact_and_exclude_private_state(tmp_path):
    (tmp_path / "cursor.json").write_text("private")
    digest = batch.seal(tmp_path, TAG, SHA, "debug", example(), {"cnmo": 10, "zol": 0, "pconline": 124})
    meta = batch.check(tmp_path, TAG, digest, SHA)
    assert meta["counts"] == {"zol": 1, "cnmo": 0, "pconline": 0}
    assert batch.result_tag(TAG) == "cnb-data-20261201T190000Z-aws"
    api = Mock()
    api.get_release.return_value = None
    api.request.return_value = {"id": 1, "draft": True, "prerelease": True, "target_commitish": SHA, "assets": []}
    runner.upload(api, tmp_path, meta)
    assert {call.args[1] for call in api.upload.call_args_list} == {
        "zol.json", "pconline.json", "cnmo.json", "oem.json", "aws-raw-manifest.json"}
    for tag, expected, sha in [(TAG, "0"*64, SHA), (TAG, digest, "b"*40), ("../tag", digest, SHA)]:
        with pytest.raises(ValueError):
            batch.check(tmp_path, tag, expected, sha)
    (tmp_path / "zol.json").write_text("[]")
    with pytest.raises(ValueError):
        batch.check(tmp_path, TAG, digest, SHA)


@pytest.mark.parametrize("change", [{"crawl_time": "2026-11-01"}, {"source": "CNMO"}, {"url": "https://invalid.invalid/"}, {"id": "../1"}])
def test_reject_stale_or_wrong_source(change):
    with pytest.raises(ValueError):
        batch.validate_rows("zol", [dict(example()["zol"][0], **change)], TAG, "debug")


def test_no_worker_cache_replayed_as_a_new_observation(tmp_path, monkeypatch):
    args = {"mode": "debug", "tag": TAG, "state": {"zol": {"progress": {}, "cache": {"13": example()["zol"][0]}}}}
    execute = Mock(return_value=Mock(returncode=10))
    monkeypatch.setattr(worker.subprocess, "run", execute)
    assert worker.source_batch(tmp_path, "zol", args) == ([], 10, {})
    command = execute.call_args.args[0]
    assert command[command.index("--step")+1] == "1" and "--incremental" in command
    data = example()
    data["zol"] = []
    with pytest.raises(ValueError, match="primary"):
        batch.seal(tmp_path, TAG, SHA, "debug", data, dict.fromkeys(batch.SOURCES, 10))


def test_duplicate_and_stale_batches_rejected():
    now = datetime.now(timezone.utc)
    tag = (now - timedelta(minutes=5)).strftime(batch.FORMAT)
    batch.verify_order(tag, {"date": "20200101"})
    for other in [tag, (now + timedelta(days=1)).strftime(batch.FORMAT)]:
        with pytest.raises(ValueError):
            batch.verify_order(other, {"awsRawRelease": tag, "date": "20200101"})


def test_clean_checkout_midnight_and_final_source_guards(tmp_path, monkeypatch):
    import merge_phones
    data = tmp_path / "data"
    inputs = example()
    inputs["zol"][0]["电池"] = "5000mAh"
    cnmo = {"型号": "测试手机乙", "电池": "5600mAh", "价格": "¥3,999", "id": "27"}
    inputs["cnmo"] = [cnmo, dict(cnmo, id="28", 上市时间="2099年1月")]
    for key in batch.SOURCES:
        (tmp_path / (key + ".json")).write_bytes(batch.encode(inputs[key]))
    day = batch.stage_sources(tmp_path, TAG, data)
    assert day == "20261202"
    assert (data / "pconline_phones_20261202.json").read_text() == "[]"
    monkeypatch.setattr(merge_phones, "ROOT", str(tmp_path))
    monkeypatch.setenv("MERGE_DATE", day)
    raw = merge_phones.load_all("data/cnmo_phones_*.json")
    valid, = merge_phones.guard_publish_rows(merge_phones.norm_rows(raw, "CNMO"), source="CNMO")
    assert valid["价格"] == "3999" and valid["手机ID"] == "27"
    merge_phones.main()
    assert (data / "merged_phones_20261202.json").is_file()
    with pytest.raises(ValueError, match="staged"):
        batch.stage_sources(tmp_path, TAG, data)


def test_offline_manufacturer_validation_has_no_network_fallback():
    fetch = Mock(side_effect=AssertionError("platform network request"))
    data = example()["oem"]
    now = datetime.now(timezone.utc)
    assert observe([], None, now, fetch=fetch, collected=data)["pending"] == data["pending"]
    data["pending"]["https://example.org"] = "unavailable"
    with pytest.raises(ValueError):
        observe([], None, now, fetch=fetch, collected=data)
    fetch.assert_not_called()


def test_mihomo_and_process_boundary():
    rules = [{"type": "Match", "proxy": "airport"}]
    proxies = {"airport": {"type": "Fallback", "now": "node", "all": ["node"]},
               "node": {"type": "Vless", "alive": True}, "DIRECT": {"type": "Direct", "alive": True}}
    worker.verify_route(rules, proxies)
    with pytest.raises(RuntimeError):
        worker.verify_route([{"type": "RuleSet", "proxy": "DIRECT"}, *rules], proxies)
    proxies["airport"]["all"].append("DIRECT")
    with pytest.raises(RuntimeError):
        worker.verify_route(rules, proxies)
    command = runner.isolated_command("production")
    assert {"--property=DynamicUser=yes", "--property=IPAddressDeny=any", "--property=IPAddressAllow=localhost",
            "--property=ProtectHome=yes"} <= set(command)
    assert batch.CONFIG["proxy"] == "http://127.0.0.1:7890"
    assert list(batch.SOURCES) == batch.CONFIG["sources"]


def test_collection_timer_randomizes_each_beijing_morning_without_night_catchup():
    lines = (ROOT / "deploy/crawl-phones-aws.timer").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("OnCalendar=")] == [
        "OnCalendar=*-*-02,17 09:30:00 Asia/Shanghai"
    ]
    assert "RandomizedDelaySec=1h" in lines
    assert "FixedRandomDelay=false" in lines
    assert "AccuracySec=1us" in lines
    assert "Persistent=false" in lines


def test_interrupted_mirror_is_retried_without_collection(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "MIRROR", tmp_path / "mirror.json")
    monkeypatch.setattr(runner, "PENDING", tmp_path / "pending")
    monkeypatch.setattr(runner, "collect", Mock(side_effect=AssertionError("unexpected collection")))
    monkeypatch.setattr(runner, "select_release", Mock(return_value={"tag_name": batch.result_tag(TAG)}))
    cnb = Mock(side_effect=[TimeoutError(), {"sn": "cnb-test"}, {"status": "running"}, {"status": "success"}])
    monkeypatch.setattr(runner, "cnb", cnb)
    runner.save_delivery({"tag": TAG, "attempts": 0})
    with pytest.raises(SystemExit) as error:
        runner.transfer(None, "production", True)
    assert error.value.code == 75 and runner.MIRROR.exists()
    runner.transfer(None, "production", True)
    assert json.loads(runner.MIRROR.read_bytes())["sn"] == "cnb-test"
    runner.transfer(None, "production", True)
    assert runner.MIRROR.exists()
    runner.transfer(None, "production", True)
    assert not runner.MIRROR.exists()
    assert [call.args[0] for call in cnb.call_args_list] == ["start", "start", "status/cnb-test", "status/cnb-test"]
    assert "--resume-only" in (ROOT / "deploy/crawl-phones-retry.service").read_text()


def test_expired_batch_is_retained_without_blocking_next_scheduled_run(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "STATE", tmp_path)
    monkeypatch.setattr(runner, "CURSOR", tmp_path / "cursor.json")
    monkeypatch.setattr(runner, "MIRROR", tmp_path / "mirror.json")
    monkeypatch.setattr(runner, "PENDING", tmp_path / "pending")
    runner.CURSOR.write_text("original")
    runner.PENDING.mkdir()
    old = (datetime.now(timezone.utc) - timedelta(days=15)).strftime(batch.FORMAT)
    (runner.PENDING / batch.MANIFEST).write_bytes(batch.encode({"tag": old}))
    runner.expire_pending(batch.start_time(old) + timedelta(hours=1))
    assert runner.PENDING.is_dir()
    collect = Mock()
    monkeypatch.setattr(runner, "collect", collect)
    runner.transfer(None, "production", True)
    assert not collect.called and (tmp_path / ("expired-" + old) / batch.MANIFEST).is_file()
    assert runner.CURSOR.read_text() == "original"
    runner.transfer(None, "production", False)
    collect.assert_called_once_with(None, "production")
