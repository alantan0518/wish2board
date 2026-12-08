// eda.get_symbol_geometry —— 放器件前读符号几何（官方要求：先取几何再算锚点）。
// args: { symbolUuid, libraryUuid, subPartName? }
// 返回: 符号几何（包围盒/引脚连接点相对坐标/所在边）
const a = __CLI__.args;
// 可选参数条件传参（可选字段传 null 可能 PARAM_INVALID）
const geo = a.subPartName
  ? await eda.lib_Symbol.getGeometry(a.symbolUuid, a.libraryUuid, a.subPartName)
  : await eda.lib_Symbol.getGeometry(a.symbolUuid, a.libraryUuid);
if (!geo) throw new Error('get_symbol_geometry 返回 undefined：库条目不存在（symbolUuid=' + a.symbolUuid + '）');
return { geometry: geo };
