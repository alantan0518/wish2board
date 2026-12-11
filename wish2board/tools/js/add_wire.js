// eda.add_wire —— 连线（Source 单写·build 内用，2026-12-11 定案）。
// 两日实验链最终架构（build 主链路）：
//   build 会话内：Source add（快、同会话网表权威、100% 稳定）；
//   build 收尾：**新会话** backfill_wires.js 批量 create 补写（唯一真持久化
//   通道——build 会话内 create 是假成功：返回 pid 但重开全丢，12-11 实测
//   同会话 wireCount=62 / 跨会话 wireCount=0）。
// 节流失败处理：Source 无速率问题，单次调用即成。
// args: { projectId, schematicName, pageName, line, net? }
//   line: Array<Array<number>> 折线点列 [[x1,y1],[x2,y2],...]
// 返回: { wireId, sourceOk }
const a = __CLI__.args;
const opts = {
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
  line: a.line,
};
if (a.net) opts.net = a.net;
const res = await eda.sch_SourcePrimitiveWire.add(opts);
if (!res || res.ok !== true) {
  throw new Error('add_wire Source 层失败: ' + JSON.stringify(res && res.error || res));
}
const v = res.value;
if (!v) throw new Error('add_wire Source 返回空 value');
return { wireId: (v.wireId || v.primitiveId || v), sourceOk: true };
