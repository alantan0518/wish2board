// eda.add_stub —— 网名短桩连线（Agent 短桩模式，2026-12-11 v19 重写）。
// 机制来源：12-10 Skill 练习工程 W2B-Skill-LiIon555-1210-B（网表 15 网全对）
// 与引擎 v18j 定案的共同验证——**NetFlag/NetLabel 承载网名 > 裸 net 参数**：
//   · 电源/地脚：短桩末端放 NetFlag（addNetFlag，符号并网染色最可靠）；
//   · 信号脚：短桩带 net（单段线不并组，净名可靠）；
//   · 同网引脚不物理相连——靠 net 名并网（真实工程师画法，练习版实证）。
// 旧 connect_pins 的 pin-to-pin 长折线在并组时净名丢失（六轮 Agent 塌缩根因）。
// args: { projectId, schematicName, pageName,
//         stubs: [{x, y, side, net, kind}] }   // kind: Power/Ground/None
// 返回: { ok, stubs, flags, flagSkipped, errors }
const a = __CLI__.args;
const IDENT = {
  projectId: a.projectId,
  schematicName: a.schematicName,
  pageName: a.pageName,
};
const L = 20;   // 短桩长度（mil）——练习版同款
// 符号朝向：沿短桩方向继续往外（Power 与 Ground 方向相反）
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
  return [x, y + L];
}

const stat = { stubs: 0, flags: 0, flagSkipped: 0, errors: [] };
const anchors = new Set();

for (const s of (a.stubs || [])) {
  const [ex, ey] = endOf(s.side, s.x, s.y);
  const key = Math.round(ex) + ',' + Math.round(ey);

  // ① 电源/地脚：短桩末端 NetFlag（锚点被占则跳过符号，线照画）
  if (s.kind) {
    if (anchors.has(key)) {
      stat.flagSkipped++;
    } else {
      const rot = (ROT[s.side] || ROT.right)[s.kind];
      try {
        const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
          ...IDENT, type: s.kind, net: s.net, x: ex, y: ey,
          rotation: rot, mirror: false,
        });
        if (r && r.ok === true) {
          anchors.add(key);
          stat.flags++;
        } else {
          stat.flagSkipped++;
        }
      } catch (e) {
        stat.flagSkipped++;
      }
    }
  }

  // ② 短桩（电源地脚落了符号则不带 net——符号承载；信号脚一律带 net）
  const opts = { ...IDENT, line: [[s.x, s.y], [ex, ey]] };
  const hasFlag = s.kind && anchors.has(key);
  if (!hasFlag && s.net) opts.net = s.net;
  try {
    const r = await eda.sch_SourcePrimitiveWire.add(opts);
    if (r && r.ok === true) {
      stat.stubs++;
    } else {
      stat.errors.push(String(s.net) + ': ' + JSON.stringify(r && r.error || r).slice(0, 100));
    }
  } catch (e) {
    stat.errors.push(String(s.net) + ': ' + String(e && e.message || e).slice(0, 100));
  }
}

// 写后屏障（练习版时序铁律：读网表/DRC 前必须一致）
try {
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
  stat.consistent = c && c.ok;
} catch (e) { /* 非致命 */ }

stat.ok = stat.errors.length === 0;
return stat;
