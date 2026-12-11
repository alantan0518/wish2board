// eda.backfill_wires —— 导线持久化补写（新会话专用，2026-12-11 定案）。
// 背景（两日实验链定案）：
//   · build 会话内 create「成功」是假象（返回 pid + 同会话可读，但重开全丢）；
//   · **新会话 + reopen + 激活图页后的 create 真持久化**（12-10 上午 62 根
//     backfill 与多次探针实证）。
// 用法：由 Python 侧新建会话后调用本脚本（不走 build 会话）。
// args: { projectUuid, schematicName, pageName, pageUuid, lines: [[[x,y],...], ...] }
// 返回: { ok, ready, created, failed, save }
const a = __CLI__.args || {};
const out = { ok: false, created: 0, failed: 0 };

// ---- 激活图页（新会话内的第一次激活）----
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
let ready = false;
for (let i = 0; i < 6; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (ready) break;
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-bf-r-' + i, 2000, r));
}
out.ready = ready;
if (!ready) throw new Error('补写失败：图页 120s 未 ready');

// ---- 批量 create（节流 0.6s——连续快调会被拒）----
// v18h：折线**拆段写入**（每段独立 2 点线）——3 点折线的拐点疑似让网表
// 断连（J1 左排 4 脚 $1N 实测：2 点线的 A5/B5/U1 脚全对，3 点折线全错）。
// 拆段后每条 2 点线端点=引脚/杆端坐标，几何接触直接连通。
const FLAT_LINES = [];
for (let k = 0; k < (a.lines || []).length; k++) {
  const entry = a.lines[k];
  const l = entry.line || entry;
  const net2 = (entry && entry.__net) || null;
  if (Array.isArray(l) && l.length >= 2 && Array.isArray(l[0])) {
    for (let i = 0; i + 1 < l.length; i++) {
      FLAT_LINES.push({ seg: [Math.round(l[i][0]), Math.round(l[i][1]),
                              Math.round(l[i+1][0]), Math.round(l[i+1][1])], __net: net2 });
    }
  } else {
    // 裸折线兜底
    FLAT_LINES.push({ seg: l, __net: net2 });
  }
}
for (let k = 0; k < FLAT_LINES.length; k++) {
  const seg = FLAT_LINES[k].seg;
  const entry = { __net: FLAT_LINES[k].__net };
  let okFlag = false;
  for (let attempt = 0; attempt < 2 && !okFlag; attempt++) {
    try {
      // v18d：create 带 net（网表染色——不依赖符号锚点并组；实测 create 净名
      // 不渲染额外文字（图面文字来自符号本体））
      const r = await eda.sch_PrimitiveWire.create([seg], (entry && entry.__net) || null);
      okFlag = !!(r && r.getState_PrimitiveId());
    } catch (e) { okFlag = false; }
    if (!okFlag && attempt === 0) {
      await new Promise(r2 => eda.sys_Timer.setTimeoutTimer('w2b-bf-' + k, 3000, r2));
    }
  }
  if (okFlag) out.created++; else out.failed++;
  if (k % 10 !== 9) {
    await new Promise(r3 => eda.sys_Timer.setTimeoutTimer('w2b-bf-t-' + k + '-' + Math.random(), 600, r3));
  }
}

// （匿名组改名段已挪到 save 之后——$1N 网名是 save 合并时才生成的，
//  save 前查组看不到匿名网，v18f nets_fixed=0 的根因）

// ---- save + 一致性 ----
try { out.save = await eda.sch_Document.save(); } catch (e) { out.saveError = String(e).slice(0, 100); }
if (out.save === undefined) out.save = true;
try {
  out.consistent = (await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 })).ok;
} catch (e) { /* 非 fatal */ }

// ---- 匿名组改网名（v18g：save 之后执行——$1N 匿名网名是 save 合并生成，
//      save 前查组 net 是原始值，startsWith('$1N') 全部跳过 = v18f 根因）----
try {
  const REGION2 = { minX: -200, minY: -200, maxX: 13000, maxY: 13000 };
  const ID2 = { projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName };
  const r2 = await eda.sch_Document.getElementsInRegion({ ...ID2, region: REGION2, types: ['Wire'] });
  const wires2 = (r2 && r2.ok && Array.isArray(r2.value)) ? r2.value : [];
  // 建「折线线段坐标 → net」映射：补写线（带 net）的每段 [x1,y1,x2,y2]
  const segNet = {};
  for (const entry2 of (a.lines || [])) {
    const l2 = entry2.line || entry2;
    const net2 = (entry2 && entry2.__net) || null;
    if (!net2) continue;
    for (let i = 0; i + 1 < l2.length; i++) {
      const p1 = l2[i], p2 = l2[i + 1];
      const key = [Math.round(p1[0]), Math.round(p1[1]), Math.round(p2[0]), Math.round(p2[1])].join(',');
      segNet[key] = net2;
    }
  }
  let fixed = 0;
  // 组的 line 兼容两种格式：点对 [[x,y],[x,y],...] 或扁平 [x1,y1,x2,y2,...]
  function* segments(line) {
    if (!Array.isArray(line) || line.length < 2) return;
    if (Array.isArray(line[0])) {
      // 点对格式
      for (let i = 0; i + 1 < line.length; i++) {
        const p1 = line[i], p2 = line[i + 1];
        yield [Math.round(p1[0]), Math.round(p1[1]), Math.round(p2[0]), Math.round(p2[1])];
      }
    } else {
      // 扁平格式
      for (let i = 0; i + 3 < line.length; i += 4) {
        yield [Math.round(line[i]), Math.round(line[i+1]), Math.round(line[i+2]), Math.round(line[i+3])];
      }
    }
  }
  for (const w2 of wires2) {
    const netNow = String(w2.net || '');
    if (!netNow.startsWith('$1N')) continue;
    let target = null;
    for (const seg of segments(w2.line || [])) {
      const key = seg.join(',');
      const keyRev = [seg[2], seg[3], seg[0], seg[1]].join(',');
      if (segNet[key]) { target = segNet[key]; break; }
      if (segNet[keyRev]) { target = segNet[keyRev]; break; }
    }
    if (target) {
      try {
        const ent = await eda.sch_PrimitiveWire.get(w2.primitiveId);
        if (ent) {
          await ent.setState_Net(target);
          fixed++;
        }
      } catch (e) { /* 单组失败继续 */ }
    }
  }
  out.netsFixed = fixed;
} catch (e) { out.netFixErr = String(e && e.message || e).slice(0, 100); }

// ---- 改名后再 save（把 setState_Net 落盘）----
try { out.save2 = await eda.sch_Document.save(); } catch (e) { out.save2Error = String(e).slice(0, 100); }
if (out.save2 === undefined) out.save2 = true;


out.ok = out.failed === 0 && out.save !== false;
return out;
