// eda.auto_route —— 异步自动布线（startAutoRouting + getAutoJobStatus 轮询）。
// args: { timeoutMs? }  轮询上限，默认 120000
// 返回: { jobId, state, routabitity, traceCount, viaCount, ratlineCount, outsideCount, errorCount, keyLogs }
//
// 为什么不用同步版 autoRouting()：翻车 #10 实测，无板框时同步版返回 0/N 且
// 不报错（静默全败），异步版直接抛"引擎拒绝"。有板框后异步版返回真实指标：
// autoroute-7 → routabitity=1、62 走线、0 飞线（2026-12-08 16:22 实测）。
// routabitity < 1 不算成功：throw，让上层如实升级，严禁把部分布线报成完成。
const a = __CLI__.args || {};
const TIMEOUT = Number.isFinite(a.timeoutMs) ? a.timeoutMs : 120000;

// 前置硬检查：板框必须存在（layer 11 折线），否则布线引擎必拒绝
const plAll = await eda.pcb_PrimitivePolyline.getAll();
const plArr = Array.isArray(plAll) ? plAll : (plAll && plAll.items) || [];
const outline = plArr.find(p => p.layer === 11);
if (!outline) {
  throw new Error('PCB 没有板框（layer 11 无折线）：布线引擎会拒绝所有引脚'
    + '（日志 "outside the board outline"）。先调用 eda_set_board_outline 画板框再布线');
}

const job = await eda.pcb_Document.startAutoRouting();
if (!job || !job.jobId) throw new Error('startAutoRouting 未返回 jobId: ' + JSON.stringify(job));
const jobId = job.jobId;

// 轮询到 completed / failed / 超时
const t0 = Date.now();
let status = null;
while (Date.now() - t0 < TIMEOUT) {
  status = await eda.pcb_Document.getAutoJobStatus(jobId);
  if (status && (status.state === 'completed' || status.state === 'failed')) break;
  await new Promise(r => setTimeout(r, 1000));
}
if (!status || (status.state !== 'completed' && status.state !== 'failed')) {
  throw new Error('布线作业 ' + jobId + ' 超时（' + TIMEOUT + 'ms）：最后状态 '
    + JSON.stringify(status));
}

// 收结果指标
const lg = await eda.pcb_Document.getAutoJobLog(jobId);
const logs = (lg && lg.logs) || [];
const result = (lg && lg.result) || {};
const outsideCount = logs.filter(l => /outside the board outline/.test(l.message || '')).length;
const errorCount = logs.filter(l => l.level === 'error').length;

// 画布实测统计（result.traces 可能为空数组，以画布为准）
const lineAll = await eda.pcb_PrimitiveLine.getAll();
const lineArr = Array.isArray(lineAll) ? lineAll : (lineAll && lineAll.items) || [];
const trackCount = lineArr.filter(l => l.layer === 1 || l.layer === 2).length;
let viaCount = 0;
try {
  const vs = await eda.pcb_PrimitiveVia.getAll();
  const varr = Array.isArray(vs) ? vs : (vs && vs.items) || [];
  viaCount = varr.length;
} catch (e) { /* via 统计失败不致命 */ }
let ratlineCount = -1;
try {
  const rl = await eda.pcb_Document.getRatlines();
  const rarr = Array.isArray(rl) ? rl : (rl && rl.items) || [];
  ratlineCount = rarr.length;
} catch (e) { /* 飞线接口失败不致命 */ }

const out = {
  jobId, state: status.state,
  routabitity: result.routabitity !== undefined ? result.routabitity : null,
  trackCount, viaCount, ratlineCount, outsideCount, errorCount,
  keyLogs: logs.filter(l => /outside|rate|score|unrout|fail/i.test(l.message || ''))
    .slice(-6).map(l => (l.message || '').slice(0, 160)),
};

if (status.state === 'failed') {
  throw new Error('布线作业失败: ' + JSON.stringify(out).slice(0, 400));
}
if (out.routabitity !== null && out.routabitity < 1) {
  // 部分布线 = 未收敛，如实 throw（严禁报成功）
  throw new Error('布线未收敛：routabitity=' + out.routabitity
    + '（走线 ' + trackCount + '、飞线残留 ' + ratlineCount + '）: '
    + JSON.stringify(out).slice(0, 400));
}
return out;
