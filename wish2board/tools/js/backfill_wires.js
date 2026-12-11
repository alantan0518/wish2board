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
for (let k = 0; k < (a.lines || []).length; k++) {
  const l = a.lines[k];
  const seg = [];
  for (let pi = 0; pi < l.length; pi++) {
    const p = l[pi];
    if (!Array.isArray(p) || p.length < 2) { out.failed++; continue; }
    // 12-11 终案：+1mil 偏移避开 Source 线（create 与已有 Source 同坐标互斥；
    // Source 线承载网表连接**不能删**。1mil 视觉重合、电气由 Source 层保证）
    seg.push(Math.round(Number(p[0])) + 1, Math.round(Number(p[1])) + 1);
  }
  if (seg.length < 4) { out.failed++; continue; }
  let okFlag = false;
  for (let attempt = 0; attempt < 2 && !okFlag; attempt++) {
    try {
      const r = await eda.sch_PrimitiveWire.create([seg]);   // 双层：[seg]=[x1,y1,...]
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

// ---- save + 一致性 ----
try { out.save = await eda.sch_Document.save(); } catch (e) { out.saveError = String(e).slice(0, 100); }
if (out.save === undefined) out.save = true;
try {
  out.consistent = (await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 })).ok;
} catch (e) { /* 非 fatal */ }

out.ok = out.failed === 0 && out.save !== false;
return out;
