// eda.open_project —— 打开工程并（可选）激活文档（画布 API 前置条件）。
// args: { projectUuid, documentUuid? }（documentUuid = 图页 pageUuid，实测 openDocument 只认 page 级 uuid）
// 返回: { opened, tabId, ready }
// 实测纠正（2026-12-08）：
//   - openDocument 传 schematic uuid 返回 null，传 page uuid 才返回 tabId（格式 pageUuid@projectUuid）
//   - waitForDocumentReady 首次可能 false（画布冷启动），重试 3 次再判失败
const a = __CLI__.args;
const opened = await eda.dmt_Project.openProject(a.projectUuid);
if (opened !== true) throw new Error('openProject 返回 ' + opened + '：打开工程失败');
let info = null;
for (let i = 0; i < 8; i++) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-open-' + Math.random(), 800, r));
  info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info && info.uuid === a.projectUuid) break;
}
if (!info || info.uuid !== a.projectUuid) {
  throw new Error('openProject 后回读失败：当前工程不是目标（current=' + (info && info.uuid) + '）');
}
if (!a.documentUuid) return { opened: true, tabId: null, ready: null };
const tabId = await eda.dmt_EditorControl.openDocument(a.documentUuid);
if (!tabId) throw new Error('openDocument 返回空：激活文档失败（须传 page 级 uuid，收到=' + a.documentUuid + '）');
let ready = false;
for (let i = 0; i < 3 && !ready; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000) === true;
  if (!ready) await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-rdy-' + Math.random(), 2000, r));
}
if (!ready) throw new Error('waitForDocumentReady 三次重试仍超时：文档未就绪，禁止读画布 API');
return { opened: true, tabId, ready: true };
