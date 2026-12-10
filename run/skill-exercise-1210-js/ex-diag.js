const out = {};
try {
  const t = await eda.dmt_Workspace.getWorkspaceTree();
  out.tree = { type: typeof t, keys: t ? Object.keys(t).slice(0, 12) : null,
               itemType: t && t.itemType, nTeams: t && (t.teams || []).length,
               nFolders: t && (t.folders || []).length, nProjects: t && (t.projects || []).length };
} catch (e) { out.treeErr = String(e && e.message || e); }
try {
  const i = await eda.dmt_Project.getCurrentProjectInfo();
  out.info = { type: typeof i, keys: i ? Object.keys(i).slice(0, 14) : null,
               uuid: i && i.uuid, dataLen: i && i.data ? i.data.length : null };
} catch (e) { out.infoErr = String(e && e.message || e); }
return out;
