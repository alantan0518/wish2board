// eda.pcb_sync_route —— 原理图变更导入 PCB + 自动布局 + 自动布线。
// args: { schematicUuid? }（省略=同 Board 关联原理图）
// 返回: { imported, layout, routing }
// 实测（2026-12-08）：布局布线真入口在 pcb_Document（非 sch_Document）；
// importChanges 传 force=true 跳过弹窗、全量导入并等待完成（官方 CLI 推荐）。
const a = __CLI__.args || {};
const imported = a.schematicUuid
  ? await eda.pcb_Document.importChanges(a.schematicUuid, true)
  : await eda.pcb_Document.importChanges(undefined, true);
if (imported !== true) throw new Error('importChanges 返回 ' + imported + '：导入失败（游离 PCB 或原理图 UUID 错误）');
const layout = await eda.pcb_Document.autoLayout();
const routing = await eda.pcb_Document.autoRouting();
return {
  imported: true,
  layout: layout === undefined ? 'done' : layout,
  routing: routing === undefined ? 'done' : routing,
};
