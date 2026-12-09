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
  const err = (res && res.error) || res;
  const raw = JSON.stringify(err);
  // 翻车 #11（2026-12-09 实机）：lib_Device.search 是「立创商城」实查，部分商城器件
  // 在 EDA 来源库里没有对应原理图器件（如 MF1/8W-5.1KΩ±1%T52 系列直插电阻）。
  // 实查通过 ≠ 能放置。7 种 libraryUuid 组合全部验证无救法，唯一出路是换料。
  // 必须给 LLM 可操作指引，否则它会误判为「整个电阻库坏了」而盲目重试同系列 8 次。
  if (raw.includes('DEVICE_NOT_FOUND')) {
    throw new Error(
      'DEVICE_NOT_FOUND：该立创编号虽通过商城实查，但 EDA 来源库中不存在对应原理图器件，' +
      '无法放置。这不是整个元件库故障——其它编号可以正常放置。' +
      '请立即从最近一次 search_components 返回的其它 candidates 中换一个编号' +
      '（优先 R0603/R0805 等贴片封装、名称不含 Ω/± 的器件），不要反复试同一系列或同一个编号。' +
      '原始错误=' + raw
    );
  }
  throw new Error('place 失败: ' + raw);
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
