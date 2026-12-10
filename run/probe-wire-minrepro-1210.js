// 最小复现实验：Source add vs 画布 create，各写 1 根测试导线（放无器件的空旷区，x=2500 一带）。
// 同会话立即回读两种数量；跨会话验证由 Python 侧做。
// args: { projectUuid, schematicName, pageName }
const a = __CLI__.args;
const IDENT = { projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName };
const out = {};

// 画布级坐标是 10mil 栅格（SCH 坐标单位 10mil），画布例程用 2000~8000；
// Source 用 mil 原值。这里分开造两组坐标。
// Source 导线：x 2500-2600（mil），y 2500 —— 放在 A4 页右下空旷区
const SW = { x: 2500, y: 2500, ex: 2600 };
try {
  const r = await eda.sch_SourcePrimitiveWire.add({ ...IDENT, line: [[SW.x, SW.y], [SW.ex, SW.y]], net: 'W2B_TEST_SRC' });
  out.srcAdd = r;
} catch (e) { out.srcAddErr = String(e && e.message || e).slice(0, 250); }

// 画布级导线：画布坐标（10mil 单位）x 3000-3200，y 3000 —— 同页空旷区
try {
  const w = await eda.sch_PrimitiveWire.create([[300, 300, 320, 300]], 'W2B_TEST_CANVAS');
  out.canvasCreate = { ok: true, pid: w.getState_PrimitiveId(), net: w.getState_Net() };
} catch (e) { out.canvasCreateErr = String(e && e.message || e).slice(0, 250); }

// save
try { out.save = await eda.sch_Document.save(); } catch (e) { out.saveErr = String(e && e.message || e).slice(0, 150); }
if (out.save === undefined) out.save = true;

// persist + consistent
try { out.persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.projectUuid, timeoutMs: 60000 }); }
catch (e) { out.persistErr = String(e && e.message || e).slice(0, 150); }
try { out.consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }); }
catch (e) { out.consistentErr = String(e && e.message || e).slice(0, 150); }

// 同会话回读
const REGION = { minX: -2000, minY: -2000, maxX: 20000, maxY: 20000 };
try {
  const r = await eda.sch_Document.getElementsInRegion({ ...IDENT, region: REGION, types: ['Wire'] });
  const wires = (r && r.ok && Array.isArray(r.value)) ? r.value : [];
  out.sameSessionWireCount = wires.length;
  out.sameSessionTestNets = wires.map(w => w.net || '').filter(n => n.startsWith('W2B_TEST'));
} catch (e) { out.sameSessionErr = String(e && e.message || e).slice(0, 150); }

return out;
