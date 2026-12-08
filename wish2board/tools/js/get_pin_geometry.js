// eda.get_pin_geometry —— 读器件引脚绝对坐标（连线端点计算依据）。
// args: { projectId, schematicName, pageName, primitiveId }
// 返回: { pins: [...] }
const a = __CLI__.args;
const res = await eda.sch_SourcePin.getGeometry({
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
  primitiveId: a.primitiveId,
});
if (!res || res.ok !== true) throw new Error('get_pin_geometry 失败: ' + JSON.stringify(res && res.error || res));
return { pins: res.value };
