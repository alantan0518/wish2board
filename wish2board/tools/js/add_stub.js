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
const L = 20;    // 常规短桩长度（mil）——练习版同款
const L_DENSE = 10;  // v22b：密集引脚区桩长（相邻引脚 10mil 间距实测——20mil 桩
                     // 会越过相邻引脚造成并网；10mil 桩 + NetLabel 是密集区安全画法）
// 符号朝向：沿短桩方向继续往外（Power 与 Ground 方向相反）
const ROT = {
  left:   { Power: 90,  Ground: 270 },
  right:  { Power: 270, Ground: 90  },
  top:    { Power: 0,   Ground: 180 },
  bottom: { Power: 180, Ground: 0   },
};
function endOf(side, x, y, len) {
  const l = len || L;
  if (side === 'left') return [x - l, y];
  if (side === 'right') return [x + l, y];
  if (side === 'top') return [x, y - l];
  return [x, y + l];
}

const stat = { stubs: 0, flags: 0, labels: 0, flagSkipped: 0, errors: [] };
const anchors = new Set();

for (const s of (a.stubs || [])) {
  // v22b 密集引脚检测：±25mil 内有本批其它引脚 → 密集模式
  const others = (a.stubs || []).filter(o => o !== s &&
    Math.abs((o.x || 0) - (s.x || 0)) <= 25 && Math.abs((o.y || 0) - (s.y || 0)) <= 25);
  // v24（12-30 555 第 7 跑根因）：Python 侧按【器件全部引脚几何】预判的
  // dense 标志优先（跨调用相邻脚 —— 本批只有 2 个 stub 时其它脚不可见）
  const dense = s.dense === true || others.length > 0;
  const len = dense ? L_DENSE : L;
  const [ex, ey] = endOf(s.side, s.x, s.y, len);
  const key = Math.round(ex) + ',' + Math.round(ey);

  // ① 电源/地脚：短桩末端 NetFlag（v22b：密集引脚区降级 NetLabel）
  // 根因（12-15 用户亲测）：SOP-8 相邻引脚间距可低至 10mil，而 NetFlag 符号
  // 本体 30mil+——相邻引脚的 VBUS/GND flag 物理堆叠 → 两网并接（NET-002
  // 「电源地短接」）。对策：放 flag 前查图面该位置 ±30mil 内已有 Symbol →
  // 降级 addNetLabel（锚点精确点接触、本体为纯文本，密集区安全）。
  if (dense) {
    // v22b 密集模式：引脚直接挂 NetLabel（零符号本体，10mil 间距下唯一安全），
    // 桩缩 10mil 仅做视觉引出。不走 flag 分支。
    try {
      const r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({
        ...IDENT, net: s.net, x: ex, y: ey, rotation: 0,
      });
      if (r && r.ok === true) stat.labels++; else stat.labelFailed = (stat.labelFailed || 0) + 1;
    } catch (e) { stat.labelFailed = (stat.labelFailed || 0) + 1; }
  } else if (s.kind) {
    if (anchors.has(key)) {
      stat.flagSkipped++;
    } else {
      // 密集检测：±30mil 内已有符号？
      let crowded = false;
      try {
        const near = await eda.sch_Document.getElementsInRegion({
          ...IDENT,
          region: { minX: ex - 30, minY: ey - 30, maxX: ex + 30, maxY: ey + 30 },
          types: ['Symbol'],
        });
        crowded = (near && near.ok && Array.isArray(near.value) && near.value.length > 0);
      } catch (e) { crowded = false; }
      try {
        let r;
        if (crowded) {
          // 降级：NetLabel（锚点接触桩末端，同 flag 语义但无大符号本体）
          r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({
            ...IDENT, net: s.net, x: ex, y: ey, rotation: 0,
          });
          if (r && r.ok === true) { anchors.add(key); stat.labels++; }
          else stat.flagSkipped++;
        } else {
          const rot = (ROT[s.side] || ROT.right)[s.kind];
          r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
            ...IDENT, type: s.kind, net: s.net, x: ex, y: ey,
            rotation: rot, mirror: false,
          });
          if (r && r.ok === true) { anchors.add(key); stat.flags++; }
          else stat.flagSkipped++;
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
