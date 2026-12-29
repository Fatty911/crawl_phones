"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const root = path.resolve(__dirname,"..");
const site = path.join(root,"docs","phones");
const read = file => fs.readFileSync(file,"utf8").replaceAll("\r\n","\n");
const published = JSON.parse(read(path.join(site,"filter_conditions.json")));
const legacy = JSON.parse(read(path.join(__dirname,"fixtures","phone_legacy_conditions.json")));
const config = {...published, conditions:[...published.conditions,...legacy]};
const lock = JSON.parse(read(path.join(root,"config","cars-core.lock.json")));
const sandbox = vm.createContext({window:{}});
for (const file of [path.join(root,"scripts","cars_data_core.py"), path.join(site,"catalogue.js")]) {
  assert.equal(createHash("sha256").update(read(file)).digest("hex"),lock.sha256[path.basename(file)]);
}
for (const file of ["catalogue.js","phone-core.js"]) vm.runInContext(read(path.join(site,file)),sandbox);
const core = sandbox.window.PhoneCore;
const cases = JSON.parse(read(path.join(__dirname,"fixtures","phone_filters.json")));
for (const sample of cases) {
  const [row] = core.prepareRows([sample.row],config);
  const state = {rangeFilters:{},featureFilters:{},columnFilters:{}};
  for (const [id,[min,max]] of Object.entries(sample.range || {})) state.rangeFilters[id] = {min,max};
  if (sample.feature) state.featureFilters[sample.feature] = true;
  if (sample.field) {
    const [key,operator,value] = sample.field;
    state.columnFilters[key] = {operator,value};
  }
  assert.equal(core.matchesFilters(row,config,state),sample.match,JSON.stringify(sample));
}
const now = new Date("2026-12-31T16:00:00Z");
for (const [上市时间,expected] of [["2024年,1月",false],["2024年2月",true],["2024年",true],["2023",false],["2027年1月2日",false],["2027-01-01",true],["12024",false],["",false]]) {
  assert.equal(core.inWindow({上市时间},now),expected,上市时间);
}
const [one] = core.prepareRows([{型号:"甲（卫星通信版）",屏幕:"6.6英寸|120Hz|OLED|2160Hz PWM调光|3000尼特|1080×2400",销售状态:"已停售",价格:"￥3,999"}],config);
assert.equal(core.number(one,"价格"),3999);
assert.equal(one.屏幕刷新率,"120Hz");
assert.equal(one.屏幕分辨率,"1080×2400");
assert.equal(one.屏幕材质,"OLED");
assert.equal(one.销售状态,"停售");
assert.match(core.modelIdentity(one).name,/卫星通信版/);
assert.equal(core.matchesFilters(one,config,{enumFilters:{panel:["LCD","OLED"],sale:["在售"]}}),false);
assert.equal(core.matchesFilters(one,config,{enumFilters:{panel:["LCD","OLED"]}}),true);
assert.equal(core.matchesField(one,"型号",{operator:"notContains",value:"卫星"}),false);
assert.equal(core.matchesFilters({无线充电:"不支持无线充电"},config,{featureFilters:{wireless_charging:true}}),false);
assert.equal(core.matchesFilters({参数:"支持NFC"},config,{featureFilters:{nfc:true}}),false);
assert.equal(core.matchesFilters({内存:"LPDDR5X"},config,{rangeFilters:{memory:{min:4}}}),false);
assert.equal(core.number({存储:"1TB"},"存储"),1024);
assert.equal(core.number({存储:"256GB UFS 4.0 不支持容量扩展"},"存储"),256);
assert.equal(core.number({存储:"最大支持2TB扩展"},"存储"),null);
assert.notEqual(core.modelIdentity({型号:"甲(5G)"}).key,core.modelIdentity({型号:"甲(4G)"}).key);
assert.notEqual(core.modelIdentity({型号:"甲 5G"}).key,core.modelIdentity({型号:"甲"}).key);
assert.equal(core.number({电池:"5500mAh(额定值)|5800mAh(典型值)"},"电池"),5800);
const source = {型号:"甲(12GB/256GB)",版本键:"a|12+256",电池:"5100mAh",无线充电:"不支持",字段证据:{电池:{状态:"冲突",值:{ZOL:"5100mAh",CNMO:"5200mAh"}}}};
const observations = {schema:1,rows:{"a|12+256":{prices:[{date:"2026-10-11",price:2099},{date:"2026-08-10",price:2599}],oem:{url:"https://www.mi.com/p",fields:{电池:"5200mAh",无线充电:"50W"}}}}};
const [checked,other] = core.prepareRows([source,{...source,版本键:"a|16+512"}],config,observations);
assert.equal(checked.最新报价,2099);
assert.equal(checked.无线充电,"不支持");
assert.equal(core.evidence(checked)[0].values.length,3);
assert.equal(checked.电池,"5200mAh");
assert.equal(other.电池,"5100mAh");
assert.equal(source.电池,"5100mAh");
const [confirmed,wrong] = core.prepareRows([{...source,电池典型容量:"5100mAh",无线充电:"无线充电80W"},
  {...source,型号:"甲(16GB/512GB)"}],config,observations);
assert.equal(confirmed.无线充电,"50W");
assert.equal(core.number(confirmed,"电池"),5200);
assert.equal(wrong.最新报价,undefined);
assert.equal(wrong.版本键,"");
assert.equal(core.modelIdentity({型号:"手机甲(12+1T)"}).name,core.modelIdentity({型号:"手机甲(12GB/1TB)"}).name);
const [suspect] = core.prepareRows([{型号:"甲(12+256GB)",内存:"16GB",价格:"4599",来源记录:[{price:4599}]}],config);
assert.equal(suspect.价格,undefined);
assert.equal(suspect.字段证据.待核报价.值.价格,"4599");
assert.equal(core.sources(suspect)[0].price,"");
assert.equal(core.sources({来源记录:[{url:"javascript:alert(0)"}]})[0].url,"");
assert.deepEqual(published.centerConditionGroups.map(g=>g.conditionIds),[
  ["width","wireless_charging","magnetic_wireless_charging","nfc"],["chip","weight","ultrasonic_only"]
]);
const prepared = row => core.prepareRows([row],published)[0];
const testFeature = (id, row) => core.matchesFilters(prepared(row),published,{featureFilters:{[id]:true}});
assert.equal(published.conditions.find(item=>item.id==="magnetic_wireless_charging").parentId,"wireless_charging");
for (const row of [{无线充电:"支持"}, {无线充电:"66W"}, {无线充电:"15W Qi无线充电"},
  {充电:"支持50W无线快充（需另购无线充电器）"}, {充电:"支持无线充电，无线充电器另购"},
  {充电:"仅支持无线充电"}, {充电:"有线快充未确认，50W无线快充"},
  {充电:"支持无线充电，充电器可选配"}, {充电:"支持无线充电且充电器另购"},
  {无线充电:"50W快充"}, {无线充电:"最高支持 50W 闪充"}, {充电:"无线充电（充电器需另购）"},
  {充电:"有线快充未确认且支持50W无线快充"}, {充电:"有线快充未确认并支持50W无线快充"},
  {充电:"80W有线快充，50W无线快充，10W无线反向充电"}, {快充:"80W有线+50W无线"},
  {快充:"常温 120W 有线秒充 / 50W 无线秒充/ 10W 无线反充"}]) {
  assert.equal(testFeature("wireless_charging",row),true,JSON.stringify(row));
  assert.equal(testFeature("magnetic_wireless_charging",row),false,JSON.stringify(row));
}
for (const row of [{}, {有线充电:"90W"}, {充电:"90W有线快充，27W无线反向充电"},
  {充电:"支持无线充电，但仅Pro版"}, {充电:"无线充电未确认"}, {充电:"无线充电器另购"},
  {充电:"支持无线充电（仅限Pro版，需另购充电器）"}, {无线充电:"无线充电不可用"},
  {无线充电:"无线充电不能用"}, {充电:"无线充电（不支持）"}, {无线充电:"无线充电器可选配"},
  {无线充电:"待确认"}, {充电:"支持无线充电，但仅部分机型提供"},
  {无线反向充电:"支持"}, {无线充电:"不支持",充电:"无线快充"}, {无线充电:"0W"},
  {充电:"80W有线快充，80W无线快充（仅12GB+512GB版）"}]) {
  assert.equal(testFeature("wireless_charging",row),false,JSON.stringify(row));
}
for (const row of [{型号:"谷歌Pixel 10 Pro XL(256GB)"},{型号:"HMD Skyline"},{型号:"苹果iPhone 17e"},
    {无线充电:"支持磁吸无线充电"},{无线充电:"15W MagSafe 无线充电"}]) {
  assert.equal(testFeature("wireless_charging",row),true,JSON.stringify(row));
  assert.equal(testFeature("magnetic_wireless_charging",row),true,JSON.stringify(row));
}
for (const row of [{型号:"Pixel 10a"},{型号:"苹果iPhone 16e"},{无线充电:"支持 Qi2"},
    {品牌:"苹果",型号:"苹果iPhone 16e(128GB)",无线充电:"支持MagSafe无线充电"},
    {型号:"Pixel 10a",磁吸无线充电:"支持"},{品牌:"HMD",型号:"HMD Touch",无线充电:"磁吸无线充电"},
    {无线充电:"Qi2 Ready，需搭配磁吸保护壳"},{充电:"支持磁吸有线充电"},{无线充电:"不支持 MagSafe"},{无线充电:"50W",感应器:"霍尔磁吸外设识别"}]) {
  assert.equal(testFeature("magnetic_wireless_charging",row),false,JSON.stringify(row));
}
for (const [value,yes] of [["屏下光学指纹",false],["光电屏幕指纹",false],["屏幕指纹",false],
  ["屏下超声指纹",true],["侧边指纹",true],["背部指纹",true],["无",true],["",true]]) {
  assert.equal(testFeature("ultrasonic_only",{指纹识别:value}),yes,value);
}
assert.equal(testFeature("ultrasonic_only",{指纹识别:"屏幕指纹识别",感应器:"超声距离传感器"}),false);
assert.equal(testFeature("ultrasonic_only",{指纹识别工艺:"屏下超声波指纹",感应器:"屏下光学指纹传感器"}),false);
assert.equal(testFeature("nfc",{无线连接:"红外线,NFC"}),true);
assert.equal(testFeature("nfc",{无线连接:"NFC",NFC:"不支持"}),false);
for (const [spec,expected] of [["152×71×8.15mm",71],["×7.94mm",null],["154x71.5x7.5 mm",71.5]]) {
  assert.equal(core.number(prepared({机身尺寸:spec}),"机身宽度"),expected);
}
assert.equal(core.number(prepared({机身重量:"5G 版 192克"}),"机身重量"),192);
const suspectWidth = prepared({机身尺寸:"146.5×68.1×9.1mm",屏幕:"6.78英寸|AMOLED"});
assert.equal(core.number(suspectWidth,"机身宽度"),null);
assert.equal(suspectWidth.机身宽度,"68.1 mm");
assert.equal(core.evidence(suspectWidth)[0].status,"待核");
assert.equal(core.number(prepared({机身尺寸:"146.5×68.1×9.1mm",屏幕:"折叠内屏 7.8英寸"}),"机身宽度"),68.1);
assert.equal(prepared({处理器:"高通 骁龙8 Gen3更多高通骁龙8 Gen3手机>|3.4GHz|八核"}).处理器型号,"骁龙 8 Gen3");
assert.equal(prepared({处理器:"联发科(MTK)•查看所有手机|3.4GHz|八核"}).处理器型号,"");
assert.equal(prepared({处理器:"麒麟9030(12GB RAM版本)；麒麟9030 Pro(16GB RAM版本)",内存:"16GB"}).处理器型号,"麒麟 9030 Pro");
for (const [chip, expected] of [["麒麟9030Pro","麒麟 9030 Pro"],["天玑8400Ultra","天玑 8400 Ultra"],
  ["天玑9400Max","天玑 9400 Max"],["A19Pro","Apple A19 Pro"],["骁龙8EliteGen5","骁龙 8 Elite Gen5"]]) {
  assert.equal(prepared({处理器:chip}).处理器型号,expected);
}
const official = {型号:"甲(12GB/256GB)", 型号键:"a", 版本键:"a|12+256", 指纹识别工艺:"屏下超声波指纹",
  _官网核验:{key:"a|12+256",scope:"SKU",url:"https://www.oneplus.com/cn/demo/specs",fields:{
    指纹识别:{官网:"屏下光学指纹",原值:{感应器:"屏下光学指纹"},状态:"官网支持 感应器"},
    机身宽度:{官网:"71.5mm",原值:{},状态:"官网补证"}
  }}};
assert.equal(testFeature("ultrasonic_only",official),false);
assert.equal(core.number(prepared(official),"机身宽度"),71.5);
assert.equal(core.number(prepared({...official,型号:"甲(16GB/512GB)",版本键:"a|16+512"}),"机身宽度"),null);
assert.ok(core.evidence(prepared(official)).some(item=>item.status==="官网支持 感应器"));
assert.ok(core.sources(prepared(official)).some(item=>item.url===official._官网核验.url));
