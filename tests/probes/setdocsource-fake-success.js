// 决定性实验 #2：setDocumentSource 注入板框 → save() → 关闭并重开文档 → 验证是否生效
// 上一轮结论：setDocumentSource 返回 "true"，但 boardLine 仍 null、lineCount 仍 0
// 假设：源码只写入文件存储，画布内存模型未重载 → 需要 save + reopen
const out = { steps: [] };
const push = (step, obj) => out.steps.push(Object.assign({ step }, obj));

// ---------- 0. 前置状态 ----------
try {
  const all0 = await eda.pcb_PrimitiveLine.getAll();
  const arr0 = Array.isArray(all0) ? all0 : (all0 && all0.items) || [];
  push('before', { lineCount: arr0.length });
} catch (e) { push('before', { err: String(e.message).slice(0, 120) }); }

// ---------- 1. 读源码 ----------
let src;
try {
  src = await eda.sys_FileManager.getDocumentSource();
  push('getDocumentSource', { ok: true, srcLen: src.length });
} catch (e) {
  push('getDocumentSource', { ok: false, err: String(e.message).slice(0, 200) });
  return out;
}

// 幂等：若已注入过（含 b0a4d 前缀 id），先剔除旧注入记录，避免重复堆叠
const injected = rec => /"id":"b0a4d/.test(rec);
const recs0 = src.split('|\n');
const kept = recs0.filter(r => !injected(r));
push('dedupe', { total: recs0.length, kept: kept.length, removed: recs0.length - kept.length });

// ---------- 2. 计算 ticket 上限 ----------
let maxTicket = 0;
for (const rec of kept) {
  const m = rec.match(/"ticket":(\d+)/);
  if (m) maxTicket = Math.max(maxTicket, parseInt(m[1], 10));
}
push('ticket', { maxTicket });

// ---------- 3. 构造 4 条 layerId=11 LINE（矩形闭合，单位 mil） ----------
const X0 = 350, Y0 = -650, X1 = 1350, Y1 = -50, W = 10;
const segs = [[X0, Y0, X1, Y0], [X1, Y0, X1, Y1], [X1, Y1, X0, Y1], [X0, Y1, X0, Y0]];
const newRecs = segs.map(([sx, sy, ex, ey], i) => {
  const id = ('b0a4d0000000000' + i).slice(-16);
  const t = maxTicket + 1 + i;
  return '{"type":"LINE","ticket":' + t + ',"id":"' + id + '"}||' +
    JSON.stringify({
      partitionId: '', groupId: 0, netName: '', layerId: 11,
      startX: sx, startY: sy, endX: ex, endY: ey, width: W, locked: false, zIndex: -1
    });
});
const newSrc = kept.join('|\n').trimEnd() + '|\n' + newRecs.join('|\n') + '|\n';
push('build', { newSrcLen: newSrc.length, firstRec: newRecs[0].slice(0, 220) });

// ---------- 4. 写回 ----------
try {
  const r = await eda.sys_FileManager.setDocumentSource(newSrc);
  push('setDocumentSource', { ok: true, r: JSON.stringify(r).slice(0, 150) });
} catch (e) {
  push('setDocumentSource', { ok: false, err: String(e.message).slice(0, 200) });
  return out;
}

// ---------- 5. 保存文档 ----------
for (const fnName of ['save', 'saveAs', 'flush']) {
  try {
    if (typeof eda.pcb_Document[fnName] !== 'function') { push('save:' + fnName, { skip: 'not a function' }); continue; }
    const r = await eda.pcb_Document[fnName]();
    push('save:' + fnName, { ok: true, r: JSON.stringify(r).slice(0, 150) });
    if (fnName === 'save') break;
  } catch (e) {
    push('save:' + fnName, { ok: false, err: String(e.message).slice(0, 200) });
  }
}
await new Promise(r => setTimeout(r, 1500));

// ---------- 6. 保存后、重开前先验一次 ----------
try {
  const all1 = await eda.pcb_PrimitiveLine.getAll();
  const arr1 = Array.isArray(all1) ? all1 : (all1 && all1.items) || [];
  push('afterSave', { lineCount: arr1.length, layer11: arr1.filter(l => l.layer === 11).length });
} catch (e) { push('afterSave', { err: String(e.message).slice(0, 120) }); }

// 再读源码，确认写回是否落盘（读回来的 src 是否含注入记录）
try {
  const src2 = await eda.sys_FileManager.getDocumentSource();
  const has = /"id":"b0a4d/.test(src2);
  push('rereadSource', { srcLen: src2.length, injectedPersisted: has });
} catch (e) { push('rereadSource', { err: String(e.message).slice(0, 150) }); }

// ---------- 7. 关闭并重开文档 ----------
try {
  const uuid = args && args.pcbUuid;
  push('reopenArgs', { pcbUuid: uuid || null });
  if (uuid) {
    // 尝试找关闭文档的方法
    const closeCands = ['closeDocument', 'close', 'closeActiveDocument'];
    for (const c of closeCands) {
      if (typeof eda.dmt_EditorControl[c] === 'function') { push('closeCand', { name: c, found: true }); }
    }
    if (typeof eda.dmt_EditorControl.closeDocument === 'function') {
      try {
        const cr = await eda.dmt_EditorControl.closeDocument(uuid);
        push('closeDocument', { ok: true, r: JSON.stringify(cr).slice(0, 120) });
      } catch (e) { push('closeDocument', { ok: false, err: String(e.message).slice(0, 150) }); }
      await new Promise(r => setTimeout(r, 1200));
    }
    const tabId = await eda.dmt_EditorControl.openDocument(uuid);
    push('openDocument', { tabId: tabId || null });
    if (tabId) {
      let ready = false;
      for (let i = 0; i < 3 && !ready; i++) {
        ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000) === true;
        if (!ready) await new Promise(r => setTimeout(r, 1000));
      }
      push('waitForDocumentReady', { ready });
    }
    await new Promise(r => setTimeout(r, 1500));
  }
} catch (e) { push('reopen', { ok: false, err: String(e.message).slice(0, 200) }); }

// ---------- 8. 重开后验证 ----------
try {
  const all2 = await eda.pcb_PrimitiveLine.getAll();
  const arr2 = Array.isArray(all2) ? all2 : (all2 && all2.items) || [];
  push('afterReopen', {
    lineCount: arr2.length,
    layer11Lines: arr2.filter(l => l.layer === 11)
      .map(l => ({ id: l.primitiveId, sx: l.startX, sy: l.startY, ex: l.endX, ey: l.endY, w: l.width }))
  });
} catch (e) { push('afterReopen', { err: String(e.message).slice(0, 150) }); }

try {
  const bl = await eda.pcb_Primitive.getPrimitiveBoardLine();
  push('boardLine', { value: bl ? JSON.stringify(bl).slice(0, 500) : null });
} catch (e) { push('boardLine', { err: String(e.message).slice(0, 150) }); }

// ---------- 9. 布线引擎是否接受 ----------
try {
  const sr = await eda.pcb_Document.startAutoRouting();
  push('startAutoRouting', { value: JSON.stringify(sr).slice(0, 250) });
} catch (e) { push('startAutoRouting', { err: String(e.message).slice(0, 200) }); }

return out;
