// verify-pcb-pipeline · 激活 PCB 文档 + 用只读画布 API 判定「画布是否真可用」
// args: { pcbUuid }
// 实测背景（2026-12-10）：headless 重挂载已有工程时 waitForDocumentReady 可能长期 false，
// 所以不把它当唯一判据，额外实读一次 pcb_Net.getAllNets()。
const a = __CLI__.args;
const out = { attempts: [], tabId: null, ready: false, canvasOk: false, nets: -1 };
let tabId = null;
for (let i = 0; i < 3 && !tabId; i++) {
  try { tabId = await eda.dmt_EditorControl.openDocument(a.pcbUuid); }
  catch (e) { out.attempts.push({ i, openErr: String(e && e.message || e).slice(0, 160) }); }
  if (!tabId) await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-ao-' + i + '-' + Math.random(), 1500, r));
}
out.tabId = tabId;
if (tabId) {
  for (let i = 0; i < 4 && !out.ready; i++) {
    try { out.ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 20000) === true; }
    catch (e) { out.attempts.push({ i, waitErr: String(e && e.message || e).slice(0, 160) }); }
    if (!out.ready) await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-ar-' + i + '-' + Math.random(), 1000, r));
  }
}
try {
  const nets = await eda.pcb_Net.getAllNets();
  out.nets = Array.isArray(nets) ? nets.length : -1;
  out.canvasOk = Array.isArray(nets) && nets.length > 0;
} catch (e) { out.canvasErr = String(e && e.message || e).slice(0, 200); }
return out;
