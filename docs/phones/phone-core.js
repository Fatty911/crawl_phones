(function (shared) {
  "use strict";
  const internalFields = new Set(["型号键", "版本键", "来源记录", "字段证据", "补抓字段", "沿用基线", "关联手机ID", "手机ID", "_observations"]);
  const internal = key => internalFields.has(key) || key.startsWith("_");
  const clean = value => String(value ?? "").normalize("NFKC").replace(/[>]+/g, "").trim();
  const fold = value => clean(value).toLowerCase();
  const unique = values => Array.from(new Set(values));
  const parts = text => shared.splitEnumList(clean(text), c => c === "|");
  const denied = value => /不支持|未支持|未配备|不具备|没有|未开放|不提供|未安装|不带|^无(?!线)|^(?:否|0|false|×)$/i.test(value);
  const capacity = (value, unit) => Number(value) * (/^t/i.test(unit) ? 1024 : 1);
  const amounts = (text, regexp) => unique(Array.from(clean(text).matchAll(regexp), m => Number(m[1].replaceAll(",",""))));
  const isPrice = field => /^(价格|最新报价|首发价|上市价格|参考报价|电商最低报价)$/.test(field);
  const units = {
    "电池": /(\d+(?:\.\d+)?)\s*mAh/gi, "机身重量": /(\d+(?:\.\d+)?)\s*(?:g\b|克)/gi,
    "机身宽度": /(\d+(?:\.\d+)?)\s*(?:mm\b|毫米)/gi,
    "屏幕尺寸": /(\d+(?:\.\d+)?)\s*(?:英寸|吋|")/g, "屏幕刷新率": /(\d+(?:\.\d+)?)\s*Hz/gi,
    "机身厚度": /(\d+(?:\.\d+)?)\s*mm/gi, "屏幕亮度": /(\d+(?:\.\d+)?)\s*(?:nit|尼特)/gi,
    "有线充电": /(\d+(?:\.\d+)?)\s*[wW瓦]/g, "无线充电": /(\d+(?:\.\d+)?)\s*[wW瓦]/g
  };
  function capacities(value) {
    const result = [];
    let cardLimit = false;
    for (const segment of parts(value)) {
      if (/查看所有|是什么|虚拟|加速|融合/.test(segment)) continue;
      if (cardLimit && /^(?:最大(?:支持)?)?\s*\d+(?:\.\d+)?\s*[GT]B$/i.test(segment)) {
        cardLimit = false;
        continue;
      }
      const boundary = segment.search(/(?:不?支持|最大)?\s*(?:(?:最大)?支持)?\s*(?:\d+\s*[GT]B\s*)?(?:容量扩展|扩展|拓展|micro\s*sd|(?:tf|sd|nm)\s*卡|存储卡|内存卡)/i);
      const main = boundary < 0 ? segment : segment.slice(0,boundary);
      for (const m of main.matchAll(/(?:^|[^\d.])(\d+(?:\.\d+)?)\s*([GT]B)\b/gi)) {
        result.push(capacity(m[1], m[2]));
      }
      cardLimit = boundary >= 0 && result.length > 0 && !/不支持|\d+\s*[GT]B/i.test(segment.slice(boundary));
    }
    return unique(result);
  }
  function identitySpec(row) {
    const name = clean(row.型号);
    const pair = name.match(/(?:^|[\s(])(\d+)\s*(?:GB?)?\s*[+/]\s*(\d+)\s*([GT]B?)\b/i);
    const single = name.match(/(?:^|[\s(])(\d+)\s*([GT]B)(?=[)/\s]|$)/i);
    const memory = capacities(row.内存), storage = capacities(row.存储);
    const ram = pair ? +pair[1] : null;
    const rom = pair ? capacity(pair[2], pair[3]) : single ? capacity(single[1], single[2]) : null;
    const conflict = (ram && memory.length && !memory.includes(ram)) || (rom && storage.length && !storage.includes(rom));
    const mem = ram ? [ram] : memory, disk = rom ? [rom] : storage;
    const version = String(row.版本键 || "");
    const suffix = version.slice(version.lastIndexOf("|") + 1);
    const valid = disk.length === 1 && (suffix === String(disk[0]) ||
      (mem.length === 1 && suffix === mem[0] + "+" + disk[0]));
    const wrongKey = version && (!valid || (row.型号键 && version !== row.型号键 + "|" + suffix));
    return {memory:mem, storage:disk, conflict:Boolean(conflict || wrongKey || row.字段证据?.版本核对?.状态 === "冲突")};
  }
  function chargeParts(value) {
    return parts(clean(value).replace(/[()；;\/+和及]|以及|同时|但是?|并且?|且|而|但|、/g, "|"));
  }
  function chargeScope(value, key) {
    if (/OTG|有线反|反向有线/i.test(value)) return "有线反向充电";
    if (/反向无线|无线反/.test(value)) return "无线反向充电";
    if (/反向|反充/.test(value)) return key.includes("无线") ? "无线反向充电" : "反向充电";
    if (/无线|MagSafe|Qi\b/i.test(value)) return "无线充电";
    if (/有线/.test(value)) return "有线充电";
    if (key === "无线反充") return "无线反向充电";
    return key === "快充协议" ? "有线充电" : key;
  }
  function chargePower(value, key) {
    const values = chargeParts(value).filter(p => chargeScope(p,key) === key);
    if (values.some(denied)) return [];
    return unique(values.flatMap(p => /^\d+(\.\d+)?$/.test(p) ? [Number(p)] : amounts(p, units[key])));
  }
  function readings(row, field) {
    const raw = clean(row[field]);
    if (field === "机身宽度" && row._sizeConflict) return [];
    if (field === "机身宽度" || field === "机身重量") {
      if (/^(?:约\s*)?\d+(\.\d+)?$/.test(raw)) {
        const n = Number(raw.replace(/^约\s*/, ""));
        return n > 0 ? [n] : [];
      }
      return amounts(raw, units[field]).filter(n => n > 0 && (field !== "机身重量" || n > 5));
    }
    if (field === "内存" || field === "存储") {
      const spec = row._spec || identitySpec(row);
      return spec.conflict ? [] : field === "存储" ? spec.storage : spec.memory;
    }
    if (field === "电池") {
      for (const value of [row.电池典型容量, row.典型容量]) {
        const explicit = clean(value);
        if (/^\d+(\.\d+)?$/.test(explicit)) return [Number(explicit)];
        const typical = amounts(explicit, units.电池);
        if (typical.length) return typical;
      }
    }
    if (!raw) return [];
    if (isPrice(field)) {
      const quotes = parts(raw).flatMap(part => /^(\d+(?:\.\d+)?)\s*元?$/.test(part) ?
        [parseFloat(part)] : amounts(part, /[¥￥]\s*(\d+(?:,\d{3})*(?:\.\d+)?)/g));
      return unique(quotes.filter(v => v > 0));
    }
    if (/^\d+(\.\d+)?$/.test(raw)) return [Number(raw)];
    if (!Object.hasOwn(units, field)) return [];
    if (field === "电池") {
      return unique(parts(raw).filter(p => !/额定|最小/.test(p)).flatMap(p => amounts(p, units.电池)));
    }
    if (/充电$/.test(field)) return chargePower(raw,field);
    return amounts(raw, units[field]);
  }
  function number(row, field) {
    const values = readings(row, field);
    return values.length ? Math.min(...values) : null;
  }
  function modelIdentity(row) {
    const name = clean(row.型号).replace(/\((?:\d+\s*(?:GB?)?\s*[+/]\s*\d+\s*[GT]B?|\d+\s*[GT]B)(?:\/([^()]+))?\)/gi,
      (_, edition) => edition ? "(" + edition + ")" : "").replace(/\s+(?:\d+\s*(?:GB?)?\s*[+/]\s*\d+\s*[GT]B?|\d+\s*[GT]B)$/i, "").trim();
    const brand = fold(row.品牌 || row.brand);
    const normalized = fold(name).replace(/\s+/g, "");
    return {key: row.型号键 || brand + "|" + normalized, name: row._familyName || name || "未命名型号"};
  }
  function inWindow(row, now = new Date()) {
    const local = new Date(now.getTime() + 28800000);
    const high = local.getUTCFullYear() * 12 + local.getUTCMonth();
    for (const key of ["上市时间", "国内发布时间", "发布时间", "发布日期", "上市日期"]) {
      const match = clean(row[key]).match(/(?:^|[^\d])((?:19|20)\d{2})(?!\d)(?:\s*[年./-][,\s]*(\d{1,2})(?!\d)(?:[月./-]\s*(\d{1,2})(?!\d))?)?/);
      if (!match) continue;
      const start = Number(match[1]) * 12;
      if (!match[2]) return start <= high && start + 11 >= high - 35;
      const month = Number(match[2]);
      if (start + month - 1 === high && Number(match[3]) > local.getUTCDate()) return false;
      return month > 0 && month <= 12 && start + month - 1 >= high - 35 && start + month - 1 <= high;
    }
    return false;
  }
  function chipModels(row) {
    const raw = clean(row.处理器型号 || row.处理器 || row.CPU型号).replace(/[®™]/g,"")
      .replace(/\+(?=Balong)/gi," ").replace(/(\d[s+]?)(?=Gen\s*\d|Elite|Pro|Ultra|Plus|Max|Super)/gi,"$1 ")
      .replace(/Elite(?=Gen\d)/gi,"Elite ")
      .replace(/(?:更多|点击型号|•|手机性能排行)[^|;]*/g, "");
    const chips = [];
    const ram = row._spec?.memory, disk = row._spec?.storage;
    const other = raw.match(/^(.*?)\((\d+)GB版本为([^)]+)\)/i);
    const value = other && disk?.length === 1 ? (disk[0] === +other[2] ? other[3] : other[1]) : raw;
    for (let part of value.split(/[|;，,]|(?:\(\d+GB版本为)/)) {
      const version = part.match(/\((\d+)GB\s*(?:RAM|内存)版本/i);
      if (version && ram?.length === 1 && +version[1] !== ram[0]) continue;
      const gen = part.match(/第([一二三四五六七八九\d])代/);
      const generation = gen ? Number(gen[1]) || "一二三四五六七八九".indexOf(gen[1]) + 1 : 0;
      part = part.replace(/至尊版/g," Elite ").replace(/Snapdragon/ig,"骁龙")
        .replace(/Dimensity/ig,"天玑").replace(/Kirin/ig,"麒麟").replace(/\(for Galaxy\)/ig," for Galaxy");
      const match = part.match(/(骁龙|天玑|麒麟|Exynos|Helio|Tensor|玄戒|展锐|展讯|Unisoc|MTK?|苹果|Apple|^)(?:\s*)([AGTOP]?\d{1,5}[a-z]?\+?)(?![\d.])/i);
      if (!match) continue;
      let prefix = match[1], code = match[2].toUpperCase();
      if (/^(?:苹果|Apple)?$/i.test(prefix)) {
        if (!/^A[12]\d$/.test(code)) continue;
        prefix = "Apple";
      }
      if (/^(展锐|展讯|Unisoc)$/i.test(prefix)) prefix = "紫光展锐";
      if (prefix === "骁龙") code = code.replace("S","s");
      const tail = part.slice(match.index + match[0].length).trim();
      const edition = tail.match(/^-?(Elite|Pro|Plus|Ultra|Max|Super)\b/i)?.[1];
      const suffix = edition ? " " + edition.toLowerCase().replace(/^./, s => s.toUpperCase()) : "";
      const number = tail.match(/\bGen\s*(\d+)/i)?.[1] || generation;
      const galaxy = /for Galaxy/i.test(tail) ? " for Galaxy" : "";
      chips.push(prefix + " " + code + suffix + (number ? " Gen" + number : "") + galaxy);
    }
    return unique(chips).join("|");
  }

  function hasNfc(row) {
    const direct = parts(row.NFC).filter(Boolean);
    const claims = ["无线连接","手机类型","感应器","其它性能","连接与共享"].flatMap(key => parts(row[key]))
      .filter(text => /NFC/i.test(text));
    const all = direct.concat(claims);
    return !all.some(text => denied(text) || /选配|部分|仅限|不含|无NFC|未知|待定/i.test(text)) &&
      (direct.some(text => /^(?:支持|是|有|●|√|true|1)$/i.test(text)) || all.some(text => /NFC/i.test(text)));
  }

  function magnetic(row, catalog) {
    const direct = clean(row.磁吸无线充电);
    const wireless = clean(row.无线充电);
    const text = [direct,wireless,row.充电,row.充电方式,row.快充协议].map(clean).join("|");
    if (denied(direct) || /^(?:否|无|不支持|未配备|0|false)$/i.test(wireless) ||
        /(?:不支持|不具备|无内置|没有|未配备|不含|不带|并非|无)(?:原生|内置)?\s*(?:磁吸|MagSafe|Pixelsnap|无线充电)/i.test(text) ||
        /Qi\s*2(?:\.\d+)?\s*Ready|(?:需|配合|搭配|通过|戴上|仅限|依赖)[^|;]{0,20}(?:壳|套|贴|磁环)/i.test(text)) return "";
    const name = fold(modelIdentity({...row,_familyName:""}).name).replace(/\s+/g,"").replace(/^(?:apple\(苹果\)|苹果|apple|google|谷歌)/,"");
    const brand = fold(row.品牌 || row.brand);
    const ref = catalog?.find(group => (!brand || group.brands.some(alias => fold(alias) === brand)) &&
      group.models.some(phone => fold(phone).replace(/\s+/g,"") === name));
    if (ref) return ref.source;
    if (/^(?:iphone|pixel|hmd)/.test(name) ||
        catalog?.some(group => group.brands.some(alias => fold(alias) === brand))) return "";
    if (/^(?:支持|是|有|●|√|true)$/i.test(direct)) return "规格";
    return text.split(/[|;，,]/).some(part => !denied(part) && !/壳|贴片|保护套|选配|部分|反向|反充|配件|外设|兼容.*充电器|暂未|不支持/i.test(part) &&
      /MagSafe|Pixelsnap|磁吸(?:式)?无线(?:快|闪|秒)?充|(?:无线充电|无线快充).{0,6}磁吸|Qi\s*2(?:\.\d+)?\s*MPP/i.test(part)) ||
      /^(?:支持)?(?:原生|内置)?磁吸(?:式)?(?:充电)?$/i.test(wireless) ? "规格" : "";
  }

  function fingerprint(row) {
    const direct = ["指纹类型","指纹识别","指纹识别工艺"].flatMap(key => parts(row[key]));
    const extra = ["生物识别设计","感应器","特色功能","屏幕"].flatMap(key => parts(row[key]))
      .filter(s => /指纹/.test(s) && !/防指纹|抗指纹/.test(s));
    const claims = direct.concat(extra).filter(s => !denied(s) && !/部分|选配|仅限/.test(s))
      .map(s => s.replace(/非超声波?/g,""));
    const evidence = claims.join("|").replace(/超声波?(?:距离|接近|测距|传感器)/g, "");
    const optical = /光学|光电|短焦|薄型光学/.test(evidence);
    const sound = /超声(?:波)?/.test(evidence);
    const screen = /屏下|屏内|屏幕指纹|屏幕下|屏上指纹|显示屏指纹/.test(evidence) || optical;
    const side = /侧面|侧边|侧置|后置|背部|电源键/.test(evidence);
    const other = side || /电容/.test(evidence);
    const types = [screen && "屏下", sound && "超声波", optical && "光学", side && "侧边",
      /电容/.test(evidence) && "电容式"].filter(Boolean);
    const conflict = sound && (optical || other || direct.concat(extra).some(s => /(?:非|不支持|没有|无)超声/.test(s)));
    return {label:types.join("|"), allowed:!conflict && (!screen || sound)};
  }

  function project(row, config) {
    const screen = clean(row.屏幕);
    const screenFields = {
      "屏幕尺寸": /\d+(?:\.\d+)?\s*(?:英寸|吋)/ig,
      "屏幕分辨率": /\d{3,4}\s*[x×*]\s*\d{3,4}/ig,
      "屏幕材质": /(?:Super\s+)?(?:AMOLED|OLED|LCD|TFT|IPS|Mini\s*LED)/ig,
      "屏幕亮度": /\d+(?:\.\d+)?\s*(?:nits?|尼特)/ig,
      "调光方式": /(?:(?:\d+(?:\.\d+)?\s*k?Hz\s*)?(?:高频|低频)?PWM|类?DC)(?:调光)?/ig
    };
    for (const [key, pattern] of Object.entries(screenFields)) {
      if (!row[key]) {
        const values = screen.match(pattern);
        if (values) row[key] = unique(values).join("|");
      }
    }
    if (!row.屏幕刷新率) {
      const hz = parts(row.刷新率 || screen).filter(p => !/调光|pwm|采样|触控/i.test(p))
        .flatMap(p => amounts(p, units.屏幕刷新率)).filter(n => n >= 1 && n <= 500);
      if (hz.length) row.屏幕刷新率 = unique(hz).map(n => n + "Hz").join("|");
    }
    if (!readings(row,"机身宽度").length) {
      const size = clean(row.机身尺寸).match(/^\s*\d+(?:\.\d+)?\s*(?:mm|毫米)?\s*[×x*]\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*[×x*]\s*\d+(?:\.\d+)?\s*(?:mm|毫米)?$/i);
      if (size) row.机身宽度 = size[1] + " mm";
    }
    const widths = readings(row, "机身宽度");
    const diagonals = readings(row, "屏幕尺寸");
    const lengths = amounts(row.机身长度, units.机身宽度);
    const dimensions = clean(row.机身尺寸).match(/^(\d{2,3}(?:\.\d+)?)\s*(?:mm|毫米)?\s*[×x*]/i);
    if (!lengths.length && dimensions) lengths.push(Number(dimensions[1]));
    if (widths.length === 1 && lengths.length === 1 && diagonals.length === 1 &&
        !/折叠|展开|内屏|外屏|fold|flip/i.test([row.型号,row.机身尺寸,row.屏幕,row.手机类型].join("|")) &&
        !row._官网核验?.fields?.机身宽度 && diagonals[0] * 25.4 > Math.hypot(lengths[0],widths[0]) + 2) {
      row._sizeConflict = true;
      row.尺寸核对 = "屏幕对角线超过机身对角线，宽度待核";
    }
    row.处理器型号 = chipModels(row);
    const official = row._官网核验?.fields;
    const verifiedFinger = official?.指纹识别?.官网;
    row._finger = verifiedFinger && verifiedFinger !== "屏下指纹" ? fingerprint({指纹识别:verifiedFinger}) : fingerprint(row);
    row.指纹类型 = row._finger.label;
    row._nfc = official?.NFC ? official.NFC.官网 === "支持" : hasNfc(row);
    if (row._nfc && (!row.NFC || row.NFC === "-")) row.NFC = "支持";
    row._magnetic = magnetic(row, config?.magneticModels);
    row.磁吸无线充电 = row._magnetic ? "支持" : "未确认";
    const ram = clean(row.内存).match(/LPDDR[0-9]+[A-Z]*(?:\s*Ultra)?/ig);
    if (ram && !row.内存技术) row.内存技术 = unique(ram).join("|");
    const status = clean(row.销售状态 || row.在售状态 || row.上市状态 || row.是否在售);
    row.销售状态 = /^(?:已?停售|已?下架|已?停产|不在售|否)$/.test(status) ? "停售" :
      /^(?:在售|正在销售|销售中|是)$/.test(status) ? "在售" : /^(未上市|尚未上市|即将上市)$/.test(status) ? "未上市" : "未知";
    if (row.上市价格 && !row.首发价) row.首发价 = row.上市价格;
  }
  function prepareRows(rows, config, observations) {
    const aliases = Object.entries(config?.columnAliases || {});
    const families = new Map();
    return rows.map(original => {
      const row = {...original};
      const identity = modelIdentity(row);
      if (!families.has(identity.key)) families.set(identity.key,identity.name);
      row._familyName = families.get(identity.key);
      for (const [field, names] of aliases) {
        if (!names.some(name => Object.hasOwn(row,name))) continue;
        const values = [field,...names].map(name => row[name]).filter(v => clean(v) && clean(v) !== "-");
        row[field] = unique(values).join("|");
        for (const alias of names) if (alias !== field) delete row[alias];
      }
      const spec = identitySpec(row);
      row._spec = spec;
      if (spec.conflict) {
        row.版本核对 = "型号与容量冲突";
        row.版本键 = "";
        const pending = {};
        for (const field of Object.keys(row)) {
          if (isPrice(field) || field === "报价日期") {
            if (row[field] && row[field] !== "-") pending[field] = row[field];
            delete row[field];
          }
        }
        if (Object.keys(pending).length) row.字段证据 = {...row.字段证据, 待核报价:{状态:"待核",值:pending}};
        if (Array.isArray(row.来源记录)) row.来源记录 = row.来源记录.map(item => ({...item,price:""}));
      }
      if (!Object.hasOwn(row, "版本键") && !spec.conflict && spec.storage.length === 1 && spec.memory.length <= 1) {
        row.版本键 = modelIdentity(row).key + "|" + [...spec.memory, ...spec.storage].join("+");
      }
      const key = row.版本键 || row.型号键;
      const info = key && !spec.conflict && observations?.schema === 1 && Object.hasOwn(observations.rows || {}, key) ? observations.rows[key] : null;
      if (info) {
        row._observations = info;
        const latest = Array.isArray(info.prices) ? info.prices.filter(v => v.price > 0 && /^\d{4}-\d{2}-\d{2}$/.test(v.date))
          .sort((a,b) => b.date.localeCompare(a.date) || a.price - b.price)[0] : null;
        if (latest) {
          row.最新报价 = latest.price;
          row.报价日期 = latest.date;
        }
        if (row.版本键 && info.oem?.fields) {
          for (const [field, value] of Object.entries(info.oem.fields)) {
            if (!Object.hasOwn(units, field) && !["处理器","屏幕","屏幕分辨率","电池典型容量"].includes(field)) continue;
            if (!value || /^(无(?!线)|否|不支持|未配备)/.test(clean(row[field]))) continue;
            if (field === "电池") row.电池典型容量 = value;
            if (field === "屏幕" && row.屏幕) row.屏幕尺寸 = value;
            else row[field] = value;
          }
        }
      }
      const audit = row._官网核验;
      if (audit && !spec.conflict && audit.key && audit.key === key &&
          audit.scope === (row.版本键 ? "SKU" : "型号") && audit.fields) {
        for (const field of ["机身宽度","机身重量","屏幕尺寸","屏幕分辨率","屏幕刷新率","处理器","指纹识别","NFC","电池","有线充电","无线充电","内存类型","存储类型"]) {
          const official = audit.fields[field]?.官网;
          if (!official || (field === "指纹识别" && official === "屏下指纹" && row.指纹识别)) continue;
          if (field === "电池") row.电池典型容量 = official;
          if (field === "无线充电" && /磁吸|MagSafe|Pixelsnap/i.test(clean(row.无线充电))) continue;
          row[field] = official;
        }
      } else if (audit) {
        delete row._官网核验;
        delete row.官网核验;
      }
      project(row, config);
      return row;
    });
  }
  function evidence(row) {
    const fields = row.字段证据 || {};
    const oem = row.版本键 && row._observations?.oem?.fields || {};
    const list = unique([...Object.keys(fields), ...Object.keys(oem)]).map(field => {
      const note = fields[field];
      const values = Object.entries(note?.值 || {}).map(([source,value]) => ({source, value:note?.原值?.[source] || value}));
      if (Object.hasOwn(oem, field)) values.push({source:"厂商官网", value:oem[field]});
      const accepted = Object.hasOwn(oem,field) && (row[field] === oem[field] || (field === "屏幕" && row.屏幕尺寸 === oem[field]));
      return {field, status: accepted ? "官网核对" : note?.状态 || "待核", values};
    });
    const audit = row._官网核验;
    if (audit) {
      for (const [key, note] of Object.entries(audit.fields)) {
        const values = Object.entries(note.原值).map(([source,value]) => ({source,value}));
        values.push({source:"厂商官网",value:note.官网});
        list.unshift({field:key + "（" + audit.scope + "）", status:note.状态, values});
      }
    }
    if (row._宽度补证?.版本 && row._宽度补证.版本 === row.版本键) {
      list.push({field:"机身宽度",status:"历史补证",values:[{source:row._宽度补证.来源,value:row._宽度补证.原值}]});
    }
    if (row._sizeConflict) list.unshift({field:"机身宽度",status:"待核",values:[
      {source:"原值",value:row.机身宽度},{source:"尺寸核对",value:row.尺寸核对}
    ]});
    if (row.版本核对) list.unshift({field:"版本",status:"冲突",values:[{source:"型号",value:row.型号},{source:"规格",value:[row.内存,row.存储].join(" / ")}]});
    if (!Object.keys(fields).length && row.交叉验证差异 && row.交叉验证差异 !== "-") {
      list.push({field:"原始差异",status:"待核",values:[{source:row.数据来源,value:row.交叉验证差异}]});
    }
    return list;
  }
  function sources(row) {
    const entries = [...(Array.isArray(row.来源记录) ? row.来源记录 : [])];
    if (row._magnetic?.startsWith("https://")) entries.push({source:"磁吸无线充电依据", url:row._magnetic});
    if (row._官网核验) entries.push({source:"厂商官网（" + row._官网核验.scope + "）",url:row._官网核验.url,date:row._官网核验.checkedAt});
    const info = row._observations;
    if (info?.oem) entries.push({source:"厂商官网",url:info.oem.url,date:info.oem.checkedAt});
    if (Array.isArray(info?.prices)) entries.push(...info.prices);
    return entries.map(item => ({...item, url:/^https:\/\/[a-z0-9.-]+\/[^\s]*$/i.test(item.url) ? item.url : ""}));
  }
  function wirelessCharging(row) {
    const proof = row._magnetic ?? magnetic(row);
    let supported = Boolean(proof?.startsWith("https://"));
    const wireless = /无线(?:快|闪|秒|超)?充|[W瓦]\s*无线$|(?:Qi(?:2(?:\.\d+)?)?|MagSafe|Pixelsnap)\b/i;
    const restricted = /选配|部分|仅限|仅.*(?:版|机型|GB|TB)|限.*版本|需.*接收|待确认|未确认|待核|未知|不确定|未说明|待定|暂无|不详|未公布|未披露|未明确|尚不清楚/i;
    const negative = /不含无线|未支持|无法|不可用|不能|不具备|未配备|无此功能|不提供|不兼容|无此项|(?:^|[^\d.])0(?:\.0+)?\s*[W瓦]/i;
    for (const key of ["无线充电", "充电", "充电方式", "快充", "快充协议"]) {
      const direct = key === "无线充电";
      const text = clean(row[key]).replace(/但是?|同时|以及|并且?|且|而|[()，,。;、+/和及]/g, "|");
      const claims = parts(text).filter(part => !/反向|反充|OTG/i.test(part))
        .filter(part => !/有线/.test(part) || /无线/.test(part))
        .filter(part => !/充电器|充电板|保护壳/.test(part) || /无线(?:快|闪|秒|超)?充(?:电)?(?:需|须|另购)/.test(part));
      if (!direct && !claims.some(part => wireless.test(part))) continue;
      if (claims.some(part => denied(part) || negative.test(part) || restricted.test(part))) return false;
      if (claims.some(part => wireless.test(part) || (direct &&
          /^(?:支持|是|有|●|√|true|(?:支持|最大|最高|可达|\s)*[1-9]\d*(?:\.\d+)?(?:\s*[W瓦]\s*(?:快充|闪充|秒充|充电|超充)?)?)$/i.test(part)))) {
        supported = true;
      }
    }
    return supported || Boolean(proof && !/充电器|充电板|保护壳/.test([row.无线充电,row.充电,row.充电方式,row.快充协议].join("|")));
  }

  function feature(row, condition) {
    if (condition.id === "nfc") return row._nfc ?? hasNfc(row);
    if (condition.id === "wireless_charging") return wirelessCharging(row);
    if (condition.id === "magnetic_wireless_charging") return Boolean(row._magnetic ?? magnetic(row));
    if (condition.id === "ultrasonic_only") return (row._finger || fingerprint(row)).allowed;
    const states = [];
    const charging = /charging|reverse_wireless/.test(condition.id);
    for (const key of condition.fields || []) {
      const direct = key === condition.fields[0] || key === condition.label;
      for (const value of charging ? chargeParts(row[key]) : parts(row[key])) {
        if (/^(?:-+|待定|未知|暂无|未说明|待确认)$/.test(value)) continue;
        const keyword = condition.keywords.some(word => fold(value).includes(fold(word)));
        if (charging) {
          const scope = chargeScope(value,key);
          if (condition.id === "fast_charging") {
            if (scope !== "有线充电" && !(scope === "充电" && keyword)) continue;
            if (denied(value)) { states.push("absent"); continue; }
            if (!keyword && !chargePower(value,"有线充电").some(n => n >= condition.minWatts)) continue;
          } else if (scope !== condition.fields[0]) continue;
        } else if (!direct && !keyword) continue;
        if (denied(value)) states.push("absent");
        else if (/部分|选配|仅限/.test(value)) states.push("optional");
        else if (keyword || condition.id === "fast_charging" || (direct && /^(支持|是|有|●|√|true)$/i.test(value)) ||
                 (charging && !condition.requireKeyword && /^(?:支持)?\s*[1-9]\d*(?:\.\d+)?(?:\s*[wW瓦]|$)/.test(value))) states.push("standard");
      }
    }
    return shared.resolveAvailability(states, condition.id, state => [condition.id, state]) === "standard";
  }
  function members(row, field) {
    return shared.enumMembers([row[field]], parts, term => term === "-" ? "" : term);
  }
  function choices(rows, field) {
    return unique(rows.flatMap(row => members(row,field))).sort((a,b) => a.localeCompare(b, "zh-CN", {numeric:true}));
  }
  function matchesField(row, field, filter) {
    const {operator, value} = filter;
    const text = fold(row[field]);
    if (operator === "in") return shared.matchesEnum(value.map(fold), members(row,field).map(fold), [text]);
    if (operator === "equals") return text === fold(value);
    if (operator === "contains") return text.includes(fold(value));
    if (operator === "notContains" || operator === "not_contains") return !text.includes(fold(value));
    if (operator !== "gte" && operator !== "lte") return false;
    return readings(row,field).some(n => operator === "gte" ? n >= Number(value) : n <= Number(value));
  }
  function conditionMatches(row, condition, filter) {
    if (condition.type === "feature") return feature(row,condition);
    if (condition.type === "enum") return matchesField(row,condition.field,{operator:"in",value:filter});
    const field = condition.field === "价格" && row.最新报价 ? "最新报价" : condition.field;
    return readings(row,field).some(v => shared.withinBounds([v],filter.min,filter.max));
  }
  function matchesFilters(row, config, state) {
    const active = new Set();
    for (const condition of config.conditions || []) {
      const filter = condition.type === "enum" ? state.enumFilters?.[condition.id] :
        condition.type === "range" ? state.rangeFilters?.[condition.id] : state.featureFilters?.[condition.id];
      if (!filter || (Array.isArray(filter) && !filter.length)) continue;
      active.add(condition.field);
      if (!conditionMatches(row,condition,filter)) return false;
    }
    for (const [field, filter] of Object.entries(state.columnFilters || {})) {
      if (!filter || filter.value === "" || filter.value == null) continue;
      active.add(field);
      if (!matchesField(row,field,filter)) return false;
    }
    const pricing = Array.from(active).some(isPrice);
    const useRam = active.has("内存"), useRom = active.has("存储");
    if ((pricing || useRam || useRom) && (row._spec || identitySpec(row)).conflict) return false;
    if (Number(useRam) + Number(useRom) + Number(pricing) >= 2) {
      const spec = row._spec || identitySpec(row);
      if (spec.conflict || spec.memory.length > 1 || spec.storage.length > 1) return false;
      if (pricing && !row.最新报价 && readings(row,"价格").length > 1) return false;
    }
    return true;
  }
  window.PhoneCore = {prepareRows, modelIdentity, inWindow, internal, evidence, sources, number,
    choices, matchesFilters, matchesField, conditionMatches, groupRows:shared.groupRows, sortRows:shared.sortRows};
})(CarsCore);
