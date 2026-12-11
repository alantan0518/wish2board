// eda.delete_pin_stubs —— 删除引脚周边的旧短桩（重连前清理，v19b）。
// 背景：eda_wire 追加不覆盖——LLM 连错重连时旧桩残留（Q1 E/C 接反实测）。
// 窗口：引脚坐标 ±25mil（短桩 20mil + 余量）。删除窗口内的 Wire 与 Symbol
//（旧网的 NetFlag 不该留）。需图页已激活（与 clear_page 同款激活链）。
// args: { projectId, schematicName, pageName, pageUuid, x, y }
// 返回: { ok, deletedWires, deletedSymbols }
const a = __CLI__.args || {};
const out = { ok: false, deletedWires: 0, deletedSymbols: 0 };
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 5; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 15000) === true;
  if (ready) break;
}
if (!ready) throw new Error('删桩失败：图页未 ready');

const R = 25;
const REGION = { minX: a.x - R, minY: a.y - R, maxX: a.x + R, maxY: a.y + R };
const ID = { projectId: a.projectId, schematicName: a.schematicName, pageName: a.pageName };

const rw = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: ['Wire'] });
const wires = (rw && rw.ok && Array.isArray(rw.value)) ? rw.value : [];
const wPids = wires.map(w => w.primitiveId).filter(Boolean);
if (wPids.length > 0) {
  await eda.sch_PrimitiveWire.delete(wPids);
  out.deletedWires = wPids.length;
}

const rs = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: ['Symbol'] });
const syms = (rs && rs.ok && Array.isArray(rs.value)) ? rs.value : [];
const sPids = syms.map(s2 => s2.primitiveId).filter(Boolean);
if (sPids.length > 0) {
  try { await eda.sch_PrimitiveSymbol.delete(sPids); } catch (e) { /* 无符号则跳过 */ }
  out.deletedSymbols = sPids.length;
}
out.ok = true;
return out;
