// easyeda-cli Skill 练习 · 会话重建后重新挂载已有工程（幂等，不新建、不改数据）
// headless bare editor 的 getCurrentProjectInfo() 冷启动会返回 undefined，
// 故只做 openProject + 轮询等待，不依赖工作区树遍历。
// args: { projectUuid }
const a = __CLI__.args;
const opened = await eda.dmt_Project.openProject(a.projectUuid);
if (opened !== true) throw new Error('openProject 返回 ' + opened);
let info = null;
for (let i = 0; i < 12; i++) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-ro-' + Math.random(), 800, r));
  try { info = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { info = null; }
  if (info && info.uuid === a.projectUuid) break;
}
const ready = !!(info && info.uuid === a.projectUuid);
if (!ready) throw new Error('openProject 后工程未就绪（current=' + (info && info.uuid) + '）');
return { opened, ready, currentUuid: info.uuid };
