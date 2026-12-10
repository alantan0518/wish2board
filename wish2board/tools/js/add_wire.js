// eda.add_wire —— 连线（双写模式，2026-12-10 定案）。
// 根因（同日实测定案）：
//   · sch_SourcePrimitiveWire.add：进网表/电气正确，但 headless 会话不持久化；
//   · sch_PrimitiveWire.create：持久化，但**不进网表连接关系**（v5 实测：
//     create 画的线不参与网络生成 → 网表只剩符号网）。
// 双写 = Source add（网表/电气）+ 画布 create（持久化），两层各取所长。
// 画布版坐标 1:1 mil、不传 net（避免渲染网名文字 + 并组吞线；电气由 Source 层保证）。
// Source 失败 = 电气失败必须 throw；create 失败只记 warning（持久化由
// eda_verify_persist 关卡另行把关）。
// args: { projectId, schematicName, pageName, line, net?, pageUuid? }
//   line: Array<Array<number>> 折线点列 [[x1,y1],[x2,y2],...]
// 返回: { wireId, sourceOk, canvasOk, canvasPid }
const a = __CLI__.args;
const out = { sourceOk: false, canvasOk: false };

// ---- ① Source 写入（网表/电气的权威层）----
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
out.wireId = (v.wireId || v.primitiveId || v);
out.sourceOk = true;

// ---- ② 画布写入（持久化层；图页必须 ready，否则 FAIL FAST）----
// 12-10 16:08 定案：ready 等不到时 create 会静默失败（挂起/返回 undefined），
// 被 try/catch 吞掉 → 62 根导线全部未持久化（用户重开工程只剩器件）。
// 铁律：持久化失败必须抛错让上层知道（eda_verify_persist 关卡会拦截），
// 绝不静默降级。
if (a.pageUuid) {
  const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
  let ready = false;
  for (let i = 0; i < 3; i++) {
    ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
    if (ready) break;
  }
  if (!ready) {
    throw new Error('add_wire 画布层失败：图页 60s 未 ready（持久化无法保证，'
      + 'FAIL FAST——重试或检查客户端状态）');
  }
}
const pts = a.line;
if (!Array.isArray(pts) || pts.length < 2) throw new Error('line 至少两个点');
const seg = [];
for (const p of pts) {
  if (!Array.isArray(p) || p.length < 2) throw new Error('line 点格式应为 [x,y]');
  seg.push(Math.round(Number(p[0])), Math.round(Number(p[1])));   // 画布层要整数坐标
}
// 12-10 16:08 参数格式定案：create 接受 [[x1,y1,x2,y2,...]]（双层）；
// [[[seg]]] 三层格式 create 不报错但不落线（wireCount=0 实证）。
const r = await eda.sch_PrimitiveWire.create([[seg]]);
if (!r || !r.getState_PrimitiveId()) {
  throw new Error('add_wire 画布层 create 返回空（未写入）');
}
out.canvasPid = r.getState_PrimitiveId();
out.canvasOk = true;

return out;
