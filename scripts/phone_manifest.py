from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from prepare_cnb_pages import phone_inventory


def build(site, date, provenance=None):
    datetime.strptime(date, "%Y%m%d")
    data = Path(site) / "data"
    rows = json.loads((data / "latest.json").read_bytes())
    states = Counter(row.get("验证状态") for row in rows)
    counts = {name: sum(name in row.get("数据来源", "").split("+") for row in rows)
              for name in ("中关村在线", "太平洋电脑网", "CNMO")}
    counts.update({key: states[key] for key in ("单源", "双源一致", "三源一致", "双源差异", "三源差异", "多源未校验")})
    files = {"latestJson": "data/latest.json", "latestCsv": f"data/merged_phones_{date}.csv",
             "observations": "data/phone_observations.json"}
    if (data / "merge_evidence_report.json").exists():
        files["mergeEvidenceReport"] = "data/merge_evidence_report.json"
    manifest = {"date": date, "updatedAt": datetime.now(timezone.utc).isoformat(), "rowCount": len(rows),
                "sourceCounts": counts, "files": files,
                "retainedRows": sum(row.get("沿用基线") is True for row in rows)}
    if provenance:
        batch = json.loads(Path(provenance).read_bytes())
        if batch.keys() & manifest.keys():
            raise ValueError("provenance cannot replace inventory")
        manifest.update(batch)
    (data / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    phone_inventory(site)
    print(manifest)


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], *sys.argv[3:])
