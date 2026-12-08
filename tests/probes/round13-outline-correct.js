// Round 13（真·决定性）：mil 单位 + R模式Y=顶边(maxY) 画板框
// 真相：① createPolygon 传 mil（与元件 getState_X/getPrimitivesBBox 一致），引擎内部自动 ×100
//       ② R 模式 (x,y) 是左上角：x=minX, y=maxY，矩形向右向下延伸 h
//       证据：pin center 54097 = 540.97mil 落在元件区；前两次失败分别因 Y语义反 / 单位多乘100
const out = { steps: [] };
const push = (step, obj) => out.steps.push(Object.assign({ step }, obj));

// ---------- 0. 清理旧板框 + 游离测试线 ----------
try {
  const all = await eda.pcb_PrimitivePolyline.getAll();
  const arr = Array.isArray(all) ? all : (all && all.items) || [];
  for (const p of arr) if (p.layer === 11 && p.primitiveId) {
    await eda.pcb_PrimitivePolyline.delete([p.primitiveId]);
    push('delOldOutline', { id: p.primitiveId });
  }
} catch (e) { push('delOldOutline', { err: String(e.message).slice(0, 120) }); }
try {
  const all = await eda.pcb_PrimitiveLine.getAll();
  const arr = Array.isArray(all) ? all : (all && all.items) || [];
  for (const l of arr) if (l.primitiveId) {
    await eda.pcb_PrimitiveLine.delete([l.primitiveId]);
    push('delStrayLine', { id: l.primitiveId, layer: l.layer });
  }
} catch (e) { push('delStrayLine', { err: String(e.message).slice(0, 120) }); }

// ---------- 1. 量元件 bbox（mil） ----------
let bbox = null;
try {
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  const carr = Array.isArray(comps) ? comps : (comps && comps.items) || [];
  const ids = carr.map(c => c.primitiveId).filter(Boolean);
  bbox = await eda.pcb_Primitive.getPrimitivesBBox(ids);
  push('compBBox', { bbox: JSON.stringify(bbox) });
} catch (e) { push('compBBox', { err: String(e.message).slice(0, 150) }); }
if (!bbox || !Number.isFinite(bbox.minX)) { push('ABORT', { reason: 'no bbox' }); return out; }

// ---------- 2. 计算板框（单位 = mil，与 compBBox/getPrimitivesBBox 一致；切勿 ×100） ----------
// R模式语义铁证（Round11读回）：(x,y)=左上角(minX,maxY)，向右W、向下H延伸
// 失败复盘：Round10 把minY当顶边(元件y为负在origin上方)→板框下沉；Round11 误×100→板框跑到50倍远
const M = 50; // 外扩 50 mil
const X = Math.round(bbox.minX - M);
const Y = Math.round(bbox.maxY + M);          // 顶边 = maxY + margin
const W = Math.round(bbox.maxX - bbox.minX + 2 * M);
const H = Math.round(bbox.maxY - bbox.minY + 2 * M);
push('outlineRect', { X, Y, W, H, unit: 'mil', xRange: [X, X + W], yRange: [Y - H, Y] });

// ---------- 3. createPolygon + Polyline.create(layer 11) ----------
let pid = null;
try {
  const poly = eda.pcb_MathPolygon.createPolygon(['R', X, Y, W, H, 0, 0]);
  if (!poly) throw new Error('createPolygon undefined');
  push('polySource', { src: JSON.stringify(poly.getSource()) });
  const pl = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false);
  if (!pl) throw new Error('polyline.create undefined');
  pid = await pl.getState_PrimitiveId();
  push('createOutline', { ok: true, pid, layer: await pl.getState_Layer() });
} catch (e) { push('createOutline', { ok: false, err: String(e.message).slice(0, 200) }); return out; }

// ---------- 4. 读回板框 bbox 验证（应与元件同量级 mil） ----------
try {
  const ob = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
  push('outlineBBox', { bbox: JSON.stringify(ob) });
} catch (e) { push('outlineBBox', { err: String(e.message).slice(0, 120) }); }

// ---------- 5. save ----------
try { await eda.pcb_Document.save(); push('save', { ok: true }); }
catch (e) { push('save', { err: String(e.message).slice(0, 120) }); }
await new Promise(r => setTimeout(r, 800));

// ---------- 6. 布线 ----------
try {
  const sr = await eda.pcb_Document.startAutoRouting();
  push('startAutoRouting', { value: JSON.stringify(sr).slice(0, 200) });
  out.jobId = sr && sr.jobId;
} catch (e) { push('startAutoRouting', { err: String(e.message).slice(0, 200) }); }

return out;
