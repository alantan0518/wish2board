// eda.add_wire —— 连线（画布级 API，2026-12-10 持久化定案后切换）。
// args: { projectId, schematicName, pageName, line, net?, pageUuid? }
//   line: Array<Array<number>> 折线点列 [[x1,y1],[x2,y2],...]（Python 侧现有格式）
// 返回: { wireId, pid, net }
// 为什么弃用 sch_SourcePrimitiveWire.add（实测定案，2026-12-10）：
//   headless 会话里该 API 写入不持久化——同会话读在、关会话重开即消失，
//   save()/waitForPersistReady/waitForAllDocsConsistent 三个信号全部假成功。
//   画布级 sch_PrimitiveWire.create（需图页激活）真正持久化（跨会话验证过）。
// 坐标：mil 1:1（实测 create 接受 mil 坐标原样，官方示例的 2000+ 是另一坐标系）。
// 注意：create 自动并组——端点落在既有导线组上会并入该组并跟随其网络；
//       需保持独立网络的导线，端点不得落在既有组上（见 run/fix-q1-v4.js 复盘）。
const a = __CLI__.args;

// 激活原理图页（画布 API 前置；pageUuid 缺省时依赖调用方已激活）
if (a.pageUuid) {
  const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
  for (let i = 0; i < 3; i++) {
    if (await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true) break;
  }
}

// 折线点列 [[x1,y1],[x2,y2],[x3,y3]] -> 画布 create 的 [[x1,y1,x2,y2,x3,y3,...]]
const pts = a.line;
if (!Array.isArray(pts) || pts.length < 2) {
  throw new Error('add_wire: line 至少两个点，收到 ' + JSON.stringify(pts));
}
const seg = [];
for (const p of pts) {
  if (!Array.isArray(p) || p.length < 2) {
    throw new Error('add_wire: line 点格式应为 [x,y]，收到 ' + JSON.stringify(p));
  }
  seg.push(Number(p[0]), Number(p[1]));
}

// net 可选（可选字段传 null 会 PARAM_INVALID——实测）
const args = [[seg]];
if (a.net) args.push(a.net);
const r = await eda.sch_PrimitiveWire.create(...args);
if (!r) throw new Error('add_wire: create 返回空');
const pid = r.getState_PrimitiveId();
if (!pid) throw new Error('add_wire: 拿不到 primitiveId');
return { wireId: pid, pid: pid, net: r.getState_Net() };
