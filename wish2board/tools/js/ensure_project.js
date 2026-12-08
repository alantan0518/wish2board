// eda.ensure_project —— 建工程或复用同名工程（幂等）。
// args: { friendlyName, projectName, description }
// 返回: { projectUuid, created, friendlyName }
// 铁律：ok:true 不代表业务成功 —— 这里必须回读验证，失败即 throw。
const a = __CLI__.args;
const tree = await eda.dmt_Workspace.getWorkspaceTree();
const found = [];
(function walk(n) {
  if (!n) return;
  if (n.itemType === 'Project') found.push(n);
  (n.teams || []).forEach(walk);
  (n.folders || []).forEach(walk);
  (n.projects || []).forEach(walk);
})(tree);
const hit = found.find(p => p.friendlyName === a.friendlyName);
if (hit) return { projectUuid: hit.uuid, created: false, friendlyName: hit.friendlyName };

const uuid = await eda.dmt_Project.createProject(a.friendlyName, a.projectName, undefined, undefined, a.description || '');
if (!uuid) throw new Error('createProject 返回空 uuid：创建失败（检查登录态/工程名是否含非法字符）');
// 回读验证（铁律）：工程树异步更新，重试若干次
let info = null;
for (let i = 0; i < 10; i++) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-wr-' + Math.random(), 800, r));
  info = await eda.dmt_Project.getProjectInfo(uuid);
  if (info && info.uuid) break;
}
if (!info || !info.uuid) throw new Error('createProject 后回读失败：getProjectInfo 拿不到 uuid=' + uuid);
return { projectUuid: uuid, created: true, friendlyName: info.friendlyName };
