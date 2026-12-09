// probe-sch-standard.js —— 验证用户给的标准：每个引脚短桩+网络标签，未用引脚 X
// 干净工程 W2B-SchStd-1209：放 2 颗真实器件 → 同名 net 短桩 → setNoConnect → 回读/Drc
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const out = { placed: [], pins: [], stubs: [], noConnect: [], after: {}, drc: {}, errors: [] };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-s-' + Math.random(), ms, r));
const pidOf = (r) => { const v = (r && r.value) ? r.value : r; return v && (v.primitiveId || v.id || v.uuid); };

// 1. 搜索并放置 2 颗真实器件（A4 图框内）
for (const [kw, ref, x, y] of [['NE555 SOP-8', 'U1', 400, 400], ['0603 1k 电阻', 'R1', 700, 400]]) {
  try {
    const rs = await eda.lib_Device.search(kw, undefined, undefined, undefined, 10, 1);
    const c = (rs || []).find(r => r.supplierId && !String(r.supplierId).startsWith('C99'));
    if (!c) { out.errors.push('no candidate: ' + kw); continue; }
    const r = await eda.sch_SourcePrimitiveComponent.add({
      projectId: P, schematicName: S, pageName: PG,
      libraryUuid: c.libraryUuid, name: c.name, x, y, designator: ref,
    });
    out.placed.push({ ref, supplier: c.supplierId, name: c.name, x, y,
                      primitiveId: pidOf(r), raw: JSON.stringify(r).slice(0, 260) });
  } catch (e) { out.errors.push('place ' + ref + ': ' + String(e && e.message || e).slice(0, 200)); }
}

// 2. 读全部引脚几何
for (const p of out.placed) {
  if (!p.primitiveId) continue;
  try {
    const g = await eda.sch_SourcePin.getGeometry({ projectId: P, schematicName: S, pageName: PG, primitiveId: p.primitiveId });
    const pins = (g && g.value) ? g.value : (g || []);
    for (const pin of pins) out.pins.push({ ref: p.ref, primitiveId: p.primitiveId, ...pin });
  } catch (e) { out.errors.push('geom ' + p.ref + ': ' + String(e && e.message || e).slice(0, 180)); }
}

// 3. 分配网络：U1.8/R1.1 同名 VBUS_5V，U1.1/R1.2 同名 GND；U1 其余脚不接 → X
const netOf = (ref, num) => {
  const n = String(num);
  if (ref === 'U1' && n === '8') return 'VBUS_5V';
  if (ref === 'U1' && n === '1') return 'GND';
  if (ref === 'R1' && n === '1') return 'VBUS_5V';
  if (ref === 'R1' && n === '2') return 'GND';
  return null;   // 未使用
};

// 4. 每个有网络的引脚画短桩（端点=引脚端点），add 自动生成 NetLabel
for (const pin of out.pins) {
  const net = netOf(pin.ref, pin.pinNumber);
  if (!net) continue;
  let dx = 0, dy = 0;
  const side = String(pin.side || '').toLowerCase();
  if (side === 'right') dx = 30; else if (side === 'left') dx = -30;
  else if (side === 'top') dy = -30; else if (side === 'bottom') dy = 30;
  else dx = 30;
  try {
    const r = await eda.sch_SourcePrimitiveWire.add({
      projectId: P, schematicName: S, pageName: PG,
      line: [[pin.x, pin.y], [pin.x + dx, pin.y + dy]], net,
    });
    out.stubs.push({ ref: pin.ref, pin: pin.pinNumber, net, x: pin.x, y: pin.y,
                     ok: !!(r && r.ok), id: pidOf(r) });
  } catch (e) { out.errors.push('stub ' + pin.ref + '.' + pin.pinNumber + ': ' + String(e && e.message || e).slice(0, 160)); }
}

// 5. 未使用引脚 setNoConnect（X）
for (const pin of out.pins) {
  if (netOf(pin.ref, pin.pinNumber)) continue;
  try {
    const r = await eda.sch_SourcePin.setNoConnect({
      projectId: P, schematicName: S, pageName: PG,
      primitiveId: pin.primitiveId, pinId: pin.pinId, noConnect: true,
    });
    out.noConnect.push({ ref: pin.ref, pin: pin.pinNumber, pinId: pin.pinId,
                         ok: !!(r && r.ok), raw: JSON.stringify(r).slice(0, 220) });
  } catch (e) { out.errors.push('nc ' + pin.ref + '.' + pin.pinNumber + ': ' + String(e && e.message || e).slice(0, 160)); }
}

await sleep(2000);

// 6. 回读：导线 / 区域图元 / 网表 / 原理图 DRC
try {
  const g = await eda.sch_PrimitiveWire.getAll();
  const list = Array.isArray(g) ? g : [];
  out.after.wires = { n: list.length, nets: list.map(w => w.net) };
} catch (e) { out.after.wires = { err: String(e && e.message || e).slice(0, 150) }; }
try {
  const r = await eda.sch_Document.getElementsInRegion({
    schematicName: S, pageName: PG,
    region: { minX: 0, minY: 0, maxX: 1200, maxY: 900 },
  });
  const list = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
  const stats = {};
  for (const e of list) { const t = String((e && e.type) || '?'); stats[t] = (stats[t] || 0) + 1; }
  out.after.region = { total: list.length, stats, sample: JSON.stringify(list.slice(0, 10)).slice(0, 1200) };
} catch (e) { out.after.region = { err: String(e && e.message || e).slice(0, 150) }; }
try {
  const txt = await eda.sch_Netlist.getNetlist('JLCEDA');
  const j = JSON.parse(txt);
  const comps = j.components || {};
  out.after.netlist = {};
  for (const [k, v] of Object.entries(comps)) {
    const ref = (v.props && (v.props.Designator || v.props['Designator'])) || k;
    const pm = v.pinInfoMap || {};
    out.after.netlist[ref] = Object.fromEntries(Object.entries(pm).map(([n, p]) => [n, p.net]));
  }
} catch (e) { out.after.netlist = { err: String(e && e.message || e).slice(0, 200) }; }

// 原理图 DRC：枚举所有含 Drc 的命名空间
for (const k of Object.keys(eda)) {
  if (/drc/i.test(k)) out.drc.available = (out.drc.available || []).concat(k + ':' + Object.getOwnPropertyNames(eda[k] || {}).join(','));
}
for (const ns of ['sch_Drc', 'sch_DRC', 'sch_SourceDrc']) {
  const o = eda[ns];
  if (!o || typeof o.check !== 'function') continue;
  try {
    const r = await o.check(true, false, true);
    out.drc[ns] = { passed: Array.isArray(r) ? r.length === 0 : r === true,
                    result: JSON.stringify(r).slice(0, 1800) };
  } catch (e) { out.drc[ns] = { err: String(e && e.message || e).slice(0, 180) }; }
}
return out;
