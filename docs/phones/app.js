(function () {
  "use strict";

  var PhoneCore = window.PhoneCore;
  var HISTORY_PROVIDER = window.CARS_FILTER_HISTORY_PROVIDER || "worker";
  var HISTORY_API = window.CARS_FILTER_HISTORY_API || "/api/filter-history";
  var GITHUB_HISTORY = window.CARS_GITHUB_HISTORY || null;
  var DEFAULT_SYNC_ID = window.CARS_DEFAULT_FILTER_SYNC_ID || "";
  var STORAGE_SYNC_KEY = "phones_filter_sync_id";
  var STORAGE_HISTORY_KEY = "phones_filter_history_cache";
  var STORAGE_GITHUB_TOKEN_KEY = "phones_filter_github_token";

  var CORE_COLUMNS = ["型号","品牌","上市时间","价格","验证状态","数据来源","处理器","内存","存储","屏幕","屏占比","电池","机身厚度","机身重量","指纹识别","面部识别","网络类型","NFC","连接与共享","机身接口","有线充电","无线充电","快充协议","交叉验证差异","散热","广角","Geekbench6单核","是否可解BL锁","root或越狱"];

  var SAMPLE_ROWS = [
    {
      "数据来源": "示例",
      "品牌": "示例品牌",
      "型号": "等待 GitHub Pages 发布最新数据",
      "上市时间": "2026",
      "价格": "3999",
      "处理器": "骁龙8 Gen3",
      "电池": "5000mAh",
      "指纹识别": "支持",
      "面部识别": "支持",
      "NFC": "支持",
      "验证状态": "示例"
    }
  ];

  var fallbackConfig = {
    defaultDataset: "latest",
    hiddenByDefault: ["数据来源"],
    dropIfUniformPositive: [],
    defaultVisibleColumns: CORE_COLUMNS,
    conditions: []
  };

  var state = {
    manifest: null,
    config: fallbackConfig,
    rows: [],
    columns: [],
    visibleColumns: new Set(),
    resultColumns: [],
    enumFilters: {},
    columnFilters: {},
    rangeFilters: {},
    featureFilters: {},
    search: "",
    brand: "",
    series: "",
    sortField: "",
    sortDir: "asc",
    sortLevels: [],
    mode: "center",
    cardLimit: 24,
    expandedSeries: new Set(),
    seriesViewSignature: "",
    page: 1,
    pageSize: 100,
    columnSearch: "",
    composing: false,
    syncId: "",
    githubToken: "",
    histories: []
  };

  var els = {
    dataMeta: document.getElementById("dataMeta"),
    globalSearch: document.getElementById("globalSearch"),
    resetFilters: document.getElementById("resetFilters"),
    saveHistory: document.getElementById("saveHistory"),
    exportCsv: document.getElementById("exportCsv"),
    exportJson: document.getElementById("exportJson"),
    visibleCount: document.getElementById("visibleCount"),
    totalCount: document.getElementById("totalCount"),
    columnCount: document.getElementById("columnCount"),
    coverageCount: document.getElementById("coverageCount"),
    conflictCount: document.getElementById("conflictCount"),
    uncheckedCount: document.getElementById("uncheckedCount"),
    verifiedCount: document.getElementById("verifiedCount"),
    zolCount: document.getElementById("zolCount"),
    pconlineCount: document.getElementById("pconlineCount"),
    cnmoCount: document.getElementById("cnmoCount"),
    brandFilter: document.getElementById("brandFilter"),
    seriesFilter: document.getElementById("seriesFilter"),
    pageSize: document.getElementById("pageSize"),
    tableHead: document.getElementById("tableHead"),
    tableBody: document.getElementById("tableBody"),
    tableStatus: document.getElementById("tableStatus"),
    tableCounts: document.getElementById("tableCounts"),
    emptyState: document.getElementById("emptyState"),
    prevPage: document.getElementById("prevPage"),
    nextPage: document.getElementById("nextPage"),
    pageInfo: document.getElementById("pageInfo"),
    pageJump: document.getElementById("pageJump"),
    goPage: document.getElementById("goPage"),
    advancedConditionSection: document.getElementById("advancedConditionSection"),
    conditionList: document.getElementById("conditionList"),
    fieldSelect: document.getElementById("fieldSelect"),
    fieldOperator: document.getElementById("fieldOperator"),
    fieldValue: document.getElementById("fieldValue"),
    fieldChoices: document.getElementById("fieldChoices"),
    applyFieldFilter: document.getElementById("applyFieldFilter"),
    activeFilters: document.getElementById("activeFilters"),
    showCoreColumns: document.getElementById("showCoreColumns"),
    showAllColumns: document.getElementById("showAllColumns"),
    columnSearch: document.getElementById("columnSearch"),
    columnList: document.getElementById("columnList"),
    historySyncId: document.getElementById("historySyncId"),
    githubToken: document.getElementById("githubToken"),
    copySyncId: document.getElementById("copySyncId"),
    loadHistory: document.getElementById("loadHistory"),
    saveGithubToken: document.getElementById("saveGithubToken"),
    clearGithubToken: document.getElementById("clearGithubToken"),
    historyStatus: document.getElementById("historyStatus"),
    historyList: document.getElementById("historyList"),
    downloadList: document.getElementById("downloadList"),
    centerMode: document.getElementById("centerMode"),
    tableMode: document.getElementById("tableMode"),
    filterCenter: document.getElementById("filterCenter"),
    tableRegion: document.getElementById("tableRegion"),
    centerBrandFilter: document.getElementById("centerBrandFilter"),
    centerSeriesFilter: document.getElementById("centerSeriesFilter"),
    centerFilters: document.getElementById("centerFilters"),
    coreConditionList: document.getElementById("coreConditionList"),
    resultSummary: document.getElementById("resultSummary"),
    versionCount: document.getElementById("versionCount"),
    mobileRestoreDefaults: document.getElementById("mobileRestoreDefaults"),
    mobileViewResults: document.getElementById("mobileViewResults"),
    mobileResultCount: document.getElementById("mobileResultCount"),
    centerConditionList: document.getElementById("centerConditionList"),
    selectedTags: document.getElementById("selectedTags"),
    cardList: document.getElementById("cardList"),
    centerVisibleCount: document.getElementById("centerVisibleCount"),
    loadMoreCards: document.getElementById("loadMoreCards"),
    customSortLevels: document.getElementById("customSortLevels"),
    addSortLevel: document.getElementById("addSortLevel"),
    clearSortLevels: document.getElementById("clearSortLevels")
  };

  function fetchJson(url) {
    return fetch(url, { cache: "no-store" }).then(function (response) {
      if (!response.ok) {
        throw new Error("HTTP " + response.status + " " + url);
      }
      return response.json();
    });
  }

  function normalizeText(value) {
    return String(value == null ? "" : value).toLowerCase();
  }

  function cleanText(value) {
    return String(value == null ? "" : value).replace(/\s+/g, "").toLowerCase();
  }

  function cloneDefaultRangeFilters() {
    var result = {};
    (state.config.conditions || []).forEach(function (condition) {
      if (condition.type === "range" && condition.defaultEnabled) {
        result[condition.id] = {
          min: condition.defaultMin != null ? String(condition.defaultMin) : "",
          max: condition.defaultMax != null ? String(condition.defaultMax) : ""
        };
      }
    });
    return result;
  }

  function cloneDefaultFeatureFilters() {
    var result = {};
    (state.config.conditions || []).forEach(function (condition) {
      if (condition.type === "feature" && condition.defaultEnabled) {
        result[condition.id] = true;
      }
    });
    return result;
  }

  function cloneDefaultEnumFilters() {
    var result = {};
    (state.config.conditions || []).forEach(function (condition) {
      if (condition.type === "enum" && condition.defaultEnabled && condition.defaultValues?.length) {
        result[condition.id] = condition.defaultValues.slice();
      }
    });
    return result;
  }

  function uniqueValues(rows, field) {
    return Array.from(new Set(rows.map(function (row) {
      return String(row[field] || "").trim();
    }).filter(Boolean))).sort(function (a, b) {
      return a.localeCompare(b, "zh-Hans", { numeric: true });
    });
  }

  function hasPositiveValue(value) {
    var text = String(value == null ? "" : value).trim();
    if (!text || text === "-") {
      return false;
    }
    return ["无", "不支持", "否", "没有", "未配备", "不提供", "0", "0.0"].indexOf(text) === -1;
  }

  function atomicSources(value) {
    var text = String(value == null ? "" : value).trim();
    var sources = new Set();
    var knownSources = ["中关村在线", "太平洋电脑网", "CNMO"];
    text.split(/[+＋/／|、,，;；]+/).forEach(function (part) {
      var item = part.trim();
      var recognized = false;
      knownSources.forEach(function (source) {
        if (item.indexOf(source) !== -1) {
          sources.add(source);
          recognized = true;
        }
      });
      if (item && !recognized) {
        sources.add(item);
      }
    });
    return Array.from(sources);
  }

  function rowHasSource(row, source) {
    return String(row["数据来源"] || "").indexOf(source) !== -1;
  }

  var SOURCE_COUNT_FIELD = "数据来源数";

  function sourceCount(row) {
    // 缺失/空"数据来源"视为 0 源（单源），排在所有多源之后
    return atomicSources(row["数据来源"]).length;
  }

  function isSingleSource(row) {
    return sourceCount(row) <= 1;
  }

  function groupRowsByModel(rows) {
    var groups = [];
    var groupMap = new Map();
    rows.forEach(function (row) {
      var identity = PhoneCore.modelIdentity(row);
      var group = groupMap.get(identity.key);
      if (!group) {
        group = {
          key: identity.key,
          name: identity.name,
          rows: [],
          versions: new Map(),
          representative: row,
          price: null,
          order: groups.length
        };
        groupMap.set(identity.key, group);
        groups.push(group);
      }
      group.rows.push(row);
      var key = row["版本键"];
      if (key) {
        if (!group.versions.has(key)) { group.versions.set(key, []); }
        group.versions.get(key).push(row);
      }
    });

    var levels = activeSortLevels();
    var priceLevel = levels.length && isPriceField(levels[0].field) ? levels[0] : null;
    if (!priceLevel) {
      return groups;
    }

    groups.forEach(function (group) {
      group.rows.forEach(function (row) {
        var price = validPrice(row, priceLevel.field);
        if (price === null) {
          return;
        }
        var better = group.price === null ||
          (priceLevel.dir === "desc" ? price > group.price : price < group.price);
        if (better) {
          group.price = price;
          group.representative = row;
        }
      });
    });

    return groups.sort(function (a, b) {
      if (a.price === null || b.price === null) {
        if (a.price === null && b.price !== null) { return 1; }
        if (a.price !== null && b.price === null) { return -1; }
      } else if (a.price !== b.price) {
        return priceLevel.dir === "desc" ? b.price - a.price : a.price - b.price;
      }
      for (var i = 1; i < levels.length; i += 1) {
        var result = compareRowsByLevel(a.representative, b.representative, levels[i]);
        if (result !== 0) {
          return result;
        }
      }
      var nameResult = a.name.localeCompare(b.name, "zh-Hans", { numeric: true });
      return nameResult || a.key.localeCompare(b.key, "zh-Hans", { numeric: true }) || a.order - b.order;
    });
  }

  function isDimensionColumn(column) {
    return false;
  }

  function shouldHideColumn(column, rows) {
    if (PhoneCore.internal(column)) { return true; }
    var hidden = state.config.hiddenByDefault || [];
    var dropUniform = state.config.dropIfUniformPositive || [];
    if (hidden.indexOf(column) !== -1) {
      return true;
    }
    if (dropUniform.indexOf(column) !== -1) {
      var values = rows.map(function (row) { return row[column]; }).filter(function (value) {
        return value != null && value !== "";
      });
      return values.length > 0 && values.every(hasPositiveValue);
    }
    return false;
  }

  var VALUE_COLUMN_PATTERN = /^(.+?)\s+-\s+(\S+.*)$/;

  function appendUniqueValue(current, value) {
    var next = String(value == null ? "" : value).trim();
    if (!hasPositiveValue(next)) {
      return current;
    }
    if (!hasPositiveValue(current)) {
      return next;
    }
    var parts = String(current).split(/[,，]\s*/);
    return parts.indexOf(next) === -1 ? current + ", " + next : current;
  }

  function columnAliasMap() {
    var map = {};
    var aliases = (state.config && state.config.columnAliases) || {};
    Object.keys(aliases).forEach(function (standard) {
      (aliases[standard] || []).forEach(function (alias) {
        map[alias] = standard;
      });
    });
    return map;
  }

  function normalizeRowColumns(rows) {
    var aliasMap = columnAliasMap();
    var booleanMarkers = ["支持", "是", "有", "●", "√", "true"];
    return rows.map(function (row) {
      var next = Object.assign({}, row);
      Object.keys(row).forEach(function (column) {
        var value = row[column];
        if (PhoneCore.internal(column) || (value && typeof value === "object")) { return; }
        var valueMatch = VALUE_COLUMN_PATTERN.exec(column);
        if (valueMatch) {
          var parent = valueMatch[1].trim();
          var normalizedValue = booleanMarkers.indexOf(String(value).trim().toLowerCase()) !== -1 ? valueMatch[2].trim() : value;
          next[parent] = appendUniqueValue(next[parent], normalizedValue);
          delete next[column];
          return;
        }
        var standard = aliasMap[column];
        if (standard && standard !== column) {
          var readings = [next[standard], value].filter(function (item) {
            return item != null && String(item).trim() && String(item).trim() !== "-";
          });
          next[standard] = Array.from(new Set(readings)).join("|");
          delete next[column];
        }
      });
      return next;
    });
  }

  function buildColumns(rows) {
    var seen = new Set();
    var columns = [];
    (state.config.defaultVisibleColumns || []).forEach(function (column) {
      if (rows.some(function (row) { return Object.prototype.hasOwnProperty.call(row, column); }) && !shouldHideColumn(column, rows)) {
        seen.add(column);
        columns.push(column);
      }
    });
    rows.forEach(function (row) {
      Object.keys(row).forEach(function (column) {
        if (seen.has(column) || (row[column] && typeof row[column] === "object") || shouldHideColumn(column, rows)) {
          return;
        }
        seen.add(column);
        columns.push(column);
      });
    });
    return columns;
  }

  function conditionFilter(condition) {
    if (condition.type === "range") { return state.rangeFilters[condition.id]; }
    if (condition.type === "enum") { return state.enumFilters[condition.id]; }
    return state.featureFilters[condition.id];
  }

  function parseCustomOrder(text) {
    return String(text || "").split(/[\n,，]+/).map(function (item) { return normalizeText(item.trim()); }).filter(Boolean);
  }

  function customOrderIndex(value, orderText) {
    var valueText = normalizeText(value);
    var order = parseCustomOrder(orderText);
    for (var i = 0; i < order.length; i += 1) {
      if (valueText.indexOf(order[i]) !== -1) {
        return i;
      }
    }
    return order.length;
  }

  function compareRowsByLevel(a, b, level) {
    if (level.field === SOURCE_COUNT_FIELD) {
      var scA = sourceCount(a);
      var scB = sourceCount(b);
      return level.dir === "desc" ? scB - scA : scA - scB;
    }
    var av = a[level.field];
    var bv = b[level.field];
    var order = parseCustomOrder(level.customOrder);
    var result;
    if (order.length) {
      result = customOrderIndex(av, level.customOrder) - customOrderIndex(bv, level.customOrder);
      if (result === 0) {
        result = String(av || "").localeCompare(String(bv || ""), "zh-Hans", { numeric: true });
      }
    } else {
      var an = PhoneCore.number(a, level.field);
      var bn = PhoneCore.number(b, level.field);
      result = an !== null && bn !== null ? an - bn : String(av || "").localeCompare(String(bv || ""), "zh-Hans", { numeric: true });
    }
    return level.dir === "desc" ? -result : result;
  }

  function activeSortLevels() {
    var levels = (state.sortLevels || []).filter(function (level) { return level && level.field; });
    if (!levels.length && state.sortField) {
      levels = [{ field: state.sortField, dir: state.sortDir || "asc", customOrder: "" }];
    }
    return levels;
  }

  function sortRows(rows) {
    var levels = activeSortLevels();
    var explicitSourceLevel = false;
    (levels || []).forEach(function (level) {
      if (level.field === SOURCE_COUNT_FIELD) {
        explicitSourceLevel = true;
      }
    });
    return rows.map(function (row, index) { return { row: row, index: index }; }).sort(function (a, b) {
      if (!explicitSourceLevel) {
        // 默认（含任意用户排序生效前）：单源数据始终排在所有多源数据之后
        var scA = sourceCount(a.row);
        var scB = sourceCount(b.row);
        if (scA !== scB) {
          return scB - scA;
        }
        if (!levels.length) {
          return a.index - b.index;
        }
      }
      for (var i = 0; i < levels.length; i += 1) {
        var result = compareRowsByLevel(a.row, b.row, levels[i]);
        if (result !== 0) {
          return result;
        }
      }
      return a.index - b.index;
    }).map(function (item) { return item.row; });
  }

  function isPriceField(field) {
    return /(?:价格|售价|报价)/.test(String(field || ""));
  }

  function validPrice(row, field) {
    var value = PhoneCore.number(row, field);
    return value !== null && Number.isFinite(value) && value > 0 ? value : null;
  }

  function currentSeriesViewSignature() {
    return JSON.stringify({
      search: state.search,
      brand: state.brand,
      series: state.series,
      columnFilters: state.columnFilters,
      rangeFilters: state.rangeFilters,
      enumFilters: state.enumFilters,
      featureFilters: state.featureFilters,
      sortField: state.sortField,
      sortDir: state.sortDir,
      sortLevels: state.sortLevels
    });
  }

  function syncSeriesViewState() {
    var signature = currentSeriesViewSignature();
    if (signature !== state.seriesViewSignature) {
      state.expandedSeries.clear();
      state.cardLimit = 24;
      state.seriesViewSignature = signature;
    }
  }

  function getFilteredRows(filters) {
    var rows = state.rows.filter(function (row) { return PhoneCore.inWindow(row); });

    var search = normalizeText(state.search);

    if (state.source) {
      rows = rows.filter(function (row) { return String(row["数据来源"] || "").indexOf(state.source) !== -1; });
    }
    if (state.brand) {
      rows = rows.filter(function (row) { return (row["品牌"] || row["brand"]) === state.brand; });
    }
    if (state.series) {
      rows = rows.filter(function (row) { return PhoneCore.modelIdentity(row).name === state.series; });
    }
    if (search) {
      rows = rows.filter(function (row) {
        return Object.keys(row).some(function (key) {
          if (PhoneCore.internal(key) || typeof row[key] === "object" || /^https?:\/\//i.test(row[key])) { return false; }
          return normalizeText(row[key]).indexOf(search) !== -1 || normalizeText(key).indexOf(search) !== -1;
        });
      });
    }

    rows = rows.filter(function (row) { return PhoneCore.matchesFilters(row, state.config, filters || state); });

    return sortRows(rows);
  }

  function renderOptions(select, values, label) {
    select.textContent = "";
    var allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "全部" + label;
    select.appendChild(allOption);
    values.forEach(function (value) {
      var option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      select.appendChild(option);
    });
  }

  function uniqueBaseModels(rows) {
    return Array.from(new Set(rows.map(function (row) {
      return PhoneCore.modelIdentity(row).name;
    }).filter(Boolean))).sort(function (a, b) {
      return a.localeCompare(b, "zh-Hans", { numeric: true });
    });
  }

  function renderFilters() {
    if (els.brandFilter && els.seriesFilter) {
      renderOptions(els.brandFilter, uniqueValues(state.rows, "品牌"), "品牌");
      renderOptions(els.seriesFilter, uniqueBaseModels(state.brand ? state.rows.filter(function (row) {
        return (row["品牌"] || row["brand"]) === state.brand;
      }) : state.rows), "型号系列");
      els.brandFilter.value = state.brand;
      els.seriesFilter.value = state.series;
    }

    var selected = els.fieldSelect.value;
    els.fieldSelect.textContent = "";
    state.columns.forEach(function (column) {
      var option = document.createElement("option");
      option.value = column;
      option.textContent = column;
      els.fieldSelect.appendChild(option);
    });
    if (state.columns.includes(selected)) { els.fieldSelect.value = selected; }
    renderFieldChoices();
  }

  function renderFieldChoices() {
    var multiple = els.fieldOperator.value === "in";
    els.fieldChoices.hidden = !multiple;
    els.fieldValue.hidden = multiple;
    els.fieldValue.placeholder = { contains: "包含关键字", notContains: "排除关键字", gte: "最小值", lte: "最大值", equals: "精确值" }[els.fieldOperator.value] || "";
    if (!multiple) { return; }
    var field = els.fieldSelect.value;
    var filter = state.columnFilters[field];
    var selected = filter?.operator === "in" ? filter.value : [];
    els.fieldChoices.textContent = "";
    PhoneCore.choices(state.rows, field).forEach(function (value) {
      var option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      option.selected = selected.includes(value);
      els.fieldChoices.appendChild(option);
    });
  }

  function sideConditions() {
    var coreIds = Object.create(null);
    (state.config.centerConditionGroups || []).forEach(function (group) {
      (group.conditionIds || []).forEach(function (id) {
        coreIds[id] = true;
      });
    });
    return (state.config.conditions || []).filter(function (condition) {
      return !coreIds[condition.id];
    });
  }

  function renderConditions() {
    var fragment = document.createDocumentFragment();
    var conditions = sideConditions();
    els.advancedConditionSection.hidden = conditions.length === 0;
    els.conditionList.textContent = "";
    conditions.forEach(function (condition) {
      var item = document.createElement("div");
      item.className = "condition-item";
      item.dataset.conditionId = condition.id;

      var title = document.createElement("label");
      title.className = "condition-title";
      if (condition.type === "feature") {
        var checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = Boolean(state.featureFilters[condition.id]);
        checkbox.dataset.conditionId = condition.id;
        title.appendChild(checkbox);
      }
      var text = document.createElement("span");
      text.textContent = conditionTagLabel(condition);
      title.appendChild(text);
      item.appendChild(title);

      if (condition.type === "range") {
        var controls = document.createElement("div");
        controls.className = "range-controls";
        ["min", "max"].forEach(function (side) {
          var input = document.createElement("input");
          input.type = "number";
          input.inputMode = "decimal";
          input.placeholder = side === "min" ? "最小" : "最大";
          input.dataset.conditionId = condition.id;
          input.dataset.side = side;
          var active = state.rangeFilters[condition.id] || {};
          var defaultKey = side === "min" ? "defaultMin" : "defaultMax";
          input.value = active[side] != null ? active[side] : (condition[defaultKey] != null ? condition[defaultKey] : "");
          controls.appendChild(input);
        });
        var button = document.createElement("button");
        button.type = "button";
        button.dataset.conditionId = condition.id;
        button.textContent = "筛选";
        controls.appendChild(button);
        item.appendChild(controls);
      }

      fragment.appendChild(item);
    });
    els.conditionList.appendChild(fragment);
  }

  function sortMark(column) {
    if (state.sortField !== column) {
      return "";
    }
    return state.sortDir === "asc" ? "↑" : "↓";
  }

  function filteredColumns() {
    var fields = new Set(Object.keys(state.columnFilters).filter(function (field) {
      return state.columnFilters[field]?.value?.length;
    }));
    (state.config.conditions || []).forEach(function (condition) {
      if (conditionFilter(condition)) {
        (condition.fields || [condition.field]).forEach(function (field) { fields.add(field); });
        if (condition.field === "价格") { fields.add("最新报价"); fields.add("报价日期"); }
      }
    });
    return state.columns.filter(function (field) { return fields.has(field); });
  }

  function updateColumns(rows) {
    var active = filteredColumns();
    var selected = new Set([...active, ...state.visibleColumns]);
    var fields = Array.from(new Set(["型号", "品牌", ...active, ...state.columns])).filter(function (field) {
      return selected.has(field) && state.columns.includes(field);
    });
    var displayed = CarsCore.populatedFields(fields, rows, function (row, field) {
      return !/^(?:[-—–]+|暂无数据|未披露|不详|待公布|undefined|null|nan)?$/i.test(String(row[field] ?? "").trim());
    }, { keepWhenEmpty: true });
    if (!displayed.length && state.columns.includes("型号")) { displayed = ["型号"]; }
    var changed = JSON.stringify(displayed) !== JSON.stringify(state.resultColumns);
    state.resultColumns = displayed;
    els.columnCount.textContent = String(displayed.length);
    els.columnCount.title = "筛选字段自动显示，当前结果中 " + Math.max(0, fields.length - displayed.length) + " 列无数据";
    if (changed) { renderTableHead(); }
    return active;
  }

  function renderTableHead() {
    var visibleColumns = state.resultColumns;
    var focused = document.activeElement;
    var editing = focused?.classList.contains("filter-input");
    var position = editing ? focused.selectionStart : null;
    var nextFocus;
    els.tableHead.textContent = "";

    var titleRow = document.createElement("tr");
    visibleColumns.forEach(function (column) {
      var th = document.createElement("th");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "sort-button";
      button.dataset.column = column;
      button.title = "按 " + column + " 排序";
      var name = document.createElement("span");
      name.textContent = column;
      var mark = document.createElement("span");
      mark.textContent = sortMark(column);
      button.appendChild(name);
      button.appendChild(mark);
      th.appendChild(button);
      titleRow.appendChild(th);
    });

    var filterRow = document.createElement("tr");
    filterRow.className = "filter-row";
    visibleColumns.forEach(function (column) {
      var th = document.createElement("th");
      var input = document.createElement("input");
      input.className = "filter-input";
      input.dataset.column = column;
      input.setAttribute("aria-label", column + "包含关键字");
      var filter = state.columnFilters[column];
      input.value = filter?.operator === "contains" ? filter.value : "";
      input.placeholder = filter && !input.value ? filterLabel(column, filter) : "输入或点侧栏筛选";
      if (editing && focused.dataset.column === column) { nextFocus = input; }
      th.appendChild(input);
      filterRow.appendChild(th);
    });
    els.tableHead.appendChild(titleRow);
    els.tableHead.appendChild(filterRow);
    if (nextFocus) {
      nextFocus.focus({ preventScroll: true });
      nextFocus.setSelectionRange(position, position);
    }
  }

  function renderTableBody(rows) {
    var visibleColumns = state.resultColumns;
    clearCellSelection();
    var start = (state.page - 1) * state.pageSize;
    var pageRows = rows.slice(start, start + state.pageSize);
    els.tableBody.textContent = "";
    pageRows.forEach(function (row) {
      var tr = document.createElement("tr");
      visibleColumns.forEach(function (column) {
        var td = document.createElement("td");
        td.textContent = row[column] == null || row[column] === "" ? "-" : row[column];
        td.dataset.copyValue = td.textContent;
        if (column === "型号") { appendEvidence(td, row); }
        tr.appendChild(td);
      });
      els.tableBody.appendChild(tr);
    });
    els.emptyState.hidden = rows.length !== 0;
  }

  var clearCellSelection = function () {};

  function bindCellSelection() {
    var body = els.tableBody;
    var start, end, rectangle;
    var hint = "拖选单元格后按 Ctrl / ⌘ + C 复制，Esc 取消";
    function cell(target) {
      var td = target.closest?.("td");
      return td?.parentNode.parentNode === body ? td : null;
    }
    function paint(on) {
      if (!rectangle) { return; }
      for (var r = rectangle.top; r <= rectangle.bottom; r++) {
        for (var c = rectangle.left; c <= rectangle.right; c++) {
          body.rows[r].cells[c].classList.toggle("cell-selected", on);
        }
      }
    }
    function finish() {
      start = null;
      body.classList.remove("selecting-cells");
    }
    clearCellSelection = function () {
      finish();
      paint(false);
      rectangle = end = null;
      els.tableStatus.textContent = hint;
    };
    document.addEventListener("mousedown", function (event) {
      clearCellSelection();
      if (event.button !== 0 || event.target.closest?.("a,button,input,textarea,select,details,[contenteditable]")) { return; }
      start = cell(event.target);
    });
    document.addEventListener("mousemove", function (event) {
      if (!start) { return; }
      if (!(event.buttons & 1)) { finish(); return; }
      var hit = cell(event.target);
      if (!hit || hit === end || (!rectangle && hit === start)) { return; }
      event.preventDefault();
      window.getSelection()?.removeAllRanges();
      body.classList.add("selecting-cells");
      paint(false);
      end = hit;
      var a = start.parentNode.sectionRowIndex, b = end.parentNode.sectionRowIndex;
      rectangle = {
        top: Math.min(a, b), bottom: Math.max(a, b),
        left: Math.min(start.cellIndex, end.cellIndex), right: Math.max(start.cellIndex, end.cellIndex)
      };
      paint(true);
      els.tableStatus.textContent = "已选 " + (rectangle.bottom - rectangle.top + 1) + " 行 × " +
        (rectangle.right - rectangle.left + 1) + " 列，Ctrl / ⌘ + C 复制，Esc 取消";
    });
    document.addEventListener("mouseup", finish);
    window.addEventListener("blur", finish);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" || event.key === "Tab") { clearCellSelection(); }
    });
    document.addEventListener("copy", function (event) {
      if (!rectangle || !event.clipboardData || event.defaultPrevented || !window.getSelection()?.isCollapsed ||
          document.activeElement?.matches("input,textarea,[contenteditable]")) { return; }
      var lines = [];
      for (var r = rectangle.top; r <= rectangle.bottom; r++) {
        var fields = [];
        for (var c = rectangle.left; c <= rectangle.right; c++) {
          fields.push(body.rows[r].cells[c].dataset.copyValue.replace(/[\t\n\r]+/g, " "));
        }
        lines.push(fields.join("\t"));
      }
      event.clipboardData.setData("text/plain", lines.join("\r\n"));
      event.preventDefault();
    });
  }

  function renderColumnList() {
    var query = normalizeText(state.columnSearch);
    var fragment = document.createDocumentFragment();
    els.columnList.textContent = "";
    state.columns.filter(function (column) {
      return !query || normalizeText(column).indexOf(query) !== -1;
    }).forEach(function (column) {
      var label = document.createElement("label");
      var checkbox = document.createElement("input");
      var text = document.createElement("span");
      checkbox.type = "checkbox";
      checkbox.checked = state.visibleColumns.has(column);
      checkbox.dataset.column = column;
      text.textContent = column;
      label.appendChild(checkbox);
      label.appendChild(text);
      fragment.appendChild(label);
    });
    els.columnList.appendChild(fragment);
  }

  function filterLabel(column, filter) {
    if (!filter) {
      return "";
    }
    if (filter.operator === "contains") {
      return column + ": " + filter.value;
    }
    var symbol = { gte: "≥", lte: "≤", equals: "=", notContains: "不包含", in: "任一" }[filter.operator];
    return column + " " + symbol + " " + filter.value;
  }

  function renderActiveFilters() {
    els.activeFilters.textContent = "";
    Object.keys(state.columnFilters).forEach(function (column) {
      var filter = state.columnFilters[column];
      if (!filter || filter.value === "") {
        return;
      }
      var chip = document.createElement("span");
      chip.className = "filter-chip";
      chip.textContent = filterLabel(column, filter);
      var close = document.createElement("button");
      close.type = "button";
      close.dataset.column = column;
      close.textContent = "×";
      chip.appendChild(close);
      els.activeFilters.appendChild(chip);
    });
  }

  function renderDownloads() {
    var files = state.manifest && state.manifest.files ? state.manifest.files : { latestJson: "data/latest.json" };
    var links = [["完整 JSON", files.latestJson], ["完整 CSV", files.latestCsv], ["默认筛选 JSON", files.filteredJson], ["默认筛选 CSV", files.filteredCsv]];
    els.downloadList.textContent = "";
    links.forEach(function (item) {
      if (!item[1]) {
        return;
      }
      var anchor = document.createElement("a");
      anchor.href = item[1];
      anchor.textContent = item[0];
      anchor.download = "";
      els.downloadList.appendChild(anchor);
    });
    if (!els.downloadList.children.length) {
      els.downloadList.textContent = "发布后会显示 Release 同款下载文件。";
    }
  }

  function renderHistory() {
    els.historySyncId.value = state.syncId;
    els.historyList.textContent = "";
    if (!state.histories.length) {
      els.historyList.textContent = "暂无筛选历史。";
      return;
    }
    state.histories.slice().reverse().forEach(function (item) {
      var row = document.createElement("div");
      row.className = "history-item";
      var button = document.createElement("button");
      button.type = "button";
      button.dataset.historyId = item.id;
      button.textContent = item.name || "未命名筛选";
      var meta = document.createElement("span");
      meta.textContent = (item.resultCount || 0) + " 台 · " + new Date(item.createdAt || Date.now()).toLocaleString("zh-CN");
      row.appendChild(button);
      row.appendChild(meta);
      els.historyList.appendChild(row);
    });
  }


  function renderMode() {
    var center = state.mode !== "table";
    els.filterCenter.hidden = !center;
    els.tableRegion.hidden = center;
    els.centerMode.className = center ? "segment active" : "segment";
    els.tableMode.className = center ? "segment" : "segment active";
  }

  function removeCondition(filters, id) {
    delete filters.enumFilters[id];
    delete filters.rangeFilters[id];
    delete filters.featureFilters[id];
    state.config.conditions.forEach(function (item) {
      if (item.parentId === id) delete filters.featureFilters[item.id];
    });
  }

  function resetGroup(scope, restore) {
    var core = new Set((state.config.centerConditionGroups || []).filter(function (group) {
      return group.core;
    }).flatMap(function (group) { return group.conditionIds; }));
    var defaults = [cloneDefaultRangeFilters(), cloneDefaultFeatureFilters(), cloneDefaultEnumFilters()];
    [state.rangeFilters, state.featureFilters, state.enumFilters].forEach(function (current, index) {
      var initial = defaults[index];
      new Set([...Object.keys(current), ...Object.keys(initial)]).forEach(function (id) {
        if (core.has(id) !== (scope === "core")) { return; }
        if (restore && initial[id]) { current[id] = initial[id]; }
        else { delete current[id]; }
      });
    });
    if (scope === "common") { state.columnFilters = {}; }
    state.page = 1;
    renderEverything();
  }

  function renderCenterFilters() {
    if (els.centerBrandFilter && els.centerSeriesFilter) {
      renderOptions(els.centerBrandFilter, uniqueValues(state.rows, "品牌"), "品牌");
      renderOptions(els.centerSeriesFilter, uniqueBaseModels(state.brand ? state.rows.filter(function (row) { return (row["品牌"] || row["brand"]) === state.brand; }) : state.rows), "型号系列");
      els.centerBrandFilter.value = state.brand;
      els.centerSeriesFilter.value = state.series;
    }
    els.coreConditionList.textContent = "";
    els.centerConditionList.textContent = "";
    var conditions = state.config.conditions || [];
    var groups = state.config.centerConditionGroups || [{ label: "核心条件", conditionIds: conditions.map(function (condition) { return condition.id; }) }];
    groups.forEach(function (group) {
      var wrapper = document.createElement("section");
      wrapper.className = "center-condition-group";
      if (group.label !== (group.core ? "核心条件" : "常见条件")) {
        var title = document.createElement("h4");
        title.textContent = group.label;
        wrapper.appendChild(title);
      }
      var options = document.createElement("div");
      options.className = "center-condition-options";
      (group.conditionIds || []).forEach(function (conditionId) {
        var condition = conditions.find(function (item) { return item.id === conditionId; });
        if (!condition || condition.parentId) { return; }
        var item = buildCenterConditionItem(condition);
        conditions.filter(function (child) { return child.parentId === condition.id; }).forEach(function (child) {
          item.classList.add("condition-parent");
          item.setAttribute("role", "group");
          item.setAttribute("aria-label", condition.label);
          item.appendChild(buildCenterConditionItem(child));
        });
        options.appendChild(item);
      });
      wrapper.appendChild(options);
      (group.core ? els.coreConditionList : els.centerConditionList).appendChild(wrapper);
    });
  }

  function buildEnumFilter(condition) {
    var wrapper = document.createElement("details");
    wrapper.className = "enum-filter";
    var summary = document.createElement("summary");
    summary.textContent = conditionTagLabel(condition);
    wrapper.appendChild(summary);
    var items = document.createElement("div");
    var options = condition.options || PhoneCore.choices(state.rows, condition.field);
    if (options.length > 12) {
      var search = document.createElement("input");
      search.type = "search";
      search.placeholder = "查找" + condition.label;
      search.setAttribute("aria-label", search.placeholder);
      search.addEventListener("input", function () {
        Array.from(items.children).forEach(function (label) {
          label.hidden = !normalizeText(label.textContent).includes(normalizeText(search.value));
        });
      });
      wrapper.appendChild(search);
    }
    items.className = "enum-items";
    options.forEach(function (value) {
      var label = document.createElement("label");
      var checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = value;
      checkbox.dataset.conditionId = condition.id;
      checkbox.checked = (state.enumFilters[condition.id] || []).includes(value);
      label.appendChild(checkbox);
      label.appendChild(document.createTextNode(value));
      items.appendChild(label);
    });
    if (!options.length) { items.textContent = "暂无可选数据"; }
    wrapper.appendChild(items);
    return wrapper;
  }

  function buildCenterConditionItem(condition) {
    if (condition.type === "enum") { return buildEnumFilter(condition); }
    var wrapper = document.createElement("div");
    wrapper.className = "center-condition-item";
    var label = document.createElement("label");
    var input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.conditionId = condition.id;
    input.checked = condition.type === "feature" ? Boolean(state.featureFilters[condition.id]) : Boolean(state.rangeFilters[condition.id]);
    if (condition.parentId) {
      wrapper.classList.add("condition-child");
      input.disabled = !state.featureFilters[condition.parentId];
    }
    label.appendChild(input);
    label.appendChild(document.createTextNode(condition.label + (condition.unit ? " (" + condition.unit + ")" : "")));
    wrapper.appendChild(label);
    if (condition.type === "range") {
      var rangeInputs = document.createElement("div");
      rangeInputs.className = "center-range-inputs";
      ["min", "max"].forEach(function (side) {
        var rangeInput = document.createElement("input");
        rangeInput.type = "number";
        rangeInput.inputMode = "decimal";
        rangeInput.placeholder = side === "min" ? "最小" : "最大";
        rangeInput.setAttribute("aria-label", condition.label + rangeInput.placeholder + "值");
        rangeInput.step = "any";
        rangeInput.dataset.conditionId = condition.id;
        rangeInput.dataset.side = side;
        var active = state.rangeFilters[condition.id] || {};
        rangeInput.value = active[side] ?? "";
        rangeInputs.appendChild(rangeInput);
      });
      wrapper.appendChild(rangeInputs);
    }
    return wrapper;
  }

  function conditionTagLabel(condition) {
    if (condition.type === "enum") {
      var values = state.enumFilters[condition.id] || [];
      return condition.label + (values.length ? " · " + values.join(" / ") : " · 不限");
    }
    if (condition.type !== "range") {
      return condition.label;
    }
    var filter = state.rangeFilters[condition.id] || {};
    var parts = [];
    if (filter.max !== "" && filter.max != null) {
      parts.push("≤" + filter.max);
    }
    if (filter.min !== "" && filter.min != null) {
      parts.push("≥" + filter.min);
    }
    return condition.label + (parts.length ? " " + parts.join(" ") + " " + condition.unit : "");
  }

  function renderSelectedTags() {
    els.selectedTags.textContent = "";
    [["品牌", state.brand], ["型号系列", state.series]].forEach(function (item) {
      if (!item[1]) { return; }
      var tag = document.createElement("span");
      tag.textContent = item[0] + ": " + item[1];
      els.selectedTags.appendChild(tag);
    });
    (state.config.conditions || []).forEach(function (condition) {
      if (conditionFilter(condition)) {
        var tag = document.createElement("span");
        tag.textContent = conditionTagLabel(condition);
        var remove = document.createElement("button");
        remove.type = "button";
        remove.dataset.conditionId = condition.id;
        remove.setAttribute("aria-label", "取消" + condition.label);
        remove.textContent = "×";
        tag.appendChild(remove);
        els.selectedTags.appendChild(tag);
      }
    });
  }

  function appendEvidence(container, row) {
    var notes = PhoneCore.evidence(row);
    var sources = PhoneCore.sources(row);
    if (!notes.length && !sources.length && !row["数据来源"]) { return; }
    var details = document.createElement("details");
    details.className = "source-details";
    var summary = document.createElement("summary");
    var conflicts = notes.filter(function (note) { return ["冲突", "待核"].includes(note.status); }).length;
    if (conflicts) { summary.className = "needs-check"; }
    summary.textContent = "来源与报价" + (conflicts ? " · " + conflicts + " 项待核" : "");
    details.appendChild(summary);
    if (row["数据来源"]) {
      var coverage = document.createElement("p");
      coverage.textContent = row["数据来源"];
      details.appendChild(coverage);
    }
    sources.forEach(function (item) {
      var line = document.createElement("p");
      var label = document.createElement(item.url ? "a" : "span");
      if (item.url) {
        label.href = item.url;
        label.target = "_blank";
        label.rel = "noopener noreferrer";
      }
      label.textContent = item.source || "来源";
      line.appendChild(label);
      if (item.price) { line.appendChild(document.createTextNode(" · " + item.price + " 元")); }
      if (item.date) { line.appendChild(document.createTextNode(" · " + item.date)); }
      details.appendChild(line);
    });
    notes.forEach(function (note) {
      var line = document.createElement("p");
      var label = document.createElement("strong");
      label.textContent = note.field + " · " + note.status;
      if (["冲突", "待核"].includes(note.status)) { label.className = "needs-check"; }
      line.appendChild(label);
      note.values.forEach(function (entry) {
        var text = document.createElement("span");
        text.textContent = (entry.source || "来源未注明") + " " + entry.value;
        line.appendChild(text);
      });
      details.appendChild(line);
    });
    container.appendChild(details);
  }

  function appendCardMeta(container, row, fields) {
    fields.forEach(function (field) {
      if (row[field] && row[field] !== "-") {
        var chip = document.createElement("span");
        chip.textContent = field + " " + row[field];
        chip.title = chip.textContent;
        container.appendChild(chip);
      }
    });
    var vs = row["版本核对"] || row["验证状态"] || "";
    if (vs && vs !== "单源") {
      var badge = document.createElement("span");
      badge.className = "verified-badge" + (/一致$/.test(vs) ? "" : " needs-check");
      badge.textContent = vs;
      container.appendChild(badge);
    }
  }

  function showAlternatives() {
    var block = document.createElement("section");
    block.className = "filter-alternatives";
    var message = document.createElement("p");
    message.textContent = "暂无同时满足这些条件的手机。未确认的规格不计入匹配。";
    block.appendChild(message);
    state.config.conditions.forEach(function (condition) {
      if (!conditionFilter(condition)) return;
      var filters = {rangeFilters:{...state.rangeFilters}, enumFilters:{...state.enumFilters},
        featureFilters:{...state.featureFilters}, columnFilters:state.columnFilters};
      removeCondition(filters, condition.id);
      var options = groupRowsByModel(getFilteredRows(filters));
      if (!options.length) return;
      var button = document.createElement("button");
      button.type = "button";
      button.className = "text-button";
      button.textContent = "取消" + condition.label + " · " + options.length + " 个型号";
      button.addEventListener("click", function () {
        removeCondition(state, condition.id);
        state.page = 1;
        renderEverything();
      });
      block.appendChild(button);
      var preview = document.createElement("span");
      preview.textContent = options.slice(0, 3).map(function (group) { return group.name; }).join("、") +
        (options.length > 3 ? " 等" : "");
      block.appendChild(preview);
    });
    els.cardList.appendChild(block);
  }

  function renderCards(groups, active) {
    els.cardList.textContent = "";
    if (!groups.length) showAlternatives();
    groups.slice(0, state.cardLimit).forEach(function (group, index) {
      var card = document.createElement("article");
      card.className = "series-card";
      var expanded = state.expandedSeries.has(group.key);
      var detailId = "series-models-" + index;
      var toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "series-card-toggle";
      toggle.dataset.seriesKey = group.key;
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.setAttribute("aria-controls", detailId);
      var title = document.createElement("h3");
      title.textContent = group.name;
      var modelRows = group.rows.filter(function (row) { return !row["版本键"] && !row["版本核对"]; });
      var disputed = group.rows.filter(function (row) { return row["版本核对"]; });
      var count = document.createElement("small");
      count.className = "series-match-count";
      count.textContent = group.versions.size ? group.versions.size + " 个版本符合条件" : modelRows.length ? "仅型号资料" : "";
      if (disputed.length) count.textContent += " · " + disputed.length + " 条版本冲突";
      var indicator = document.createElement("span");
      indicator.className = "series-expand-indicator";
      indicator.setAttribute("aria-hidden", "true");
      indicator.textContent = expanded ? "收起" : "查看详情";
      toggle.appendChild(title);
      toggle.appendChild(count);
      toggle.appendChild(indicator);
      card.appendChild(toggle);

      var meta = document.createElement("div");
      meta.className = "card-meta";
      var metaRow = modelRows[0] || group.rows.find(function (row) { return !row["版本核对"]; }) || group.representative;
      var fields = Array.from(new Set(["最新报价", "报价日期", "价格", "电商最低报价", ...active,
        "机身宽度", "机身重量", "处理器型号", "电池", "官网核验"]));
      appendCardMeta(meta, metaRow, fields);
      card.appendChild(meta);

      if (expanded) {
        var details = document.createElement("div");
        details.className = "series-model-list";
        details.id = detailId;
        var versions = Array.from(group.versions.values());
        if (modelRows.length) { versions.push(modelRows); }
        disputed.forEach(function (row) { versions.push([row]); });
        versions.forEach(function (records) {
          var row = records[0];
          var model = document.createElement("div");
          model.className = "series-model-row";
          var modelTitle = document.createElement("h4");
          modelTitle.textContent = row["版本键"] || row["版本核对"] ? row["型号"] : "型号资料";
          var modelMeta = document.createElement("div");
          modelMeta.className = "card-meta";
          appendCardMeta(modelMeta, row, Array.from(new Set(["内存", "存储", "首发价", "上市时间", ...fields])));
          model.appendChild(modelTitle);
          model.appendChild(modelMeta);
          records.forEach(function (record) { appendEvidence(model, record); });
          details.appendChild(model);
        });
        card.appendChild(details);
      }
      els.cardList.appendChild(card);
    });
    els.loadMoreCards.hidden = groups.length <= state.cardLimit;
  }

  function renderCustomSortPanel() {
    if (!els.customSortLevels) { return; }
    els.customSortLevels.textContent = "";
    (state.sortLevels || []).forEach(function (level, index) {
      var row = document.createElement("div");
      row.className = "sort-level";
      row.dataset.index = String(index);
      row.innerHTML = '<label>字段<select data-role="field"></select></label><label>方向<select data-role="dir"><option value="asc">升序</option><option value="desc">降序</option></select></label><label>自定义关键字顺序<textarea data-role="customOrder" placeholder="旗舰, 中端, 入门"></textarea></label><button type="button" data-role="up">上移</button><button type="button" data-role="down">下移</button><button type="button" data-role="remove">删除</button>';
      var select = row.querySelectorAll ? row.querySelectorAll('select[data-role="field"]')[0] : null;
      if (select) {
        state.columns.forEach(function (column) { var option = document.createElement("option"); option.value = column; option.textContent = column; select.appendChild(option); });
        var sourceOption = document.createElement("option");
        sourceOption.value = SOURCE_COUNT_FIELD;
        sourceOption.textContent = SOURCE_COUNT_FIELD + "（多源优先）";
        select.appendChild(sourceOption);
        select.value = level.field || "";
      }
      var dir = row.querySelectorAll ? row.querySelectorAll('select[data-role="dir"]')[0] : null;
      if (dir) { dir.value = level.dir || "asc"; }
      var custom = row.querySelectorAll ? row.querySelectorAll('textarea[data-role="customOrder"]')[0] : null;
      if (custom) { custom.value = level.customOrder || ""; }
      els.customSortLevels.appendChild(row);
    });
  }

  function renderDatasetCounts() {
    els.totalCount.textContent = String(state.rows.length);
    els.coverageCount.textContent = String(state.rows.filter(function (row) { return sourceCount(row) >= 2; }).length);
    function countStatuses(statuses) {
      return String(state.rows.filter(function (row) { return statuses.includes(row["验证状态"]); }).length);
    }
    els.verifiedCount.textContent = countStatuses(["双源一致", "三源一致"]);
    els.conflictCount.textContent = countStatuses(["双源差异", "三源差异"]);
    els.uncheckedCount.textContent = countStatuses(["多源未校验"]);
    els.zolCount.textContent = String(state.rows.filter(function (row) { return rowHasSource(row, "中关村在线"); }).length);
    els.pconlineCount.textContent = String(state.rows.filter(function (row) { return rowHasSource(row, "太平洋电脑网"); }).length);
    els.cnmoCount.textContent = String(state.rows.filter(function (row) { return rowHasSource(row, "CNMO"); }).length);
  }

  function renderResultsOnly() {
    syncSeriesViewState();
    var filtered = getFilteredRows();
    var modelGroups = groupRowsByModel(filtered);
    var pageCount = Math.max(1, Math.ceil(filtered.length / state.pageSize));
    if (state.page > pageCount) {
      state.page = pageCount;
    }
    els.visibleCount.textContent = String(filtered.length);
    var active = updateColumns(filtered);
    els.pageInfo.textContent = "第 " + state.page + " / " + pageCount + " 页";
    els.pageJump.max = String(pageCount);
    els.pageJump.value = String(state.page);
    els.prevPage.disabled = state.page <= 1;
    els.nextPage.disabled = state.page >= pageCount;
    els.centerVisibleCount.textContent = String(modelGroups.length);
    els.mobileResultCount.textContent = String(modelGroups.length);
    els.versionCount.textContent = String(modelGroups.reduce(function (count, group) { return count + group.versions.size; }, 0));
    els.tableCounts.textContent = modelGroups.length + " 个型号 · " + els.versionCount.textContent + " 个具体版本";
    if (state.mode === "center") { renderCards(modelGroups, active); }
    renderSelectedTags();
    if (state.mode === "table") { renderTableBody(filtered); }
    renderActiveFilters();
  }

  function renderEverything() {
    renderMode();
    renderFilters();
    renderCenterFilters();
    renderConditions();
    renderTableHead();
    renderColumnList();
    renderDownloads();
    renderHistory();
    renderCustomSortPanel();
    renderResultsOnly();
  }

  function csvEscape(value) {
    var text = String(value == null ? "" : value);
    return /[",\n\r]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }

  function downloadBlob(name, type, content) {
    var blob = new Blob([content], { type: type });
    var url = URL.createObjectURL(blob);
    var anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  function exportCurrentCsv() {
    var rows = getFilteredRows();
    var columns = state.resultColumns;
    var lines = [columns.map(csvEscape).join(",")];
    rows.forEach(function (row) {
      lines.push(columns.map(function (column) { return csvEscape(row[column]); }).join(","));
    });
    downloadBlob("phone-config-current.csv", "text/csv;charset=utf-8", "\ufeff" + lines.join("\n"));
  }

  function exportCurrentJson() {
    downloadBlob("phone-config-current.json", "application/json;charset=utf-8", JSON.stringify(getFilteredRows(), function (key, value) {
      return key.startsWith("_") ? undefined : value;
    }, 2));
  }

  function snapshotFilters() {
    return {
      search: state.search,
      brand: state.brand,
      series: state.series,
      columnFilters: structuredClone(state.columnFilters),
      rangeFilters: structuredClone(state.rangeFilters),
      enumFilters: structuredClone(state.enumFilters),
      featureFilters: structuredClone(state.featureFilters),
      sortField: state.sortField,
      sortDir: state.sortDir,
      sortLevels: structuredClone(state.sortLevels),
      mode: state.mode,
      visibleColumns: Array.from(state.visibleColumns)
    };
  }

  function applySnapshot(snapshot) {
    snapshot = structuredClone(snapshot);
    state.search = snapshot.search || "";
    state.brand = snapshot.brand || "";
    state.series = snapshot.series || "";
    state.columnFilters = snapshot.columnFilters || {};
    state.rangeFilters = snapshot.rangeFilters || {};
    state.enumFilters = snapshot.enumFilters || {};
    state.featureFilters = snapshot.featureFilters || {};
    state.config.conditions.forEach(function (item) {
      if (item.parentId && state.featureFilters[item.id]) state.featureFilters[item.parentId] = true;
    });
    state.sortField = snapshot.sortField || "";
    state.sortDir = snapshot.sortDir || "asc";
    state.sortLevels = Array.isArray(snapshot.sortLevels) ? snapshot.sortLevels : [];
    state.mode = snapshot.mode || state.mode || "center";
    if (Array.isArray(snapshot.visibleColumns)) {
      state.visibleColumns = new Set(snapshot.visibleColumns.filter(function (column) {
        return state.columns.indexOf(column) !== -1;
      }));
    }
    els.globalSearch.value = state.search;
    state.page = 1;
    renderEverything();
  }

  function generateSyncId() {
    if (window.crypto && crypto.getRandomValues) {
      var bytes = new Uint8Array(8);
      crypto.getRandomValues(bytes);
      return Array.from(bytes).map(function (byte) {
        return byte.toString(16).padStart(2, "0");
      }).join("");
    }
    return String(Date.now()) + Math.random().toString(16).slice(2);
  }

  function cacheHistories() {
    localStorage.setItem(STORAGE_HISTORY_KEY, JSON.stringify(state.histories));
  }

  function loadCachedHistories() {
    try {
      state.histories = JSON.parse(localStorage.getItem(STORAGE_HISTORY_KEY) || "[]");
    } catch (error) {
      state.histories = [];
    }
  }

  function githubHistoryConfigured() {
    return HISTORY_PROVIDER === "github" &&
      GITHUB_HISTORY &&
      GITHUB_HISTORY.owner &&
      GITHUB_HISTORY.repo &&
      GITHUB_HISTORY.path;
  }

  function githubHistoryApiUrl() {
    return "https://api.github.com/repos/" +
      encodeURIComponent(GITHUB_HISTORY.owner) + "/" +
      encodeURIComponent(GITHUB_HISTORY.repo) + "/contents/" +
      GITHUB_HISTORY.path.split("/").map(encodeURIComponent).join("/");
  }

  function githubHeaders() {
    return {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + state.githubToken,
      "X-GitHub-Api-Version": "2022-11-28"
    };
  }

  function decodeBase64Json(content) {
    var clean = String(content || "").replace(/\s/g, "");
    var binary = atob(clean);
    var bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return JSON.parse(new TextDecoder("utf-8").decode(bytes));
  }

  function encodeBase64Json(data) {
    var json = JSON.stringify(data, null, 2);
    var bytes = new TextEncoder().encode(json);
    var chunk = "";
    var parts = [];
    bytes.forEach(function (byte, index) {
      chunk += String.fromCharCode(byte);
      if (chunk.length >= 8192 || index === bytes.length - 1) {
        parts.push(chunk);
        chunk = "";
      }
    });
    return btoa(parts.join(""));
  }

  function normalizeHistoryStore(store) {
    var next = store && typeof store === "object" ? store : {};
    if (!next.version) {
      next.version = 1;
    }
    if (!next.profiles || typeof next.profiles !== "object") {
      next.profiles = {};
    }
    return next;
  }

  function readGithubHistoryStore() {
    var url = githubHistoryApiUrl() + "?ref=" + encodeURIComponent(GITHUB_HISTORY.branch || "main");
    return fetch(url, {
      cache: "no-store",
      headers: githubHeaders()
    }).then(function (response) {
      if (response.status === 404) {
        return { sha: null, store: normalizeHistoryStore(null) };
      }
      if (!response.ok) {
        throw new Error("GitHub HTTP " + response.status);
      }
      return response.json();
    }).then(function (data) {
      if (data.store) {
        return data;
      }
      return {
        sha: data.sha,
        store: normalizeHistoryStore(decodeBase64Json(data.content))
      };
    });
  }

  function loadGithubHistory() {
    if (!state.githubToken) {
      els.historyStatus.textContent = "GitHub 私有历史仓库已配置，保存 Token 后可跨设备同步";
      renderHistory();
      return Promise.resolve();
    }
    els.historyStatus.textContent = "正在从 GitHub 私有仓库同步...";
    return readGithubHistoryStore().then(function (result) {
      state.histories = Array.isArray(result.store.profiles[state.syncId]) ?
        result.store.profiles[state.syncId] : [];
      cacheHistories();
      els.historyStatus.textContent = "已从 GitHub 同步 " + state.histories.length + " 条历史";
    }).catch(function () {
      els.historyStatus.textContent = "GitHub 同步失败，已使用本机缓存";
    }).then(renderHistory);
  }

  function saveGithubHistory(histories, retries) {
    return readGithubHistoryStore().then(function (result) {
      var store = normalizeHistoryStore(result.store);
      store.profiles[state.syncId] = histories.slice(-50);
      store.updatedAt = new Date().toISOString();
      var body = {
        message: "Update phone filter history",
        content: encodeBase64Json(store),
        branch: GITHUB_HISTORY.branch || "main"
      };
      if (result.sha) {
        body.sha = result.sha;
      }
      return fetch(githubHistoryApiUrl(), {
        method: "PUT",
        headers: Object.assign({ "Content-Type": "application/json" }, githubHeaders()),
        body: JSON.stringify(body)
      }).then(function (response) {
        if (response.status === 409 && retries > 0) {
          return saveGithubHistory(histories, retries - 1);
        }
        if (!response.ok) {
          throw new Error("GitHub HTTP " + response.status);
        }
      });
    });
  }

  function loadWorkerHistory() {
    if (!state.syncId) {
      return Promise.resolve();
    }
    els.historyStatus.textContent = "正在同步历史...";
    return fetchJson(HISTORY_API + "?syncId=" + encodeURIComponent(state.syncId))
      .then(function (data) {
        state.histories = Array.isArray(data.histories) ? data.histories : [];
        cacheHistories();
        els.historyStatus.textContent = "已同步 " + state.histories.length + " 条历史";
      })
      .catch(function () {
        els.historyStatus.textContent = "服务端历史暂不可用，已使用本机缓存";
      })
      .then(renderHistory);
  }

  function loadRemoteHistory() {
    if (!state.syncId) {
      return Promise.resolve();
    }
    if (githubHistoryConfigured()) {
      return loadGithubHistory();
    }
    return loadWorkerHistory();
  }

  function saveRemoteHistory() {
    var rows = getFilteredRows();
    var snapshot = snapshotFilters();
    var activeNames = [];
    (state.config.conditions || []).forEach(function (condition) {
      if (conditionFilter(condition)) {
        activeNames.push(condition.label);
      }
    });
    var name = activeNames.length ? activeNames.join(" + ") : (state.search || state.brand || state.series || "自定义筛选");
    var item = {
      id: String(Date.now()),
      name: name,
      state: snapshot,
      resultCount: rows.length,
      createdAt: new Date().toISOString()
    };

    state.histories.push(item);
    state.histories = state.histories.slice(-50);
    cacheHistories();
    renderHistory();
    els.historyStatus.textContent = "正在保存...";

    if (githubHistoryConfigured()) {
      if (!state.githubToken) {
        els.historyStatus.textContent = "已保存在本机；保存 GitHub Token 后可跨设备同步";
        return Promise.resolve();
      }
      return saveGithubHistory(state.histories, 1).then(function () {
        els.historyStatus.textContent = "已保存到 GitHub 私有仓库";
      }).catch(function () {
        els.historyStatus.textContent = "GitHub 保存失败，已保存在本机";
      });
    }

    return fetch(HISTORY_API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ syncId: state.syncId, history: item })
    }).then(function (response) {
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      els.historyStatus.textContent = "已保存到服务端";
    }).catch(function () {
      els.historyStatus.textContent = "服务端保存失败，已保存在本机";
    });
  }

  function bindEvents() {
    bindCellSelection();
    els.mobileRestoreDefaults.addEventListener("click", function () { els.resetFilters.click(); });
    els.mobileViewResults.addEventListener("click", function () {
      els.resultSummary.focus({ preventScroll: true });
      els.resultSummary.scrollIntoView({ block: "start" });
    });
    els.centerFilters.addEventListener("click", function (event) {
      var scope = event.target.dataset.scope;
      if (scope) { resetGroup(scope, event.target.dataset.action === "restore"); }
    });
    els.selectedTags.addEventListener("click", function (event) {
      var id = event.target.dataset.conditionId;
      if (!id) { return; }
      removeCondition(state, id);
      state.page = 1;
      renderEverything();
    });
    els.centerMode.addEventListener("click", function () { state.mode = "center"; renderEverything(); });
    els.tableMode.addEventListener("click", function () {
      state.mode = "table";
      state.expandedSeries.clear();
      renderEverything();
    });
    if (els.centerBrandFilter && els.centerSeriesFilter) {
      els.centerBrandFilter.addEventListener("change", function (event) { state.brand = event.target.value; state.series = ""; state.page = 1; state.cardLimit = 24; renderEverything(); });
      els.centerSeriesFilter.addEventListener("change", function (event) { state.series = event.target.value; state.page = 1; state.cardLimit = 24; renderResultsOnly(); renderCenterFilters(); });
    }
    els.centerFilters.addEventListener("change", function (event) {
      if (event.target.type !== "checkbox") { return; }
      var condition = (state.config.conditions || []).find(function (item) { return item.id === event.target.dataset.conditionId; });
      if (!condition) { return; }
      if (condition.type === "enum") {
        var choices = new Set(state.enumFilters[condition.id]);
        if (event.target.checked) { choices.add(event.target.value); }
        else { choices.delete(event.target.value); }
        if (choices.size) { state.enumFilters[condition.id] = Array.from(choices); }
        else { delete state.enumFilters[condition.id]; }
        event.target.closest("details").querySelector("summary").textContent = conditionTagLabel(condition);
        state.page = 1;
        renderResultsOnly();
        return;
      }
      if (condition.type === "range") {
        if (event.target.checked) { state.rangeFilters[condition.id] = { min: condition.defaultMin || "", max: condition.defaultMax || "" }; }
        else { delete state.rangeFilters[condition.id]; }
      } else {
        if (condition.parentId && !state.featureFilters[condition.parentId]) return;
        if (event.target.checked) { state.featureFilters[condition.id] = true; }
        else { removeCondition(state, condition.id); }
      }
      state.page = 1; state.cardLimit = 24; renderConditions(); renderCenterFilters(); renderResultsOnly();
    });
    els.centerFilters.addEventListener("input", function (event) {
      if (!event.target.dataset.side) { return; }
      var id = event.target.dataset.conditionId;
      var condition = (state.config.conditions || []).find(function (item) { return item.id === id; });
      if (!state.rangeFilters[id]) {
        state.rangeFilters[id] = {
          min: condition && condition.defaultMin != null ? String(condition.defaultMin) : "",
          max: condition && condition.defaultMax != null ? String(condition.defaultMax) : ""
        };
      }
      state.rangeFilters[id][event.target.dataset.side] = event.target.value;
      var checkbox = event.target.closest(".center-condition-item").querySelector('input[type="checkbox"]');
      checkbox.checked = true;
      state.page = 1; state.cardLimit = 24; renderConditions(); renderResultsOnly();
    });
    els.cardList.addEventListener("click", function (event) {
      var toggle = event.target.closest(".series-card-toggle");
      if (!toggle) { return; }
      var key = toggle.dataset.seriesKey;
      if (state.expandedSeries.has(key)) {
        state.expandedSeries.delete(key);
      } else {
        state.expandedSeries.add(key);
      }
      renderResultsOnly();
    });
    els.loadMoreCards.addEventListener("click", function () { state.cardLimit += 24; renderResultsOnly(); });
    els.addSortLevel.addEventListener("click", function () { state.sortLevels.push({ field: state.columns[0] || "", dir: "asc", customOrder: "" }); state.sortField = ""; renderCustomSortPanel(); renderResultsOnly(); });
    els.clearSortLevels.addEventListener("click", function () { state.sortLevels = []; state.sortField = ""; state.sortDir = "asc"; renderCustomSortPanel(); renderTableHead(); renderResultsOnly(); });
    els.customSortLevels.addEventListener("change", function (event) {
      var row = event.target.closest(".sort-level"); if (!row) { return; }
      var level = state.sortLevels[Number(row.dataset.index)]; if (!level) { return; }
      level[event.target.dataset.role] = event.target.value; state.sortField = ""; renderResultsOnly();
    });
    els.customSortLevels.addEventListener("input", function (event) {
      if (event.target.dataset.role !== "customOrder") { return; }
      var row = event.target.closest(".sort-level"); var level = state.sortLevels[Number(row.dataset.index)]; if (!level) { return; }
      level.customOrder = event.target.value; state.sortField = ""; renderResultsOnly();
    });
    els.customSortLevels.addEventListener("click", function (event) {
      var role = event.target.dataset.role; if (["remove", "up", "down"].indexOf(role) === -1) { return; }
      var row = event.target.closest(".sort-level"); var index = Number(row.dataset.index);
      if (role === "remove") { state.sortLevels.splice(index, 1); }
      if (role === "up" && index > 0) { var prev = state.sortLevels[index - 1]; state.sortLevels[index - 1] = state.sortLevels[index]; state.sortLevels[index] = prev; }
      if (role === "down" && index < state.sortLevels.length - 1) { var next = state.sortLevels[index + 1]; state.sortLevels[index + 1] = state.sortLevels[index]; state.sortLevels[index] = next; }
      renderCustomSortPanel(); renderResultsOnly();
    });

    els.globalSearch.addEventListener("compositionstart", function () { state.composing = true; });
    els.globalSearch.addEventListener("compositionend", function (event) {
      state.composing = false;
      state.search = event.target.value;
      state.page = 1;
      renderResultsOnly();
    });
    els.globalSearch.addEventListener("input", function (event) {
      if (state.composing) {
        return;
      }
      state.search = event.target.value;
      state.page = 1;
      renderResultsOnly();
    });

    if (els.brandFilter && els.seriesFilter) {
      els.brandFilter.addEventListener("change", function (event) {
        state.brand = event.target.value;
        state.series = "";
        state.page = 1;
        renderEverything();
      });

      els.seriesFilter.addEventListener("change", function (event) {
        state.series = event.target.value;
        state.page = 1;
        renderResultsOnly();
      });
    }

    els.pageSize.addEventListener("change", function (event) {
      state.pageSize = Number(event.target.value);
      state.page = 1;
      renderResultsOnly();
    });

    els.tableHead.addEventListener("click", function (event) {
      var button = event.target.closest(".sort-button");
      if (!button) {
        return;
      }
      var column = button.dataset.column;
      state.sortLevels = [];
      if (state.sortField === column) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortField = column;
        state.sortDir = "asc";
      }
      renderTableHead();
      renderResultsOnly();
    });

    els.tableHead.addEventListener("compositionstart", function () { state.composing = true; });
    els.tableHead.addEventListener("compositionend", function (event) {
      if (!event.target.classList.contains("filter-input")) {
        return;
      }
      state.composing = false;
      state.columnFilters[event.target.dataset.column] = { operator: "contains", value: event.target.value };
      state.page = 1;
      renderResultsOnly();
    });
    els.tableHead.addEventListener("input", function (event) {
      if (!event.target.classList.contains("filter-input") || state.composing) {
        return;
      }
      state.columnFilters[event.target.dataset.column] = { operator: "contains", value: event.target.value };
      state.page = 1;
      renderResultsOnly();
    });

    els.conditionList.addEventListener("change", function (event) {
      if (event.target.type !== "checkbox") {
        return;
      }
      state.featureFilters[event.target.dataset.conditionId] = event.target.checked;
      if (!event.target.checked) {
        delete state.featureFilters[event.target.dataset.conditionId];
      }
      state.page = 1;
      renderCenterFilters();
      renderSelectedTags();
      renderResultsOnly();
    });

    els.conditionList.addEventListener("click", function (event) {
      if (event.target.tagName !== "BUTTON") {
        return;
      }
      var id = event.target.dataset.conditionId;
      var inputs = els.conditionList.querySelectorAll('input[data-condition-id="' + id + '"][data-side]');
      var value = {};
      inputs.forEach(function (input) {
        value[input.dataset.side] = input.value;
      });
      state.rangeFilters[id] = value;
      state.page = 1;
      renderCenterFilters();
      renderSelectedTags();
      renderResultsOnly();
    });

    els.fieldOperator.addEventListener("change", renderFieldChoices);
    els.fieldSelect.addEventListener("change", renderFieldChoices);
    els.applyFieldFilter.addEventListener("click", function () {
      var value = els.fieldOperator.value === "in" ?
        Array.from(els.fieldChoices.selectedOptions, function (option) { return option.value; }) : els.fieldValue.value.trim();
      if (!els.fieldSelect.value || !value.length) {
        return;
      }
      state.columnFilters[els.fieldSelect.value] = {
        operator: els.fieldOperator.value,
        value: value
      };
      els.fieldValue.value = "";
      state.page = 1;
      renderTableHead();
      renderResultsOnly();
    });

    els.activeFilters.addEventListener("click", function (event) {
      if (event.target.tagName !== "BUTTON") {
        return;
      }
      delete state.columnFilters[event.target.dataset.column];
      renderFieldChoices();
      state.page = 1;
      renderTableHead();
      renderResultsOnly();
    });

    els.columnList.addEventListener("change", function (event) {
      if (event.target.tagName !== "INPUT") {
        return;
      }
      if (event.target.checked) {
        state.visibleColumns.add(event.target.dataset.column);
      } else {
        state.visibleColumns.delete(event.target.dataset.column);
      }
      renderTableHead();
      renderResultsOnly();
    });

    els.columnSearch.addEventListener("input", function (event) {
      state.columnSearch = event.target.value;
      renderColumnList();
    });

    els.showCoreColumns.addEventListener("click", function () {
      state.visibleColumns = new Set();
      (state.config.defaultVisibleColumns || []).forEach(function (column) {
        if (state.columns.indexOf(column) !== -1) {
          state.visibleColumns.add(column);
        }
      });
      renderTableHead();
      renderColumnList();
      renderResultsOnly();
    });

    els.showAllColumns.addEventListener("click", function () {
      state.visibleColumns = new Set(state.columns);
      renderTableHead();
      renderColumnList();
      renderResultsOnly();
    });

    els.resetFilters.addEventListener("click", function () {
      state.columnFilters = {};
      state.rangeFilters = cloneDefaultRangeFilters();
      state.featureFilters = cloneDefaultFeatureFilters();
      state.enumFilters = cloneDefaultEnumFilters();
      state.search = "";
      state.brand = "";
      state.series = "";
      state.sortField = "";
      state.sortDir = "asc";
      state.sortLevels = [];
      state.cardLimit = 24;
      state.page = 1;
      els.globalSearch.value = "";
      renderEverything();
    });

    els.prevPage.addEventListener("click", function () {
      state.page = Math.max(1, state.page - 1);
      renderResultsOnly();
    });

    els.nextPage.addEventListener("click", function () {
      state.page += 1;
      renderResultsOnly();
    });

    function jumpToPage() {
      var pageCount = Math.max(1, Math.ceil(getFilteredRows().length / state.pageSize));
      var rawValue = els.pageJump.value.trim();
      var requested = Number(rawValue);
      if (!rawValue || !Number.isInteger(requested)) {
        els.pageJump.value = String(state.page);
        return;
      }
      state.page = Math.min(pageCount, Math.max(1, requested));
      renderResultsOnly();
    }

    els.goPage.addEventListener("click", jumpToPage);
    els.pageJump.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        jumpToPage();
      }
    });

    els.saveHistory.addEventListener("click", saveRemoteHistory);
    els.copySyncId.addEventListener("click", function () {
      navigator.clipboard.writeText(state.syncId).catch(function () {});
      els.historyStatus.textContent = "同步码已复制";
    });
    els.loadHistory.addEventListener("click", function () {
      state.syncId = els.historySyncId.value.trim();
      localStorage.setItem(STORAGE_SYNC_KEY, state.syncId);
      loadRemoteHistory();
    });
    els.saveGithubToken.addEventListener("click", function () {
      var token = els.githubToken.value.trim();
      if (!token) {
        els.historyStatus.textContent = "Token 留空，继续使用本机已有设置";
        return;
      }
      state.githubToken = token;
      localStorage.setItem(STORAGE_GITHUB_TOKEN_KEY, token);
      els.githubToken.value = "";
      els.githubToken.placeholder = "已保存，留空保持不变";
      loadRemoteHistory();
    });
    els.clearGithubToken.addEventListener("click", function () {
      state.githubToken = "";
      localStorage.removeItem(STORAGE_GITHUB_TOKEN_KEY);
      els.githubToken.value = "";
      els.githubToken.placeholder = "仅保存在本机";
      els.historyStatus.textContent = "GitHub Token 已清除，当前使用本机缓存";
    });
    els.historyList.addEventListener("click", function (event) {
      var button = event.target.closest("button[data-history-id]");
      if (!button) {
        return;
      }
      var item = state.histories.find(function (history) { return history.id === button.dataset.historyId; });
      if (item) {
        applySnapshot(item.state || {});
      }
    });

    els.exportCsv.addEventListener("click", exportCurrentCsv);
    els.exportJson.addEventListener("click", exportCurrentJson);
  }

  function initializeRows(rows, observations) {
    var normalized = normalizeRowColumns((Array.isArray(rows) ? rows : []).map(function (row) {
      var next = Object.assign({}, row);
      if (!next["品牌"] && next["brand"]) {
        next["品牌"] = next["brand"];
      }
      return next;
    }));
    state.rows = PhoneCore.prepareRows(normalized, state.config, observations);
    renderDatasetCounts();
    state.expandedSeries.clear();
    state.seriesViewSignature = "";
    state.cardLimit = 24;
    state.rangeFilters = cloneDefaultRangeFilters();
    state.featureFilters = cloneDefaultFeatureFilters();
    state.enumFilters = cloneDefaultEnumFilters();
    state.columns = buildColumns(state.rows);
    state.visibleColumns = new Set();
    (state.config.defaultVisibleColumns || []).forEach(function (column) {
      if (state.columns.indexOf(column) !== -1) {
        state.visibleColumns.add(column);
      }
    });
    if (!state.visibleColumns.size) {
      state.visibleColumns = new Set(state.columns.slice(0, Math.min(18, state.columns.length)));
    }
  }

  function loadData() {
    return Promise.all([
      fetchJson("filter_conditions.json?t=" + Date.now()).catch(function () { return fallbackConfig; }),
      fetchJson("data/manifest.json?t=" + Date.now()).catch(function () { return null; })
    ]).then(function (results) {
      state.config = Object.assign({}, fallbackConfig, results[0] || {});
      state.manifest = results[1];
      var latestPath = state.manifest && state.manifest.files && state.manifest.files.latestJson || "data/latest.json";
      // CDN 缓存绕过（2026-08-11：Pages _headers 未生效，latest.json 仍 max-age=600）：
      // 用 manifest.updatedAt 作版本参数——数据更新则 URL 变化（CDN miss 拉新），
      // 数据未变则 URL 相同（CDN 命中缓存——不重复下载 11MB）。
      var ts = (state.manifest && state.manifest.updatedAt) ? encodeURIComponent(state.manifest.updatedAt) : String(Date.now());
      var observationPath = state.manifest?.files?.observations;
      var extra = typeof observationPath === "string" && observationPath ?
        fetchJson(observationPath + "?t=" + ts).catch(function () { return null; }) : null;
      return Promise.all([fetchJson(latestPath + "?t=" + ts), extra]).then(function (payload) {
        initializeRows(payload[0], payload[1]);
        var dateText = "最新数据";
        if (state.manifest) {
          if (state.manifest.updatedAt) {
            try {
              var dt = new Date(state.manifest.updatedAt);
              if (isNaN(dt.getTime())) { throw new Error("invalid date"); }
              var pad = function (n) { return n < 10 ? "0" + n : n; };
              dateText = "数据生成 " + dt.getFullYear() + "-" + pad(dt.getMonth() + 1) + "-" + pad(dt.getDate()) + " " + pad(dt.getHours()) + ":" + pad(dt.getMinutes());
            } catch (e) {
              dateText = "数据日期 " + (state.manifest.date || "未知");
            }
          } else if (state.manifest.date) {
            dateText = "数据日期 " + state.manifest.date;
          }
        }
        els.dataMeta.textContent = dateText + " · 收录 " + state.rows.length + " 条记录" +
          (observationPath && !payload[1] ? " · 附加来源和报价暂不可用" : "");
      }).catch(function () {
        initializeRows(SAMPLE_ROWS);
        els.dataMeta.textContent = "最新数据加载失败 · 当前显示预览示例";
      });
    });
  }

  function initSync() {
    state.syncId = localStorage.getItem(STORAGE_SYNC_KEY) || DEFAULT_SYNC_ID || generateSyncId();
    localStorage.setItem(STORAGE_SYNC_KEY, state.syncId);
    state.githubToken = localStorage.getItem(STORAGE_GITHUB_TOKEN_KEY) || "";
    if (state.githubToken) {
      els.githubToken.placeholder = "已保存，留空保持不变";
    }
    loadCachedHistories();
    renderHistory();
    return loadRemoteHistory();
  }

  if (!PhoneCore) {
    els.dataMeta.textContent = "筛选组件加载失败，请刷新页面";
    return;
  }
  bindEvents();
  loadData().then(function () {
    renderEverything();
    initSync();
  });
}());
