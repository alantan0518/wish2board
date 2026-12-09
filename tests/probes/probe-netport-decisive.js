// 决定性实验：网络端口(IN/OUT/BI) / 网络符号(Power/Ground) / 网络标签 在 CLI 下的可用性
// 空工程基线 -> 逐个创建 -> 看 DRC / 区域图元 / 网表，确认能否用于真实模块原理图
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const out = { errors: [], steps: {} };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-npd-' + Math.random(), ms, r));
const summarize = (r) => JSON.stringify(r).slice(0, 420);
const drc = async () => { try { return await eda.sch_Drc.check(true, false, true); } catch (e) { return { err: String(e && e.message || e) }; } };
const region = async () => {
  try {
    const r = await eda.sch_Document.getElementsInRegion({ schematicName: S, pageName: PG, region: { minX: 0, minY: 0, maxX: 1400, maxY: 900 } });
    const l = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
    const st = {}; for (const e of l) { const t = String((e && e.type) || '?'); st[t] = (st[t] || 0) + 1; }
    return { total: l.length, stats: st, sample: summarize(l.slice(0, 6)) };
  } catch (e) { return { err: String(e && e.message || e).slice(0, 160) }; }
};
const netlist = async () => {
  try {
    const j = JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
    const nets = j.nets || j.net || {};
    return { netKeys: Object.keys(nets).slice(0, 20), netCount: Object.keys(nets).length,
             components: Object.keys(j.components || {}).length };
  } catch (e) { return { err: String(e && e.message || e).slice(0, 160) }; }
};

await sleep(800);
out.steps.baseline = { drc: await drc(), region: await region(), netlist: await netlist() };

// 1. 网络端口 OUT（画布级 SCH_PrimitiveComponent，需图页激活）
try {
  const port = await eda.sch_PrimitiveComponent.createNetPort('OUT', 'ADC_CURRENT', 900, 300, 0, false);
  const id = port && port.getState_PrimitiveId ? port.getState_PrimitiveId() : null;
  let pins = [];
  try { if (port && port.getAllPins) pins = await port.getAllPins(); } catch (e) { out.errors.push('portPins: ' + String(e && e.message || e).slice(0, 140)); }
  out.steps.netPort = { id, net: port && port.getState_Net ? port.getState_Net() : null,
                        type: port && port.getState_ComponentType ? port.getState_ComponentType() : null,
                        pins: summarize(pins) };
  out.portPrimitiveId = id;
} catch (e) { out.errors.push('createNetPort: ' + String(e && e.message || e).slice(0, 220)); }

// 2. 输入端口 IN
try {
  const p2 = await eda.sch_PrimitiveComponent.createNetPort('IN', 'IN_PLUS', 900, 420, 0, false);
  out.steps.netPortIn = { id: p2 && p2.getState_PrimitiveId ? p2.getState_PrimitiveId() : null };
} catch (e) { out.errors.push('createNetPort IN: ' + String(e && e.message || e).slice(0, 200)); }

// 3. 电源符号 / 地符号（源数据级，CLI 推荐）
try {
  const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({ projectId: P, schematicName: S, pageName: PG, type: 'Power', net: '3V3', x: 900, y: 180, rotation: 0 });
  out.steps.powerFlag = summarize(r);
} catch (e) { out.errors.push('powerFlag: ' + String(e && e.message || e).slice(0, 200)); }
try {
  const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({ projectId: P, schematicName: S, pageName: PG, type: 'Ground', net: 'GND', x: 900, y: 540, rotation: 0 });
  out.steps.groundFlag = summarize(r);
} catch (e) { out.errors.push('groundFlag: ' + String(e && e.message || e).slice(0, 200)); }

// 4. 网络标签（源数据级）
try {
  const r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({ projectId: P, schematicName: S, pageName: PG, net: 'VREF_1V65', x: 900, y: 660 });
  out.steps.netLabel = summarize(r);
} catch (e) { out.errors.push('netLabel: ' + String(e && e.message || e).slice(0, 200)); }

await sleep(1800);
out.steps.after = { drc: await drc(), region: await region(), netlist: await netlist() };
return out;
