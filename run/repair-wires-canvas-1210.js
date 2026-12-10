// repair-wires-canvas-1210.js —— 用画布级 sch_PrimitiveWire.create 重写 62 根导线（2026-12-10 定案修复）。
// 根因（最小复现实验定案）：sch_SourcePrimitiveWire.add 在 headless 会话写入不持久化；
// 画布级 sch_PrimitiveWire.create（要求图页激活）能持久化。本脚本一律用画布级 API。
// 坐标体系（单位校准实验证实）：create 接受 mil 坐标 1:1，无换算；
// 顺便清除实验遗留的测试导线（W2B_TEST_* / W2B_UNIT_*）。
// args: { projectUuid, wires: [{x,y,side,net,kind}] }
const a = __CLI__.args;
const stat = { removed: 0, removedFailed: 0, added: 0, addFailed: 0,
               save: null, persist: null, consistent: null, errors: [] };

// ---- ① 清实验测试线（按网名匹配删除）----
let all = [];
try { all = await eda.sch_PrimitiveWire.getAll(); } catch (e) { stat.errors.push('getAll: ' + String(e && e.message || e).slice(0, 120)); }
const testPids = [];
for (const w of (Array.isArray(all) ? all : [])) {
  const net = (w.getState_Net ? w.getState_Net() : w.net) || '';
  if (net.startsWith('W2B_TEST') || net.startsWith('W2B_UNIT')) {
    testPids.push(w.getState_PrimitiveId ? w.getState_PrimitiveId() : w.primitiveId);
  }
}
for (const pid of testPids) {
  try { await eda.sch_PrimitiveWire.delete([pid]); stat.removed++; }
  catch (e) { stat.removedFailed++; stat.errors.push('del ' + pid + ': ' + String(e && e.message || e).slice(0, 100)); }
}

// ---- ② 读现有导线（幂等：同起终点跳过，双向匹配）----
const L = 20;  // mil
function endOf(side, x, y) {
  if (side === 'left') return [x - L, y];
  if (side === 'right') return [x + L, y];
  if (side === 'top') return [x, y - L];
  return [x, y + L];
}
all = [];
try { all = await eda.sch_PrimitiveWire.getAll(); } catch (e) { /* 已记录 */ }
const have = new Set();
for (const w of (Array.isArray(all) ? all : [])) {
  const pts = (w.getState_Line ? w.getState_Line() : w.line) || [];
  for (const seg of pts) {  // 多段线每段 [x1,y1,x2,y2]
    if (seg.length >= 4) {
      have.add(Math.round(seg[0]) + ',' + Math.round(seg[1]) + ',' + Math.round(seg[2]) + ',' + Math.round(seg[3]));
    }
  }
}

// ---- ③ 画布级写入（mil 1:1，无换算）----
for (const w of a.wires) {
  const [ex, ey] = endOf(w.side, w.x, w.y);
  const k1 = Math.round(w.x) + ',' + Math.round(w.y) + ',' + Math.round(ex) + ',' + Math.round(ey);
  const k2 = Math.round(ex) + ',' + Math.round(ey) + ',' + Math.round(w.x) + ',' + Math.round(w.y);
  if (have.has(k1) || have.has(k2)) { stat.existing = (stat.existing || 0) + 1; continue; }
  // 有电源/地符号承载的脚（kind=Power/Ground 且网为电源地）：导线不带网名（用户标准）；
  // 其余显式传 net。
  const net = (w.kind && (w.net === 'VBUS' || w.net === 'VBAT' || w.net === 'GND')) ? null : (w.net || null);
  try {
    const r = await eda.sch_PrimitiveWire.create([[w.x, w.y, ex, ey]], net);
    if (!r) { stat.addFailed++; stat.errors.push('wire@' + k1 + ': create 返回空'); continue; }
    stat.added++;
    have.add(k1);
  } catch (e) {
    stat.addFailed++;
    stat.errors.push('wire@' + k1 + ': ' + String(e && e.message || e).slice(0, 120));
  }
}

// ---- ④ save + persist + consistent ----
try { stat.save = await eda.sch_Document.save(); } catch (e) { stat.save = 'err:' + String(e && e.message || e).slice(0, 100); }
if (stat.save === undefined) stat.save = true;
try { stat.persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.projectUuid, timeoutMs: 60000 }); }
catch (e) { stat.persist = { error: String(e && e.message || e).slice(0, 120) }; }
try { stat.consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }); }
catch (e) { stat.consistent = { error: String(e && e.message || e).slice(0, 120) }; }

return { ...stat, totalWanted: a.wires.length };
