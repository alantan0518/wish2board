// eda.place_component —— 源数据级放器件（白名单闭环的落点）。
// args: { projectId, schematicName, pageName, libraryUuid, name, x, y, designator?, rotation? }
// 返回: { primitiveId, designator }
// 铁律：add 的返回是 { ok, value } | { ok:false, error } —— ok:false 必须 throw；
//       且放置后回读 get() 验证器件真的在图上。
const a = __CLI__.args;
// 实测纠正：designator/rotation 传 null 会 PARAM_INVALID（必须是字符串/省略）
// —— 可选参数必须用条件展开完全省略字段，不能传 null。
const opts = {
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
  libraryUuid: a.libraryUuid,
  name: a.name,
  x: a.x,
  y: a.y,
};
if (a.designator) opts.designator = a.designator;
if (typeof a.rotation === 'number') opts.rotation = a.rotation;
const res = await eda.sch_SourcePrimitiveComponent.add(opts);
if (!res || res.ok !== true) {
  throw new Error('place 失败: ' + JSON.stringify(res && res.error || res));
}
const placed = res.value; // { primitiveId, designator } 之类
if (!placed || !placed.primitiveId) throw new Error('place 返回缺少 primitiveId: ' + JSON.stringify(placed));
// 回读验证（铁律）
const back = await eda.sch_SourcePrimitiveComponent.get({
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
  primitiveId: placed.primitiveId,
});
if (!back || back.ok !== true) throw new Error('place 后回读失败: ' + JSON.stringify(back && back.error || back));
return { primitiveId: placed.primitiveId, designator: placed.designator || back.value && back.value.designator };
