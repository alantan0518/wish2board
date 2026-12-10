// verify-pcb-pipeline · 重新挂载已有 online 工程（bare editor 冷启动首调可能返回 false）
// args: { projectUuid }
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
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-ro-' + i + '-' + Math.random(), 2000, r));
}
try { out.currentAfter = await eda.dmt_Project.getCurrentProjectInfo(); }
catch (e) { out.currentAfterErr = String(e && e.message || e).slice(0, 160); }
return out;
