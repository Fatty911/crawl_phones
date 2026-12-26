// The release tool embeds this block in each site's existing JavaScript bundle.
const CarsCore = (() => {
  function groupEvidence(facts, keyOf, scopeOf) {
    const groups = new Map();
    const byScope = new Map();
    for (const fact of facts) {
      const key = keyOf(fact);
      const scope = scopeOf(fact);
      if (!byScope.has(scope)) byScope.set(scope, new Set());
      byScope.get(scope).add(key);
      if (!groups.has(key)) groups.set(key, new Set());
      groups.get(key).add(fact.source);
    }
    return { groups, byScope };
  }

  function hasConflict(byScope) {
    return Array.from(byScope.values()).some(values => values.size > 1);
  }

  // Resolve one member of a group. classify(fact) returns [key, state] or
  // null to skip. A null key denotes the whole group and can only veto.
  // Keep optional qualification on mixed reports. No evidence returns null.
  function resolveAvailability(facts, target, classify) {
    let result = null;
    for (const fact of facts) {
      const evidence = classify(fact);
      if (evidence == null) continue;
      const [key, state] = evidence;
      if (state === 'absent' && (key === null || key === target)) return 'absent';
      if (key == null || key !== target) continue;
      if (state === 'optional' || (state === 'standard' && result === null)) result = state;
    }
    return result;
  }

  // Adapters supply eligible candidates and their scoped keys. Keep collisions
  // distinct from absent keys so a lookup can reject an ambiguous fallback.
  function uniqueIndex(candidates, keyOf) {
    const index = new Map();
    for (const candidate of candidates) {
      const key = keyOf(candidate);
      if (key == null || key === '') continue;
      index.set(key, index.has(key) ? null : candidate);
    }
    return index;
  }

  function withinBounds(values, lower, upper) {
    const min = String(lower ?? '').trim();
    const max = String(upper ?? '').trim();
    return Boolean(values && values.length && values.every(value =>
      (!min || value >= Number(min)) && (!max || value <= Number(max))));
  }

  // Assess ordered [key, rule] pairs. valuesOf returns comparable reports
  // as an array. Empty or missing reports go to allowMissing. Ordinary filters
  // go straight to matches(row, key, rule, undefined) and never count as checked.
  // Any failure returns null, even after earlier gaps have been recorded.
  function assessConditions(row, rules, {
    isCondition = () => true,
    applicable = () => true,
    valuesOf,
    allowMissing = () => true,
    matches,
  }) {
    const pending = [];
    let checked = 0;
    for (const [key, rule] of rules) {
      let values;
      if (isCondition(row, key, rule)) {
        if (!applicable(row, key, rule)) continue;
        values = valuesOf(row, key, rule);
        if (!values?.length) {
          if (!allowMissing(row, key, rule, values)) return null;
          pending.push(key);
          continue;
        }
        checked++;
      }
      if (!matches(row, key, rule, values)) return null;
    }
    return {pending, checked};
  }

  // assess(row) returns an assessConditions result or null. Keep input order
  // so callers can sort exact matches independently of the review list.
  function partitionMatches(rows, assess, {
    isReview = (_, {pending, checked}) => pending.length === 1 && checked > 0,
    project = (row, {pending}) => ({...row, pending}),
  } = {}) {
    const exact = [];
    const review = [];
    const gaps = [];
    for (const row of rows) {
      const result = assess(row);
      if (result == null) continue;
      if (!result.pending.length) exact.push(project(row, result));
      else if (isReview(row, result)) review.push(project(row, result));
      else gaps.push(result.pending);
    }
    return {exact, review, gaps};
  }

  // Filter one group's partition -> member -> count records. Only partitions
  // with surviving members contribute to the result. An empty subset is null.
  function subsetCounts(breakdown, {acceptPartition = () => true, acceptMember = () => true} = {}) {
    const partitions = [];
    const counts = Object.create(null);
    let total = 0;
    for (const [key, members] of Object.entries(breakdown)) {
      if (!acceptPartition(key)) continue;
      const before = total;
      for (const [member, count] of Object.entries(members)) {
        if (!acceptMember(member)) continue;
        if (!Number.isSafeInteger(count) || count <= 0) throw new RangeError('invalid member count');
        counts[member] = (counts[member] ?? 0) + count;
        total += count;
      }
      if (total > before) partitions.push(key);
    }
    if (!Number.isSafeInteger(total)) throw new RangeError('unsafe total count');
    return total ? {partitions, counts, total} : null;
  }

  // Preserve selected descriptors and their order. An empty search can keep
  // the selected fields available for editing filters.
  function populatedFields(fields, rows, hasValue, { keepWhenEmpty = false } = {}) {
    if (!rows.length && keepWhenEmpty) return fields.slice();
    return fields.filter(field => rows.some(row => hasValue(row, field)));
  }

  // Discover fields across reports without a predefined column list.
  // Check each original value before collapsing aliases across reports.
  function countReportedFields(reports, {
    fieldsOf = report => report,
    isPresent = value => value != null && value !== '',
    keyOf = key => key,
  } = {}) {
    const keys = new Set();
    for (const report of reports) {
      const fields = fieldsOf(report);
      if (fields == null) continue;
      for (const key of Object.keys(fields)) {
        if (isPresent(fields[key], key, report)) keys.add(keyOf(key, report));
      }
    }
    return keys.size;
  }

  // Build a sortRows comparator. Adapters apply direction and priority only
  // to present values. Two missing values tie so the next level can decide.
  function compareByValue(valueOf, compare, isPresent = value => value != null) {
    return (left, right, level) => {
      const a = valueOf(left, level);
      const b = valueOf(right, level);
      const hasA = Boolean(isPresent(a, level));
      const hasB = Boolean(isPresent(b, level));
      if (!hasA || !hasB) return Number(hasB) - Number(hasA);
      return compare(a, b, level);
    };
  }

  // identityOf returns {key, name}. Keep members in input order. Among all
  // values yielded by valuesOf(row), the first row with the best value under
  // compare represents the group. Unranked groups use their first row and
  // sort last. With no valuesOf, breakTies can order groups by name alone.
  function groupRows(rows, identityOf, {
    valuesOf, compare = (a, b) => a - b, isPresent = Number.isFinite, breakTies,
  } = {}) {
    const groups = new Map();
    for (const row of rows) {
      const {key, name} = identityOf(row);
      let group = groups.get(key);
      if (!group) {
        group = {key, name, rows: [], representative: row, rank: null, order: groups.size};
        groups.set(key, group);
      }
      group.rows.push(row);
      if (!valuesOf) continue;
      for (const value of valuesOf(row) ?? []) {
        if (value == null || !isPresent(value)) continue;
        if (group.rank === null || compare(value, group.rank) < 0) {
          group.rank = value;
          group.representative = row;
        }
      }
    }
    const list = Array.from(groups.values());
    if (!valuesOf && !breakTies) return list;
    const compareRank = compareByValue(group => group.rank, compare);
    return list.sort((a, b) => compareRank(a, b) || breakTies?.(a, b) || 0);
  }

  function sortRows(rows, levels, sourceCount, compare, sourceField) {
    const bySource = levels.find(level => level.field === sourceField);
    const counts = new Map();
    if (bySource || !levels.length) {
      for (const row of rows) counts.set(row, sourceCount(row));
    }
    return rows.slice().sort((left, right) => {
      if (bySource || !levels.length) {
        const delta = counts.get(left) - counts.get(right);
        if (delta) return bySource?.dir === 'asc' ? delta : -delta;
      }
      for (const level of levels) {
        if (level.field === sourceField) continue;
        const order = compare(left, right, level);
        if (order) return order;
      }
      return 0;
    });
  }

  const groupEnds = { '(': ')）', '（': ')）', '[': ']］', '［': ']］', '【': '】' };

  // Adapters can add boundaries using offsets in the decoded text. Never
  // delegate characters inside a group, even when separators are nested.
  function splitEnumList(report, extraBoundary) {
    const text = report.replace(/／/g, '/').replace(/＋/g, '+')
      .replace(/＆|&amp;/gi, '&').replace(/&nbsp;/gi, ' ');
    const parts = [];
    const closers = [];
    let start = 0;
    for (let index = 0; index < text.length; index++) {
      const ch = text[index];
      if (groupEnds[ch]) {
        closers.push(groupEnds[ch]);
        continue;
      }
      if (')）]］】'.includes(ch)) {
        if (closers.at(-1)?.includes(ch)) closers.pop();
        continue;
      }
      if (closers.length) continue;
      const boundary = /[、，;；\n]/.test(ch)
        || (ch === ',' && !(/\d/.test(text[index - 1]) && /\d/.test(text[index + 1])))
        || (ch === '/' && (/\s/.test(text[index - 1]) || /\s/.test(text[index + 1])))
        || (extraBoundary && extraBoundary(ch, text, start, index));
      if (boundary) {
        parts.push(text.slice(start, index).trim());
        start = index + 1;
      }
    }
    parts.push(text.slice(start).trim());
    return parts.filter(Boolean);
  }

  function enumMembers(reports, split, normalize) {
    const terms = new Set();
    for (const report of reports) {
      for (const part of split(report)) {
        const facets = normalize(part, report);
        for (const facet of Array.isArray(facets) ? facets : [facets]) {
          if (typeof facet === 'string' && facet.trim()) terms.add(facet);
        }
      }
    }
    return Array.from(terms);
  }

  // Pass normalized members directly or supply the same hooks as enumMembers.
  // Sort a fresh array for evidence comparison and encode member boundaries.
  function enumSetKey(reports, split = report => [report], normalize = part => part) {
    return JSON.stringify(enumMembers(reports, split, normalize).sort());
  }

  function matchesEnum(choices, members, previousReports = []) {
    // A saved compound selection keeps its original exact-match semantics.
    const matches = term => choices.includes(term);
    return members.some(matches) || previousReports.some(matches);
  }

  // For conditions where one unselected report vetoes the entire choice.
  function matchesAllChoices(choices, values) {
    return values.length > 0 && values.every(value => choices.includes(value));
  }

  return {
    groupEvidence, hasConflict, resolveAvailability, uniqueIndex, withinBounds, assessConditions, partitionMatches,
    subsetCounts, populatedFields, countReportedFields, compareByValue, groupRows, sortRows,
    splitEnumList, enumMembers, enumSetKey, matchesEnum, matchesAllChoices,
  };
})();
