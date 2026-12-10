// easyeda-cli Skill 练习 · 阶段 1：建工程 / 打开 / 确认原理图页
// 遵循 SKILL.md：检查每个 Source 调用的 ok；工程名由调用方给定，不臆造。
// args: { friendlyName, projectName, schematicName, pageName, description }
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
let hit = found.find(p => p.friendlyName === a.friendlyName);
let created = false;
let projectUuid;
if (hit) {
  projectUuid = hit.uuid;
} else {
  const uuid = await eda.dmt_Project.createProject(
    a.friendlyName, a.projectName, undefined, undefined, a.description || '');
  if (!uuid) throw new Error('createProject 返回空 uuid');
  projectUuid = uuid;
  created = true;
}

const opened = await eda.dmt_Project.openProject(projectUuid);
if (opened !== true) throw new Error('openProject 返回 ' + opened);
let info = null;
for (let i = 0; i < 10; i++) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-su-' + Math.random(), 800, r));
  info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info && info.uuid === projectUuid) break;
}
if (!info || info.uuid !== projectUuid) throw new Error('openProject 后回读失败');

// createProject 实测会自动初始化 Board1 + Schematic1 + P1，幂等复用即可
const boards = info.data || [];
let schematicName = null, pageName = null, pageUuid = null, schematicUuid = null;
for (const board of boards) {
  const sch = board.schematic;
  if (!sch) continue;
  const pages = sch.page || [];
  const page = pages.find(p => p.name === a.pageName) || pages[0];
  if (page) {
    schematicName = sch.name; pageName = page.name;
    pageUuid = page.uuid; schematicUuid = sch.uuid;
    break;
  }
}
if (!schematicName || !pageName) {
  const schUuid = await eda.dmt_Schematic.createSchematic(a.schematicName);
  if (!schUuid) throw new Error('createSchematic 返回空 uuid');
  const pUuid = await eda.dmt_Schematic.createSchematicPage(schUuid);
  if (!pUuid) throw new Error('createSchematicPage 返回空 uuid');
  schematicUuid = schUuid; pageUuid = pUuid;
  schematicName = a.schematicName; pageName = a.pageName;
}
return { projectUuid, created, schematicName, pageName, pageUuid, schematicUuid };
