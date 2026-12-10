// easyeda-cli Skill 练习 · PCB 前置：激活 PCB 文档（画布 API 前置条件）
// args: { pcbUuid }
const a = __CLI__.args;
let tabId = null;
try { tabId = await eda.dmt_EditorControl.openDocument(a.pcbUuid); }
catch (e) { return { tabId: null, error: String(e && e.message || e).slice(0, 200) }; }
let ready = null;
try { ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000); }
catch (e) { return { tabId, ready: null, error: String(e && e.message || e).slice(0, 200) }; }
return { tabId, ready };
