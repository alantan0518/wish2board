// verify-persist-1210.js —— 跨会话持久化验证（只读，2026-12-10）。
// 在「重新打开工程之后」的会话里执行：读导线数量 + 网表网络数 + netlistComparison。
// 这是对「回读到数据 ≠ 持久化成功」教训的直接落实。
// args: { projectUuid, schematicName, pageName, pageUuid, schUuid, pcbUuid, minWires, minNets }
const a = __CLI__.args || {};
const out = {};

// ---- 1. 激活原理图页 ----
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 3 && !ready; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
}
out.schReady = ready;
out.tabId = tab;

// ---- 2. 读导线数量（关键：重开后还在不在）----
const REGION = { minX: -2000, minY: -2000, maxX: 6000, maxY: 6000 };
try {
  const r = await eda.sch_Document.getElementsInRegion({
    projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName,
    region: REGION, types: ['Wire'],
  });
  out.wireCount = (r && r.ok && Array.isArray(r.value)) ? r.value.length : -1;
  out.wireCountOk = out.wireCount >= (a.minWires || 62);
} catch (e) { out.wireCountErr = String(e && e.message || e).slice(0, 200); }

// ---- 3. 读网表（Protel2：看网络数）----
try {
  const t = await eda.sch_Netlist.getNetlist('Protel2');
  const nets = [];
  if (t) {
    const lines = t.split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].trim() === '(') {
        const cand = (lines[i + 1] || '').trim();
        if (cand && !/^\)/.test(cand)) nets.push(cand);
      }
    }
  }
  out.netCount = nets.length;
  out.netNames = nets;
  out.netCountOk = out.netCount >= (a.minNets || 15);
} catch (e) { out.netErr = String(e && e.message || e).slice(0, 200); }

// ---- 4. netlistComparison（闸门口径）----
try {
  const d = await eda.sys_Tool.netlistComparison(a.schUuid, a.pcbUuid);
  out.comparisonCount = Array.isArray(d) ? d.length : -1;
} catch (e) { out.comparisonErr = String(e && e.message || e).slice(0, 200); }

return out;
