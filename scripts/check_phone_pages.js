"use strict";
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const site = path.resolve(process.argv[2]);
const trusted = path.resolve(__dirname,"../docs/phones");
const read = file => fs.readFileSync(path.join(site,file),"utf8");
const manifest = JSON.parse(read("data/manifest.json"));
const rows = JSON.parse(read("data/latest.json"));
assert(Array.isArray(rows) && rows.length >= 10 && rows.length === manifest.rowCount,"数据行数不匹配");
const observations = manifest.files.observations ? JSON.parse(read("data/phone_observations.json")) : null;
const config = JSON.parse(read("filter_conditions.json"));
const doc = {getElementById:()=>({}),querySelector:()=>({}),querySelectorAll:()=>[]};
const context = vm.createContext({window:{},document:doc,structuredClone});
for (const file of ["catalogue.js","phone-core.js","app.js"]) {
  let code = fs.readFileSync(path.join(trusted,file),"utf8").replaceAll("\r\n","\n");
  assert.equal(read(file).replaceAll("\r\n","\n"),code,file + " 与当前提交不一致");
  if (file === "app.js") {
    const pos = code.lastIndexOf("\n  bindEvents();");
    assert(pos > 0,"找不到初始化入口");
    code = code.slice(0,pos) + "\nwindow.check={state,initializeRows,getFilteredRows,groupRowsByModel};}());";
  }
  vm.runInContext(code,context,{filename:file,timeout:10000});
}
const {state,initializeRows,getFilteredRows,groupRowsByModel} = context.window.check;
state.config = config;
initializeRows(rows,observations);
const selected = new Set(getFilteredRows());
const groups = groupRowsByModel([...selected]);
assert.equal(groups.reduce((n,g) => n + g.rows.length,0),selected.size,"默认筛选或型号分组异常");
assert.equal(state.rangeFilters.width?.max,"71");
for (const id of ["wireless_charging","nfc","ultrasonic_only"]) assert.equal(state.featureFilters[id],true);
assert.ok(!state.featureFilters.magnetic_wireless_charging);
const core = context.window.PhoneCore;
const sample = {机身宽度:"71 mm", 无线充电:"66W", NFC:"支持", 指纹识别:"屏下超声波指纹"};
for (const change of [{}, {机身宽度:"71.1 mm"}, {无线充电:"仅支持无线反充"}, {NFC:"不支持"}, {指纹识别:"屏下光学指纹"}]) {
  const [probe] = core.prepareRows([{...sample,...change}],config);
  assert.equal(core.matchesFilters(probe,config,state),!Object.keys(change).length,"默认条件边界错误");
}
state.featureFilters.magnetic_wireless_charging = true;
for (const [wireless,expected] of [["66W",false],["支持 Qi2 Ready",false],["磁吸无线充电",true]]) {
  const [probe] = core.prepareRows([{...sample,无线充电:wireless}],config);
  assert.equal(core.matchesFilters(probe,config,state),expected,"磁吸子项筛选错误");
}
state.rangeFilters = {};
state.featureFilters = {};
const unfiltered = getFilteredRows();
assert(unfiltered.length > 0 && groupRowsByModel(unfiltered).length > 0, "清空筛选后无可用型号");
const example = unfiltered.find(row => row.品牌 && row.品牌 !== "-");
assert(example,"缺少可筛选品牌");
state.columnFilters = {"品牌":{operator:"equals",value:example.品牌}};
const exact = getFilteredRows();
assert(exact.includes(example) && exact.every(r => r.品牌 === example.品牌),"品牌等于筛选异常");
state.columnFilters = {};
const gaps = [], counts = [0,0,0,0], anchors = new Map();
const keyOf = row => row.版本键 || row.型号键;
const names = ["中关村在线","太平洋电脑网","CNMO"];
for (const row of state.rows) {
  const key = keyOf(row);
  const links = {};
  for (const r of row.来源记录 || []) {
    if (!names.includes(r.source) || !r.url || !/^\d+$/.test(r.id)) continue;
    const url = new URL(r.url);
    const host = ["detail.zol.com.cn","product.pconline.com.cn","product.cnmo.com"][names.indexOf(r.source)];
    if (url.origin !== "https://" + host || !url.pathname.split(/\D+/).includes(r.id)) continue;
    links[r.source] = r.id;
  }
  const count = Object.keys(links).length;
  counts[count]++;
  if (!key) continue;
  for (const [source,id] of Object.entries(links)) {
    const anchor = JSON.stringify([key,source,id]);
    anchors.set(anchor,anchors.has(anchor) ? null : count);
  }
  if (count < 2 || row.补抓字段?.includes("版本核对") || /差异/.test(row.验证状态) ||
      ["电池","内存","存储","价格","屏幕"].some(k => !row[k] || row[k] === "-")) {
    gaps.push({key,links,selected:selected.has(row)});
  }
}
const summary = {rows:rows.length,selected:selected.size,models:groups.length,links:counts,gaps:gaps.length,recovered:0};
if (process.argv[3] === "--report") {
  const prior = process.argv[4];
  if (prior && fs.existsSync(prior)) {
    const priorGaps = JSON.parse(fs.readFileSync(prior,"utf8")).gaps;
    const seen = new Map();
    for (const item of priorGaps) {
      const links = Object.entries(item.links);
      if (links.length !== 1) continue;
      const anchor = JSON.stringify([item.key,...links[0]]);
      seen.set(anchor,!seen.has(anchor));
    }
    for (const [key,unique] of seen) if (unique && anchors.get(key) >= 2) summary.recovered++;
  }
  fs.writeFileSync(path.join(site,"data/phone-gaps.json"),JSON.stringify({schema:1,...summary,gaps}));
  manifest.files.priority = "data/phone-gaps.json";
  fs.writeFileSync(path.join(site,"data/manifest.json"),JSON.stringify(manifest,null,2));
}
process.stdout.write(JSON.stringify(summary) + "\n");
