// eda.add_wire —— 源数据级连线。
// args: { projectId, schematicName, pageName, line, net? }
//   line: Array<number> | Array<Array<number>>（折线点列）
// 返回: { wireId }
const a = __CLI__.args;
// 可选参数条件展开（实测：可选字段传 null 会 PARAM_INVALID）
const opts = {
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
  line: a.line,
};
if (a.net) opts.net = a.net;
const res = await eda.sch_SourcePrimitiveWire.add(opts);
if (!res || res.ok !== true) throw new Error('add_wire 失败: ' + JSON.stringify(res && res.error || res));
const v = res.value;
if (!v) throw new Error('add_wire 返回空 value');
return { wireId: v.wireId || v.primitiveId || v };
