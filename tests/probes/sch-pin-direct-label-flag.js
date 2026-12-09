// 决定性实验：不画导线，直接在引脚端点放 NetLabel / NetFlag，看 DRC 与网表
// 先把 W2B-SchStd-1209 清成干净基线（删线 + 全部 X），再逐步放开
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const U1 = a.u1Id;
const out = { steps: {}, errors: [] };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-pd-' + Math.random(), ms, r));
const drc = async () => { try { return await eda.sch_Drc.check(true, false, true); } catch (e) { return { err: String(e && e.message || e) }; } };
const netlist = async () => {
  try {
    const j = JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
    const c = Object.values(j.components || {}).find(v => v.props && v.props.Designator === 'U1');
    if (!c) return { err: 'U1 not in netlist' };
    return Object.fromEntries(Object.entries(c.pinInfoMap || {}).map(([n, p]) => [n, p.net]));
  } catch (e) { return { err: String(e && e.message || e).slice(0, 160) }; }
};

// 引脚几何
let pins = [];
try {
  const g = await eda.sch_SourcePin.getGeometry({ projectId: P, schematicName: S, pageName: PG, primitiveId: U1 });
  pins = (g && g.value) ? g.value : (g || []);
} catch (e) { out.errors.push('geom: ' + String(e && e.message || e).slice(0, 160)); }
out.pins = pins.map(p => ({ num: p.pinNumber, name: p.pinName, x: p.x, y: p.y, side: p.side, pinId: p.pinId }));

// 1. 删掉原有短桩
try {
  const g = await eda.sch_PrimitiveWire.getAll();
  const ids = (Array.isArray(g) ? g : []).map(w => w.primitiveId);
  if (ids.length) out.steps.deleted = JSON.stringify(await eda.sch_PrimitiveWire.delete(ids)).slice(0, 250);
} catch (e) { out.errors.push('delete: ' + String(e && e.message || e).slice(0, 160)); }

// 2. 全部引脚 X（干净基线）
for (const p of pins) {
  try { await eda.sch_SourcePin.setNoConnect({ projectId: P, schematicName: S, pageName: PG, primitiveId: U1, pinId: p.pinId, noConnect: true }); }
  catch (e) { out.errors.push('nc-all ' + p.pinNumber + ': ' + String(e && e.message || e).slice(0, 120)); }
}
await sleep(1500);
out.steps.baseline = { drc: await drc(), netlist: await netlist() };

// 3. pin1 取消 X + 直接贴 NetLabel
const p1 = pins.find(p => String(p.pinNumber) === '1');
if (p1) {
  try {
    await eda.sch_SourcePin.setNoConnect({ projectId: P, schematicName: S, pageName: PG, primitiveId: U1, pinId: p1.pinId, noConnect: false });
    const r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({ projectId: P, schematicName: S, pageName: PG, net: 'GND', x: p1.x, y: p1.y });
    out.steps.pin1_netlabel = { raw: JSON.stringify(r).slice(0, 250) };
  } catch (e) { out.errors.push('p1: ' + String(e && e.message || e).slice(0, 160)); }
  await sleep(1500);
  out.steps.pin1_netlabel.drc = await drc(); out.steps.pin1_netlabel.netlist = await netlist();
}

// 4. pin8 取消 X + 直接贴 NetFlag(Power)
const p8 = pins.find(p => String(p.pinNumber) === '8');
if (p8) {
  try {
    await eda.sch_SourcePin.setNoConnect({ projectId: P, schematicName: S, pageName: PG, primitiveId: U1, pinId: p8.pinId, noConnect: false });
    const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({ projectId: P, schematicName: S, pageName: PG, type: 'Power', net: 'VBUS_5V', x: p8.x, y: p8.y, rotation: 0 });
    out.steps.pin8_netflag = { raw: JSON.stringify(r).slice(0, 250) };
  } catch (e) { out.errors.push('p8: ' + String(e && e.message || e).slice(0, 160)); }
  await sleep(1500);
  out.steps.pin8_netflag.drc = await drc(); out.steps.pin8_netflag.netlist = await netlist();
}
// 5. 区域图元
try {
  const r = await eda.sch_Document.getElementsInRegion({ schematicName: S, pageName: PG, region: { minX: 0, minY: 0, maxX: 1200, maxY: 900 } });
  const list = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
  const stats = {}; for (const e of list) { const t = String((e && e.type) || '?'); stats[t] = (stats[t] || 0) + 1; }
  out.region = { total: list.length, stats, sample: JSON.stringify(list.slice(0, 10)).slice(0, 1100) };
} catch (e) { out.errors.push('region: ' + String(e && e.message || e).slice(0, 150)); }
return out;
