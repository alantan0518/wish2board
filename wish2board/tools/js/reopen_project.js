// eda.reopen_project —— 轻量重挂载工程（不激活文档，2026-12-10 实战逻辑固化）。
// args: { projectUuid }
// 返回: { ok, attempts, currentAfter }
// 背景：open_project.js 在重挂载场景会做 openDocument + waitForDocumentReady(3×30s)，
// 冷会话下经常撞 90s 超时；而文档激活由后续脚本（如 verify_persist.js）自行完成，
// 重挂载本身只需 openProject + 轮询确认。本逻辑与 run/verify-pcb-pipeline-js/reopen.js
// 同源（今天多轮实机验证通过：冷启动首调 openProject 可能 false，必须重试）。
const a = __CLI__.args;
const out = { attempts: [], ok: false };
for (let i = 0; i < 6; i++) {
  let opened = null, err = null;
  try { opened = await eda.dmt_Project.openProject(a.projectUuid); }
  catch (e) { err = String(e && e.message || e).slice(0, 160); }
  let cur = null;
  try { cur = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { /* ignore */ }
  out.attempts.push({ i, opened, err, current: cur && cur.uuid });
  if (opened === true || (cur && cur.uuid === a.projectUuid)) { out.ok = true; break; }
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-re-' + i + '-' + Math.random(), 2000, r));
}
try { out.currentAfter = await eda.dmt_Project.getCurrentProjectInfo(); }
catch (e) { out.currentAfterErr = String(e && e.message || e).slice(0, 160); }
if (!out.ok) {
  throw new Error('重挂载工程失败（openProject 6 次重试未成功）：' +
    JSON.stringify(out.attempts.slice(0, 3)));
}
return out;
