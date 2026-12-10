// easyeda-cli Skill 练习 · 阶段 4：网名短桩 + 电源/地专属符号 + 未用脚打 X + 保存
// 用户标准（2026-12-09）：3V3/GND 这类网络有 EDA 原生电源/地符号时，导线不再重复写网名。
// 实测依据：符号（addNetFlag）承载网名，与导线同名网并成同一网络。
// args: { projectUuid, schematicName, pageName,
//         wires:[{pid,pinId,x,y,side,net,kind}], nc:[{pid,pinId}] }
const a = __CLI__.args;
const IDENT = {
  projectId: a.projectUuid,
  schematicName: a.schematicName,
  pageName: a.pageName,
};
const L = 20;
// 符号朝向：沿短桩方向继续往外（Power 与 Ground 方向相反，隔离实测值）
const ROT = {
  left:   { Power: 90,  Ground: 270 },
  right:  { Power: 270, Ground: 90  },
  top:    { Power: 0,   Ground: 180 },
  bottom: { Power: 180, Ground: 0   },
};
function endOf(side, x, y) {
  if (side === 'left') return [x - L, y];
  if (side === 'right') return [x + L, y];
  if (side === 'top') return [x, y - L];
  return [x, y + L];               // bottom / 未知侧
}

const stat = { wires: 0, flags: 0, flagsSkipped: 0, nc: 0, ncFailed: 0, errors: [] };
const anchors = new Set();
const netByFlag = new Set();

// ---- ① 先定符号落位（纯几何：锚点不重合；放不下就退回导线带网名）----
for (const w of a.wires) {
  if (!w.kind) continue;
  const [ex, ey] = endOf(w.side, w.x, w.y);
  const key = Math.round(ex) + ',' + Math.round(ey);
  if (anchors.has(key)) { stat.flagsSkipped++; continue; }
  const rot = (ROT[w.side] || ROT.right)[w.kind];
  let r;
  try {
    r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
      ...IDENT, type: w.kind, net: w.net, x: ex, y: ey,
      rotation: rot, mirror: false,
    });
  } catch (e) { stat.flagsSkipped++; continue; }
  if (!r || r.ok !== true) { stat.flagsSkipped++; continue; }
  anchors.add(key);
  netByFlag.add(w.pid + '|' + w.pinId);
  stat.flags++;
}

// ---- ② 写导线：落了符号的脚不带 net，其余带 net ----
for (const w of a.wires) {
  const [ex, ey] = endOf(w.side, w.x, w.y);
  const opts = { ...IDENT, line: [[w.x, w.y], [ex, ey]] };
  const hasFlag = netByFlag.has(w.pid + '|' + w.pinId);
  if (!hasFlag && w.net) opts.net = w.net;
  let r;
  try { r = await eda.sch_SourcePrimitiveWire.add(opts); }
  catch (e) { stat.errors.push('wire ' + w.pid + '|' + w.pinId + ': ' + String(e && e.message || e).slice(0, 120)); continue; }
  if (!r || r.ok !== true) {
    stat.errors.push('wire ' + w.pid + '|' + w.pinId + ': ' + JSON.stringify(r && r.error || r).slice(0, 140));
    continue;
  }
  stat.wires++;
}

// ---- ③ 未使用引脚打 X ----
for (const n of a.nc) {
  try {
    const r = await eda.sch_SourcePin.setNoConnect({
      ...IDENT, primitiveId: n.pid, pinId: n.pinId, noConnect: true,
    });
    if (r && r.ok) stat.nc++; else stat.ncFailed++;
  } catch (e) { stat.ncFailed++; }
}

// ---- ④ 保存（Skill：写后必须等待屏障，读网表前另调 waitForAllDocsConsistent）----
let saved = null;
try { saved = await eda.sch_Document.save(); }
catch (e) { stat.errors.push('save: ' + String(e && e.message || e).slice(0, 160)); }
return { ...stat, saved };
