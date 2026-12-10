// eda.ensure_page_ready —— 激活图页并等待渲染就绪（画布写入的前置，12-10 16:08）。
// 图页不 ready 时 sch_PrimitiveWire.create 会静默失败（挂起/空返回）——
// 62 根导线丢失的根因。本脚本重试等待，ready 不了就抛错（FAIL FAST）。
// args: { pageUuid }
const a = __CLI__.args;
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 8; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (ready) break;
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-epr-' + i + '-' + Math.random(), 2000, r));
}
if (!ready) {
  throw new Error('图页 160s 未 ready：画布层写入无法保证持久化（FAIL FAST，'
    + '检查客户端状态后重试）');
}
return { ok: true, tab };
