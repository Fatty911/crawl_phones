import re
from collections import defaultdict

from merge_phones import (
    REPORT_FIELDS, SOURCE_HOSTS, _strip_residue, classify_source_agreement,
    comparison_status, disagreement_text, field_evidence, is_validation_missing, missing_reading, version_key,
)
from phone_archive import context_key


_RAW = "_历史核验原文"
_NAMES = "|".join(map(re.escape, SOURCE_HOSTS))
_FIELDS = "|".join(map(re.escape, REPORT_FIELDS))
_MISSING = re.compile(rf"({_NAMES})缺失({_FIELDS})")
_BLOCK = re.compile(
    rf"；(?=(?:{_NAMES})缺失|(?!(?:前置视频|后置视频)[:：])(?:{_FIELDS})[:：]|"
    r"[^；:：]{1,32}[:：]\s*[^；;=]{1,32}=)"
)
_PAIR = re.compile(r"[;；]\s*(?=[^;；=\s]{1,32}=)")


def parse_observations(text, sources):
    rows = {name: {} for name in sources}
    missing, uncertain, seen = defaultdict(set), [], set()
    blocks = [chunk.strip() for chunk in _BLOCK.split(text)]
    for block in blocks:
        absent = _MISSING.fullmatch(block)
        if absent and absent[1] in rows:
            missing[absent[1]].add(absent[2])
    for block in blocks:
        absent = _MISSING.fullmatch(block)
        if absent and absent[1] in rows:
            continue
        match = re.fullmatch(rf"({_FIELDS})[:：]\s*(.+)", block, re.S)
        if not match or match[1] in seen:
            uncertain.append(block)
            continue
        field, payload = match.groups()
        seen.add(field)
        values = {}
        for part in _PAIR.split(payload):
            name, sep, value = part.partition("=")
            name = name.strip()
            value = _strip_residue(value.strip())
            if not sep or name not in rows or name in values or not value:
                break
            values[name] = value
        else:
            if len(values) >= 2 and all((name in values) != (field in missing[name]) for name in rows):
                for name, value in values.items():
                    if missing_reading(field, value):
                        missing[name].add(field)
                    else:
                        rows[name][field] = value
                continue
        uncertain.append(block)
    return rows, {name: sorted(items) for name, items in missing.items() if items}, uncertain


def reassess_structured(row, sources):
    existing = row['字段证据']
    originals = row.get('_原分源证据', existing)
    readings = {s: {} for s in sources}
    retained = {}
    for field, item in originals.items():
        if field not in REPORT_FIELDS:
            retained[field] = item
            continue
        values = item.get('值', {})
        raw = item.get('原值', {})
        if not isinstance(values, dict) or not isinstance(raw, dict) or (values.keys() | raw.keys()) - readings.keys():
            retained[field] = {'状态': '待核', '值': {'来源': '无法确认原始来源'}}
            continue
        for source in values.keys() | raw.keys():
            value = raw.get(source) or values.get(source)
            if not missing_reading(field, value):
                readings[source][field] = value
                if field == '摄像头参数' and source in raw and values.get(source):
                    readings[source]['摄像头像素明细'] = values[source]
        if item.get('状态') in ('冲突', '待核') and sum(field in r for r in readings.values()) < 2:
            retained[field] = {'状态': '待核', '值': values or {'来源': '缺少原始值'}}
    notes = field_evidence(readings)
    status, _ = classify_source_agreement(readings, notes)
    notes.update(retained)
    for field in ('版本核对', '待核报价'):
        if field in existing:
            notes[field] = existing[field]
    if status.endswith('一致') and any(n.get('状态') in ('冲突', '待核') for n in notes.values()):
        status = '多源未校验'
    row.setdefault('_原分源证据', originals)
    row.setdefault('_原分源说明', row.get('交叉验证差异', '-'))
    row['验证状态'] = status
    row['交叉验证差异'] = disagreement_text(notes)
    row['字段证据'] = notes
    row['补抓字段'] = [k for k, n in notes.items() if n['状态'] != '一致']


def reassess(row, archive=None):
    original = row.get(_RAW)
    existing = row['字段证据']
    sources = str(row.get('数据来源') or '').split('+')
    if (len(set(sources)) != len(sources) or not 2 <= len(sources) <= 3
            or not set(sources) <= SOURCE_HOSTS.keys()):
        return
    if not original:
        if existing.keys() & set(REPORT_FIELDS):
            if row.get('沿用基线', True):
                reassess_structured(row, sources)
            return
        if row.get('验证状态') not in ('双源差异', '三源差异', '多源未校验', '双源一致', '三源一致'):
            return
        original = row.get('交叉验证差异')
        if '版本核对' in existing and original == disagreement_text(existing):
            original = None
    if not isinstance(original, str) or is_validation_missing(original):
        if not existing.keys() - {'版本核对', '待核报价', '历史判定'}:
            row['字段证据'] = {**existing, '历史判定': {'状态': '未复核', '值': {'旧版': '未保留分源原值，沿用原发布结论'}}}
        return
    readings, missing, uncertain = parse_observations(original, sources)
    if uncertain and archive:
        restored = archive.original_report(row, original)
        if restored:
            candidate = parse_observations(restored, sources)
            if not candidate[2]:
                row['_缺损原文'] = original
                original, (readings, missing, uncertain) = restored, candidate
    notes = {k: v for k, v in field_evidence(readings).items() if v['值']}
    if missing:
        notes['未提供的字段'] = {'状态': '缺失', '值': {s: '、'.join(v) for s, v in missing.items()}}
    if uncertain:
        notes['历史记录'] = {'状态': '待核', '值': {'未完整分源': '；'.join(uncertain)}}
    if not notes:
        return
    status, _ = classify_source_agreement(readings, notes)
    if status.endswith('一致') and '版本核对' in existing:
        status = '多源未校验'
    supplemental = row.get('_档案补证') or {}
    pending_archive = '历史档案' in existing
    if supplemental and (supplemental.get('版本') != version_key(row)
                         or supplemental.get('绑定') != context_key(row, readings)):
        pending_archive = True
        supplemental = {}
        row.pop('_档案补证', None)
    if not supplemental and archive and any(readings.values()):
        supplemental = archive.supplement(row, readings)
        pending_archive = pending_archive or supplemental is None
    if pending_archive and not supplemental:
        notes['历史档案'] = {'状态': '待核', '值': {'来源': '暂无可绑定的归档证据'}}
        if status.endswith('一致'):
            status = '多源未校验'
    if supplemental:
        row['_档案补证'] = supplemental
        for field, values in supplemental['规格'].items():
            state = comparison_status(field, values['中关村在线'], values['CNMO'])
            notes['历史' + field] = {'状态': state, '值': values}
            if state in ('冲突', '待核'):
                status = '双源差异'
    for key in ('版本核对', '待核报价'):
        if key in existing:
            notes[key] = existing[key]
    remaining = disagreement_text(notes)
    if status == '多源未校验' and remaining == '-' and any(readings.values()):
        remaining = '缺少同口径核心参数：' + _strip_residue(original)
    row[_RAW] = original
    row['验证状态'] = status
    row['交叉验证差异'] = remaining
    row['字段证据'] = notes
    row['补抓字段'] = list(dict.fromkeys([
        *(field for field in row['补抓字段'] if notes.get(field, {}).get('状态') != '一致'),
        *(field for field, note in notes.items() if note['状态'] in ('冲突', '待核', '互补')),
        *(field for fields in missing.values() for field in fields),
    ]))
