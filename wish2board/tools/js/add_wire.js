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

// ---- ② 画布写入（持久化层；pageUuid 缺省时依赖调用方已激活图页）----
try {
  if (a.pageUuid) {
    const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
    for (let i = 0; i < 3; i++) {
      if (await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true) break;
    }
  }
  const pts = a.line;
  if (!Array.isArray(pts) || pts.length < 2) throw new Error('line 至少两个点');
  const seg = [];
  for (const p of pts) {
    if (!Array.isArray(p) || p.length < 2) throw new Error('line 点格式应为 [x,y]');
    seg.push(Number(p[0]), Number(p[1]));
  }
  const r = await eda.sch_PrimitiveWire.create([[seg]]);
  if (r) {
    out.canvasPid = r.getState_PrimitiveId();
    out.canvasOk = true;
  }
} catch (e) {
  out.canvasError = String(e && e.message || e).slice(0, 160);
}

return out;
