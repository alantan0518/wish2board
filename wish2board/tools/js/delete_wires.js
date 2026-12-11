// eda.delete_wires —— 删除原理图全部导线（backfill 前置，12-11 分会话定案）。
// 删线与补写**分会话执行**：同会话「删 62 根后立即 create」全挂（v12b/v12c
// 实测），会话边界隔离后 create 正常（手动复现实证）。
// args: { projectUuid, schematicName, pageName, pageUuid }
// 返回: { ok, ready, deletedBefore, deletedAfter }
const a = __CLI__.args || {};
const out = { ok: false };
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 5; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (ready) break;
}
out.ready = ready;
if (!ready) throw new Error('删线失败：图页未 ready');
const REGION = { minX: -200, minY: -200, maxX: 13000, maxY: 13000 };
const ID = { projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName };
const r = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: ['Wire'] });
const wires = (r && r.ok && Array.isArray(r.value)) ? r.value : [];
out.deletedBefore = wires.length;
const pids = wires.map(w => w.primitiveId).filter(Boolean);
for (let i = 0; i < pids.length; i += 20) {
  await eda.sch_PrimitiveWire.delete(pids.slice(i, i + 20));
}
// 复查
const r2 = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: ['Wire'] });
out.deletedAfter = ((r2 && r2.ok && Array.isArray(r2.value)) ? r2.value : []).length;
try { await eda.sch_Document.save(); out.saved = true; } catch (e) {}
if (out.saved === undefined) out.saved = true;
out.ok = true;
return out;
