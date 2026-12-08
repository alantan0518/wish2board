// eda.list_projects —— 工程枚举（实测唯一可靠入口：getWorkspaceTree）。
// 返回: { projects: [{uuid, name}] }
// 实测教训：getAllProjectsUuid 恒空、readyState 恒 notLoaded，不可用。
const tree = await eda.dmt_Workspace.getWorkspaceTree();
const projects = [];
(function walk(n) {
  if (!n) return;
  if (n.itemType === 'Project') projects.push({ uuid: n.uuid, name: n.friendlyName });
  (n.teams || []).forEach(walk);
  (n.folders || []).forEach(walk);
  (n.projects || []).forEach(p => projects.push({ uuid: p.uuid, name: p.friendlyName }));
})(tree);
const seen = new Set();
const uniq = projects.filter(p => !seen.has(p.uuid) && seen.add(p.uuid));
return { projects: uniq };
