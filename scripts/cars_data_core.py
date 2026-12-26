"""Portable, dependency-free primitives for independently released vehicle catalogues."""

from collections import Counter
from datetime import date, datetime
import hashlib
import re


def validate_batch(value, *, prefix=""):
    if not isinstance(value, str) or not value.startswith(prefix):
        raise ValueError("invalid batch prefix")
    timestamp = value.removeprefix(prefix)
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", timestamp):
        raise ValueError("expected UTC batch YYYYMMDDTHHMMSSZ")
    datetime.strptime(timestamp, "%Y%m%dT%H%M%SZ")


def validate_producer(commit):
    if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("producer commit must be a full Git SHA")


def asset_info(body, max_bytes):
    if not 0 < len(body) <= max_bytes:
        raise ValueError("asset empty or exceeds size limit")
    return {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}


def stream_digest(source):
    digest = hashlib.sha256()
    size = 0
    while block := source.read(1024 * 1024):
        digest.update(block)
        size += len(block)
    return digest.hexdigest(), size


def pending_batches(batches, current):
    """Order immutable batch IDs by collection time. Require an observed anchor."""
    if current not in batches:
        raise ValueError("published baseline missing from batch inventory")
    return [batch for batch in sorted(batches) if batch > current]


def group_counts(rows, *, classify, weight=None, partition=None):
    """Count members within exact groups in one pass.

    classify(row) returns a normalized (group, member) pair or None to skip.
    Only eligible rows need a weight. Each contributes one by default, or a
    positive integer from weight(row). Nonpositive counts create no groups.

    Return a member Counter per group. With partition(row), return a pair
    (groups, breakdown) where breakdown[group][partition_key] counts the
    same members using only contributing rows with that key.
    """
    groups = {}
    breakdown = {}
    for row in rows:
        pair = classify(row)
        if pair is None:
            continue
        group, member = pair
        count = 1 if weight is None else weight(row)
        if type(count) is not int:
            raise ValueError("expected an integer count")
        if count <= 0:
            continue
        if group not in groups:
            groups[group] = Counter()
        groups[group][member] += count
        if partition is not None:
            key = partition(row)
            parts = breakdown.setdefault(group, {})
            if key not in parts:
                parts[key] = Counter()
            parts[key][member] += count
    return groups if partition is None else (groups, breakdown)


def resolve_availability(facts, target, *, classify):
    """Resolve one member of a group from adapter-classified facts.

    classify(fact) returns (key, state) or None to skip. A None key denotes
    the whole group and can only veto. An applicable 'absent' wins, followed
    by 'optional' and then 'standard'. No recognized evidence returns None.
    """
    result = None
    for fact in facts:
        evidence = classify(fact)
        if evidence is None:
            continue
        key, state = evidence
        if state == "absent" and (key is None or key == target):
            return "absent"
        if key is None or key != target:
            continue
        if state == "optional" or (state == "standard" and result is None):
            result = state
    return result


def _valid_day(day):
    try:
        return isinstance(day, str) and date.fromisoformat(day).isoformat() == day
    except ValueError:
        return False


def _dated_fields(items, batch, batch_day):
    """Keep one agreed record per field, even when multiple aliases report it."""
    fields = {}
    for field, day, value in items:
        if not isinstance(field, str) or not field.strip() or value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if day is None:
            day = batch_day
        elif not _valid_day(day) or day > batch_day:
            continue
        record = [day, batch, value]
        if field not in fields:
            fields[field] = record
        elif fields[field] != record:
            fields[field] = None
    return fields


def merge_dated_observations(history, rows, *, batch, batch_day, identity, observations, prefix=""):
    """Return an updated identity -> field -> [day, batch, value] mapping.

    Adapters supply the batch's local ISO day, a source-scoped identity (None
    to skip), and observations(row) yielding (field, ISO day or None, value).
    None dates explicitly use the batch day. Emit only normalized, eligible
    facts and keep dependent values together as one field. Treat inputs and
    unchanged records as immutable.

    Skip repeated identities and conflicting aliases. Replacement requires a
    newer batch and a nondecreasing day. A changed same-batch replay fails.
    """
    validate_batch(batch, prefix=prefix)
    if not _valid_day(batch_day):
        raise ValueError("invalid batch day")

    unique = {}
    for row in rows:
        key = identity(row)
        if key is None or key == "":
            continue
        unique[key] = None if key in unique else row

    result = dict(history)
    validated_batches = {batch}
    for key, row in unique.items():
        if row is None:
            continue
        previous = history.get(key, {})
        updates = {}
        for field, record in _dated_fields(observations(row), batch, batch_day).items():
            if record is None:
                continue
            if field in previous:
                prior = previous[field]
                if (not isinstance(prior, list) or len(prior) != 3
                        or not _valid_day(prior[0]) or not isinstance(prior[1], str)):
                    raise ValueError("invalid observation history")
                prior_day, prior_batch, _ = prior
                if prior_batch not in validated_batches:
                    validate_batch(prior_batch, prefix=prefix)
                    validated_batches.add(prior_batch)
                if batch == prior_batch and record != prior:
                    raise ValueError("inconsistent observation in same batch")
                if batch <= prior_batch or record[0] < prior_day:
                    continue
            updates[field] = record
        if updates:
            result[key] = {**previous, **updates}
    return result


def check_partition(groups, count):
    """Every source observation must survive in exactly one published group."""
    error = "merge lineage is not an exact partition of original observations"
    if type(count) is not int or count < 0:
        raise ValueError(error)
    # Dense input positions need one byte each, even for large vehicle catalogues.
    seen = bytearray(count)
    for group in groups:
        for index in group:
            if type(index) is not int or not 0 <= index < count or seen[index]:
                raise ValueError(error)
            seen[index] = 1
    if 0 in seen:
        raise ValueError(error)


def match_unique_rows(baseline, incoming, *, bucket, compatible, identity):
    """Return (incoming row, baseline row or None) in incoming order.

    The adapter supplies a bucket for either row, a stable baseline identity
    and compatible(base, row) for pairs in the same bucket. Both keys must
    be hashable. None or an empty string makes a row ineligible.

    A match requires one compatible base and no other claim on its identity,
    including claims by rows with several choices. Decide the whole batch
    before the caller enriches any base or appends unmatched rows.
    """
    groups = {}
    for base in baseline:
        key = bucket(base)
        if key is None or key == "":
            continue
        target = identity(base)
        if target is not None and target != "":
            groups.setdefault(key, []).append((target, base))

    unique = {}
    choices = []
    for row in incoming:
        choice = None
        count = 0
        for target, base in groups.get(bucket(row), ()):
            if compatible(base, row):
                unique[target] = None if target in unique else base
                count += 1
                choice = target
        choices.append((row, choice if count == 1 else None))

    return [(row, unique.get(choice)) for row, choice in choices]


def merge_partial(baseline, incoming, *, identity, enrich):
    """Preserve order and multiplicity. Market adapters decide whether a match is safe.

    The caller supplies immutable inputs. An enrichment returns a replacement and
    whether it changed, or None for a conflict. Missing keys never imply deletion.
    """
    if not baseline or not incoming:
        raise ValueError("partial publication needs a nonempty baseline and observations")
    baseline_keys = [identity(row) for row in baseline]
    counts = Counter(baseline_keys)
    positions = {key: index for index, key in enumerate(baseline_keys)}
    incoming_keys = [identity(row) for row in incoming]
    if len(set(incoming_keys)) != len(incoming_keys):
        raise ValueError("candidate input contains duplicate identities")
    result = list(baseline)
    stats = {
        "baseline_rows": len(result),
        "candidate_input_rows": len(incoming),
        "candidate_added": 0,
        "candidate_enriched": 0,
        "ambiguous_baseline_matches": 0,
    }
    for key, row in zip(incoming_keys, incoming):
        if key not in positions:
            result.append(row)
            stats["candidate_added"] += 1
            continue
        index = positions[key]
        replacement = enrich(result[index], row) if counts[key] == 1 else None
        if replacement is None:
            stats["ambiguous_baseline_matches"] += 1
            continue
        updated, changed = replacement
        if identity(updated) != key:
            raise ValueError("partial enrichment changed a published identity")
        result[index] = updated
        stats["candidate_enriched"] += int(changed)
    stats["candidate_output_rows"] = len(result)
    return result, stats
