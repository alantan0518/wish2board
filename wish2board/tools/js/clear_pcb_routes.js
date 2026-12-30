// eda.clear_pcb_routes —— 清 PCB 走线/过孔/覆铜（保留器件与板框）。
//
// v24（12-30 555 第 8 跑根因）：收敛阶段 Agent 改原理图后不敢重导入
// （"布线后严禁重导入"会触发 autoLayout 重布局、旧走线留在原地 → 187 错
// 实测）。治法：同步路径 = 清走线 → import_changes 重导入重布局 →
// 重画板框 → 重跑 autoroute/pour/drc。
// 只删：pcb_PrimitiveLine（走线）、pcb_PrimitiveVia（过孔）、
//       pcb_PrimitivePour（覆铜）。保留器件、板框（layer 11 polyline）。
// args: { pcbUuid? } 不传则用当前激活文档
// 返回: { ok, lines, vias, pours }
const a = __CLI__.args || {};
const arr = (x) => Array.isArray(x) ? x : (x && x.items) || [];

async function delAll(getter, del, name) {
  let n = 0;
  for (let guard = 0; guard < 50; guard++) {
    const all = arr(await getter());
    const ids = all.map(x => x && x.primitiveId).filter(Boolean);
    if (!ids.length) break;
    for (let i = 0; i < ids.length; i += 20) {
      await del(ids.slice(i, i + 20));
      n += Math.min(20, ids.length - i);
    }
  }
  return n;
}

const lines = await delAll(
  () => eda.pcb_PrimitiveLine.getAll(),
  (ids) => eda.pcb_PrimitiveLine.delete(ids), 'line');
const vias = await delAll(
  () => eda.pcb_PrimitiveVia.getAll(),
  (ids) => eda.pcb_PrimitiveVia.delete(ids), 'via');
const pours = await delAll(
  () => eda.pcb_PrimitivePour.getAll(),
  (ids) => eda.pcb_PrimitivePour.delete(ids), 'pour');

try { await eda.pcb_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }); } catch (e) {}

return { ok: true, lines, vias, pours };
