// eda.clear_page —— 清空原理图页（删全部器件+导线+符号，Agent 自救工具）。
// 背景（12-11 直播轮）：工程被污染（超时重试叠加器件）时，Agent 在升级里
// 点名要清空能力。对策：区域查全量 → 批量删（Component/Wire/Symbol）→
// 复查清零 → save。删 PCB 侧残留不在此工具范围（PCB 用 import_changes 重建）。
// args: { projectId, schematicName, pageName, pageUuid }
// 返回: { ok, ready, deleted: {Component, Wire, Symbol}, after: {...}, save }
const a = __CLI__.args || {};
const out = { ok: false };
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 6; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (ready) break;
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-cl-r-' + i, 2000, r));
}
out.ready = ready;
if (!ready) throw new Error('清空失败：图页 120s 未 ready');

const REGION = { minX: -5000, minY: -5000, maxX: 30000, maxY: 30000 };
const ID = { projectId: a.projectId, schematicName: a.schematicName, pageName: a.pageName };
out.deleted = {};
out.after = {};

async function purge(type) {
  const r = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: [type] });
  const items = (r && r.ok && Array.isArray(r.value)) ? r.value : [];
  out.deleted[type] = items.length;
  const pids = items.map(x => x.primitiveId).filter(Boolean);
  if (pids.length > 0) {
    for (let i = 0; i < pids.length; i += 20) {
      if (type === 'Component') {
        await eda.sch_PrimitiveComponent.delete(pids.slice(i, i + 20));
      } else if (type === 'Wire') {
        await eda.sch_PrimitiveWire.delete(pids.slice(i, i + 20));
      } else if (type === 'Symbol') {
        await eda.sch_PrimitiveSymbol.delete(pids.slice(i, i + 20));
      }
    }
  }
  // 复查
  const r2 = await eda.sch_Document.getElementsInRegion({ ...ID, region: REGION, types: [type] });
  out.after[type] = ((r2 && r2.ok && Array.isArray(r2.value)) ? r2.value : []).length;
}

for (const t of ['Component', 'Wire', 'Symbol']) {
  await purge(t);
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-cl-' + t, 1500, r));
}

try { out.save = await eda.sch_Document.save(); } catch (e) { out.saveError = String(e).slice(0, 100); }
if (out.save === undefined) out.save = true;
out.ok = (out.after.Component === 0) && (out.after.Wire === 0);
if (!out.ok) throw new Error('清空未完成：残留 after=' + JSON.stringify(out.after));
return out;
