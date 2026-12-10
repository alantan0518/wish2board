// eda.add_wire —— 连线（画布 create 单写版，2026-12-10 17:20 终案）。
// 一天实验链的最终结论（全部实机验证，每个结论都有对照实验支撑）：
//   · 画布 sch_PrimitiveWire.create = **唯一持久化通道**（跨会话存活的线全部
//     来自 create：上午 62 根、16:31 探针、_t-abc B、矩阵首例）。坑：
//     ① 与已有 Source 同坐标线冲突（3f6a4a31 批量 62 连挂）；
//     ② 客户端 openProject 跨工程切换后崩坏（矩阵后 3 例 openProject 挂）。
//   · Source sch_SourcePrimitiveWire.add = **网表/同会话权威**，但线不持久化
//     （d3926783 无 net 线也丢；wireCount=0 三次复现）。
//   · 顺序定案（16:50 调序实验）：**create 先、Source add 后**——干净工程上
//     三连全过（Source 先则 create 必挂）。
// 调用方约束：图页已激活（ensure_page_ready 前置）；单工程单会话（不跨工程）。
// args: { projectId, schematicName, pageName, line, net? }
//   line: Array<Array<number>> 折线点列 [[x1,y1],[x2,y2],...]
// 返回: { wireId, sourceOk, canvasOk, canvasPid }
const a = __CLI__.args;
const out = { canvasOk: false };

// ---- ① 画布 create 先行（持久化层；坐标取整）----
const pts = a.line;
if (!Array.isArray(pts) || pts.length < 2) throw new Error('line 至少两个点');
const seg = [];
for (const p of pts) {
  if (!Array.isArray(p) || p.length < 2) throw new Error('line 点格式应为 [x,y]');
  seg.push(Math.round(Number(p[0])), Math.round(Number(p[1])));
}
async function sleep(ms) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-th-' + Math.random(), ms, r));
}
let r = null;
let lastErr = null;
for (let attempt = 0; attempt < 4; attempt++) {
  if (attempt > 0) await sleep(10000 * Math.pow(2, attempt - 1));  // 10s/20s/40s
  // 17:10 定案：Source add 高频轰炸后 create 有「冷却期被拒」现象（放置 21 器件
  // 后紧接 create 必挂；同会话几分钟后自愈）。退避 10/20/40s（调用方超时 300s）。
  try {
    r = await eda.sch_PrimitiveWire.create([[seg]]);
    if (r && r.getState_PrimitiveId()) break;
    lastErr = 'create 返回空';
    r = null;
  } catch (e) {
    lastErr = String(e && e.message || e).slice(0, 120);
    r = null;
  }
}
if (!r || !r.getState_PrimitiveId()) {
  // 17:25 降级定案：create 失败（客户端深层状态问题，build 会话必现）→
  // Source add 兜底（同会话网表正确），标记 persist_pending（调用方收尾
  // 用「新会话补写」修复持久化——上午 backfill 的成功模式）。
  const opts2 = {
    projectId: a.projectId,
    schematicName: a.schematicName,
    pageName: a.pageName,
    line: a.line,
  };
  if (a.net) opts2.net = a.net;
  const res2 = await eda.sch_SourcePrimitiveWire.add(opts2);
  if (!res2 || res2.ok !== true) {
    throw new Error('add_wire 双层均失败：create（' + lastErr + '）+ Source（'
      + JSON.stringify(res2 && res2.error || res2).slice(0, 120) + '）');
  }
  const v2 = res2.value;
  out.wireId = (v2 && (v2.wireId || v2.primitiveId)) || null;
  out.sourceFallback = true;
  out.canvasError = lastErr;
  return out;
}
out.canvasPid = r.getState_PrimitiveId();
out.canvasOk = true;

// ---- ② Source add 已移除（17:20 终案）----
// 实测互斥：Source 线存在 → 画布 create 同坐标必挂（62 连挂 ×4 组实验）。
// 网表/网名由 NetLabel / NetFlag 承载（decorate 阶段落），本层只管几何持久化。

return out;
