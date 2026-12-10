// 控制实验：重开会话后各类图元分别还剩多少（器件/导线/网络符号/网名标签）。
// args: { projectUuid, schematicName, pageName, pageUuid }
const a = __CLI__.args || {};
const out = {};

// 激活原理图页
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 3 && !ready; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
}
out.schReady = ready;

// 画布一致等待（原理图激活时才有效）
try {
  out.consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
} catch (e) { out.consistentErr = String(e && e.message || e).slice(0, 200); }

const REGION = { minX: -2000, minY: -2000, maxX: 6000, maxY: 6000 };
for (const t of ['Component', 'Wire', 'NetFlag', 'NetLabel']) {
  try {
    const r = await eda.sch_Document.getElementsInRegion({
      projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName,
      region: REGION, types: [t],
    });
    out['n_' + t] = (r && r.ok && Array.isArray(r.value)) ? r.value.length : -1;
    if (t === 'Wire' && r && r.ok && Array.isArray(r.value) && r.value.length) {
      out.wireSamples = r.value.slice(0, 3).map(w => JSON.stringify(w).slice(0, 200));
    }
  } catch (e) { out['n_' + t + '_err'] = String(e && e.message || e).slice(0, 150); }
}

// 网表长度
try {
  const s = await eda.sch_Netlist.getNetlist('Protel2');
  out.schNetlistLen = s ? s.length : -1;
  const j = await eda.sch_Netlist.getNetlist('JLCEDA');
  out.schNetlistJsonLen = j ? j.length : -1;
} catch (e) { out.netErr = String(e && e.message || e).slice(0, 200); }

return out;
