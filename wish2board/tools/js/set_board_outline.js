// eda.set_board_outline —— PCB 画板框（layer 11 = Board Outline Layer）。
//
// 翻车 #10 根因（2026-12-08 实测闭环）：createProject 初始化的 PCB 没有板框
// → 布线引擎拒绝工作：startAutoRouting 抛"自动布线作业启动失败"，
//   同步版 autoRouting() 恒 0/N，getAutoJobLog 恒 {logs:[],result:null}，
//   日志满屏 "Pin ... is outside the board outline, marked as unreachable"。
// 补板框后同一块板 autoroute-7：routabitity=1、62 条走线、0 飞线、0 error。
//
// 三个坑（全部实测踩过，别再踩）：
// 1) 板框层只能用 Polyline 画。官方文档 PCB_PrimitiveLine.create 备注原文：
//    「板框层（BOARD_OUTLINE = 11）须用 Polyline 绘制，本接口不适用」——
//    layer 11 用 PrimitiveLine.create 任何 net 取值都报
//    "Cannot read properties of undefined (reading 'primitiveId')"。
// 2) createPolygon 入参是【源数组】：['R', x, y, w, h, rot, fillet]。
//    传点列数组不报错、静默返回 undefined（内部 catch{} 吞异常）→
//    Polyline.create 死在 "complexPolygon.getSource is not a function"。
// 3) 单位 = mil（与 getPrimitivesBBox / getState_X 一致，引擎内部自转 0.01mil，
//    不要自己 ×100）；R 模式 (x,y) 是【左上角】：x=minX，y=maxY（顶边），
//    矩形向右延伸 W、向下延伸 H。把 y 当底边(minY)板框会整个下沉到元件区外。
//
// args: { margin?: number }  外扩边距，单位 mil，默认 50
// 返回: { pid, layer, replaced, compBBox, rect }
const a = __CLI__.args || {};
const M = Number.isFinite(a.margin) ? a.margin : 50;

// 1. 幂等：删掉已有 layer 11 折线（重复调用不叠加板框）
let replaced = 0;
const plAll = await eda.pcb_PrimitivePolyline.getAll();
const plArr = Array.isArray(plAll) ? plAll : (plAll && plAll.items) || [];
for (const p of plArr) {
  if (p.layer === 11 && p.primitiveId) {
    await eda.pcb_PrimitivePolyline.delete([p.primitiveId]);
    replaced++;
  }
}

// 2. 量全部元件真实包围盒（mil）。必须在 autoLayout 之后调用——
//    布局会挪元件，先画框再布局会把元件甩到框外。
const comps = await eda.pcb_PrimitiveComponent.getAll();
const carr = Array.isArray(comps) ? comps : (comps && comps.items) || [];
const ids = carr.map(c => c.primitiveId).filter(Boolean);
if (!ids.length) throw new Error('PCB 上没有元件：先 eda_import_changes 导入并布局，再画板框');
const bbox = await eda.pcb_Primitive.getPrimitivesBBox(ids);
if (!bbox || !Number.isFinite(bbox.minX)) {
  throw new Error('元件包围盒计算失败：getPrimitivesBBox 返回 ' + JSON.stringify(bbox));
}

// 3. 板框矩形（mil）：x=minX-M，y=maxY+M（顶边），W/H 为宽高
const X = Math.round(bbox.minX - M);
const Y = Math.round(bbox.maxY + M);
const W = Math.round(bbox.maxX - bbox.minX + 2 * M);
const H = Math.round(bbox.maxY - bbox.minY + 2 * M);

// 4. createPolygon 源数组（格式不合法返回 undefined，必须判空）
const poly = eda.pcb_MathPolygon.createPolygon(['R', X, Y, W, H, 0, 0]);
if (!poly) {
  throw new Error('createPolygon 返回 undefined：源数组格式不合法 R,' + [X, Y, W, H].join(','));
}

// 5. 画到 layer 11（net 是字符串类型，传空串）
const pl = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false);
if (!pl) throw new Error('PrimitivePolyline.create 返回 undefined：板框绘制失败');
const pid = await pl.getState_PrimitiveId();
const layerBack = await pl.getState_Layer();
if (layerBack !== 11) throw new Error('板框层回读不符：期望 11，实际 ' + layerBack);

// 6. 保存（布线引擎读的是持久化后的板框）
await eda.pcb_Document.save();

return {
  pid, layer: layerBack, replaced, compBBox: bbox,
  rect: { X, Y, W, H, unit: 'mil', xRange: [X, X + W], yRange: [Y - H, Y] },
};
