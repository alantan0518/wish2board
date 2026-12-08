// eda.ensure_schematic —— 确保工程内有原理图+图页（幂等）。
// args: { projectUuid, schematicName, pageName }
// 返回: { schematicUuid, pageUuid, created, boardName }
// 实测纠正（2026-12-08）：createProject/openProject 后工程已自动初始化
// Board1+Schematic1+P1（官方文档称"不初始化任何文档"与实测不符）；
// 故幂等检查必须读 getCurrentProjectInfo().data 树，而不是先 createSchematic。
const a = __CLI__.args;
const info = await eda.dmt_Project.getCurrentProjectInfo();
if (!info || info.uuid !== a.projectUuid) {
  throw new Error('当前工程不是目标工程：current=' + (info && info.uuid) + ' want=' + a.projectUuid + '（先 open_project）');
}
const boards = info.data || [];
for (const board of boards) {
  const sch = board.schematic;
  if (!sch) continue;
  const pages = sch.page || [];
  const page = pages.find(p => p.name === a.pageName) || pages[0];
  if (page) {
    return { schematicUuid: sch.uuid, pageUuid: page.uuid, created: false, boardName: board.name, schematicName: sch.name, pageName: page.name };
  }
}
// 确实没有才创建
const schUuid = await eda.dmt_Schematic.createSchematic(a.schematicName);
if (!schUuid) throw new Error('createSchematic 返回空 uuid：创建失败');
const pageUuid = await eda.dmt_Schematic.createSchematicPage(schUuid);
if (!pageUuid) throw new Error('createSchematicPage 返回空 uuid（schematic=' + schUuid + '）');
return { schematicUuid: schUuid, pageUuid, created: true, boardName: null, schematicName: a.schematicName, pageName: a.pageName };
