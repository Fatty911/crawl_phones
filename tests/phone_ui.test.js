"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = name => fs.readFileSync(path.join(__dirname, "..", "docs", "phones", name), "utf8");

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.listeners = {};
    this.classList = {add() {}, remove() {}, toggle() {}};
    this.value = this.textContent = "";
  }
  set textContent(text) { this.text = String(text); this.children = []; }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  get rows() { return this.children; }
  get cells() { return this.children; }
  get sectionRowIndex() { return this.parentNode.children.indexOf(this); }
  get cellIndex() { return this.sectionRowIndex; }
  get selectedOptions() { return this.children.filter(child => child.selected); }
  setAttribute(name, value) { this[name] = value; }
  appendChild(node) { node.parentNode = this; this.children.push(node); return node; }
  addEventListener(type, handler) { this.listeners[type] = handler; }
  emit(type, target = this, options = {}) { this.listeners[type]({target, preventDefault() {}, ...options}); }
  click() { this.emit("click"); }
  closest(selector) { return selector === this.tagName.toLowerCase() || selector === "." + this.className ? this : this.parentNode?.closest(selector); }
  querySelector(tag) { return this.children.find(child => child.tagName === tag.toUpperCase()); }
  find(predicate) { return predicate(this) ? this : this.children.map(child => child.find(predicate)).find(Boolean); }
}

async function load() {
  const elements = new Map(Array.from(read("index.html").matchAll(/id="(\w+)"/g), match => [match[1], new Element("div")]));
  const get = id => elements.get(id);
  const document = Object.assign(new Element("document"), {
    getElementById: get,
    createElement: tag => new Element(tag),
    createTextNode: text => Object.assign(new Element("text"), {textContent: text}),
    createDocumentFragment: () => new Element("fragment"),
  });
  const window = Object.assign(new Element("window"), {getSelection: () => ({isCollapsed:true, removeAllRanges() {}})});
  const common = {品牌:"甲", 上市时间:String(new Date().getUTCFullYear()), 数据来源:"CNMO", 验证状态:"单源",
    机身宽度:"71mm", 无线充电:"磁吸无线充电", NFC:"支持", 处理器:"骁龙8 Gen3"};
  const rows = [
    {...common, 型号:"甲 A (8GB/128GB)", 版本键:"A|8+128", 屏幕:"LCD|120Hz", 销售状态:"在售", 数据来源:"中关村在线+CNMO", 验证状态:"双源差异",
      字段证据:{电池:{状态:"冲突", 值:{CNMO:"5000mAh", 中关村在线:"5200mAh"}}},
      来源记录:[{source:"CNMO",url:"https://www.cnmo.com/1"}, {source:"中关村在线",url:"javascript:alert(1)"}]},
    {...common, 型号:"甲 A (12GB/512GB)", 版本键:"A|12+512", 屏幕:"OLED|90Hz", 处理器:"联发科 天玑 9400", 销售状态:"在售"},
    {...common, 型号:"甲 A", 屏幕:"OLED", 处理器:"苹果 A18", 销售状态:"停售", 无线充电:"50W"},
    {...common, 型号:"乙 B", 屏幕:"OLED", 品牌:"乙", 机身重量:"211g", 机身宽度:"72mm", 处理器:"天玑9400"},
  ];
  const data = {
    "filter_conditions.json": JSON.parse(read("filter_conditions.json")),
    "data/manifest.json": {files:{latestJson:"data/latest.json", observations:"data/prices.json"}},
    "data/latest.json": rows,
    "data/prices.json": {schema:1, rows:{"A|8+128":{prices:[{source:"CNMO", price:1499, date:"2026-12-22"}]}}},
  };
  const fetch = async url => ({ok:true, json: async () => data[url.split("?")[0]] || {}});
  const sandbox = vm.createContext({document, window, fetch, structuredClone, localStorage:{getItem() {}, setItem() {}}});
  for (const file of ["catalogue.js","phone-core.js","app.js"]) vm.runInContext(read(file), sandbox);
  await new Promise(resolve => setImmediate(resolve));
  function select(id, value) {
    const item = get("centerFilters");
    const input = get("centerConditionList")
      .find(el => el.dataset.conditionId === id && el.value === value);
    input.checked = true;
    item.emit("change", input);
  }
  return {get, document, select};
}

test("无线充电默认开启，磁吸仅在父项开启时可选，清空与恢复联动", async () => {
  const {get} = await load();
  const box = id => get("coreConditionList").find(el => el.dataset.conditionId === id);
  const parent = "wireless_charging", child = "magnetic_wireless_charging";
  function toggle(id, checked) {
    const input = box(id);
    input.checked = checked;
    get("centerFilters").emit("change", input);
  }
  assert.equal(box(parent).checked,true);
  assert.equal(box(child).checked,false);
  assert.equal(box(child).disabled,false);
  assert.equal(box(child).parentNode.parentNode.parentNode,box(parent).parentNode.parentNode);
  assert.equal(get("visibleCount").textContent,"3");
  toggle(child,true);
  assert.equal(get("visibleCount").textContent,"2");
  toggle(parent,false);
  assert.equal(box(child).disabled,true);
  assert.equal(box(child).checked,false);
  toggle(parent,true);
  assert.equal(box(child).checked,false);
  toggle(child,true);
  get("selectedTags").emit("click",{dataset:{conditionId:parent}});
  assert.equal(box(child).checked,false);
  assert.equal(box(child).disabled,true);
  get("centerFilters").emit("click",{dataset:{scope:"core",action:"restore"}});
  assert.ok(box(parent).checked && !box(child).checked && !box(child).disabled);
  toggle(child,true);
  get("centerFilters").emit("click",{dataset:{scope:"core",action:"clear"}});
  assert.ok(!box(parent).checked && !box(child).checked && box(child).disabled);
  get("resetFilters").click();
  assert.ok(box(parent).checked && !box(child).checked && !box(child).disabled);
});

test("型号、版本、冲突证据与逐源报价互不混淆", async () => {
  const {get} = await load();
  assert.equal(get("centerVisibleCount").textContent, "1");
  assert.equal(get("versionCount").textContent, "2");
  assert.equal(get("verifiedCount").textContent, "0");
  assert.equal(get("conflictCount").textContent, "1");
  const cards = get("cardList");
  cards.emit("click", cards.find(el => el.className === "series-card-toggle"));
  for (const text of ["冲突", "5000mAh", "5200mAh", "1499", "2026-12-22"]) assert.ok(cards.textContent.includes(text), text);
  assert.equal(cards.find(el => el.tagName === "A").href, "https://www.cnmo.com/1");
  assert.ok(!cards.find(el => el.href?.startsWith("javascript:")));
});

test("处理器枚举取并集、不同字段取交集，清空常见条件保留宽度限制", async () => {
  const {get, select} = await load();
  select("chip", "天玑 9400");
  assert.equal(get("visibleCount").textContent, "1");
  select("chip", "骁龙 8 Gen3");
  assert.equal(get("visibleCount").textContent, "2");
  get("tableMode").click();
  assert.match(get("tableHead").textContent, /处理器型号/);
  assert.doesNotMatch(get("tableHead").textContent, /机身重量|字段证据|版本键|_spec/);
  get("centerFilters").emit("click", {dataset:{scope:"common",action:"clear"}});
  assert.equal(get("visibleCount").textContent, "3");
  get("centerFilters").emit("click", {dataset:{scope:"core",action:"clear"}});
  assert.equal(get("visibleCount").textContent, "4");
  assert.match(get("tableHead").textContent, /机身重量/);
  get("mobileRestoreDefaults").click();
  assert.equal(get("visibleCount").textContent, "3");
  assert.ok(get("centerConditionList").find(el => el.dataset.conditionId === "ultrasonic_only").checked);
});

test("字段不包含、多选、矩形复制和取消", async () => {
  const {get, document} = await load();
  get("centerFilters").emit("click", {dataset:{scope:"core",action:"clear"}});
  get("tableMode").click();
  get("fieldSelect").value = "品牌";
  get("fieldOperator").value = "notContains";
  get("fieldValue").value = "乙";
  get("applyFieldFilter").click();
  assert.equal(get("visibleCount").textContent, "3");
  get("fieldOperator").value = "in";
  get("fieldOperator").emit("change");
  for (const option of get("fieldChoices").children) option.selected = true;
  get("applyFieldFilter").click();
  assert.equal(get("visibleCount").textContent, "4");
  const rows = get("tableBody").rows;
  document.emit("mousedown", rows[1].cells[1], {button:0});
  document.emit("mousemove", rows[0].cells[0], {buttons:1});
  document.emit("mouseup");
  let copied;
  const clipboardData = {setData(type, value) { copied = value; }};
  document.emit("copy", document, {clipboardData});
  assert.equal(copied, "甲 A (8GB/128GB)\t甲\r\n甲 A (12GB/512GB)\t甲");
  document.emit("keydown", document, {key:"Escape"});
  copied = null;
  document.emit("copy", document, {clipboardData});
  assert.equal(copied, null);
});
