// eda.pour —— 主链路铺铜工具（顶层/底层 GND 覆铜 + 重建 + 保存 + 回读自验）
//
// 2026-12-10 实机探测（JLCEDA Pro 4.1.128）：
//   · pcb_PrimitivePour.create(net, layer, polygon) / rebuildAllCopperRegions() 可用
//   · 板框在 layer 11 的 Polyline，polygon.polygon = ['R', X, Y, W, H, rot, fillet]，单位 mil
//   · R 模式 (X,Y) 是【左上角/顶边】，矩形向右延伸 W、向下延伸 H（见 set_board_outline.js）
//   · 覆铜边框 getAll() 返回同步图元对象，net / layer / primitiveId 直接可读
//   · create 只建边框，必须 rebuildAllCopperRegions() 才生成实际铜皮
// 铁律：坐标由代码从板框实读，不靠 LLM 传；每层创建后回读数量与网名，不符即 throw。
//
// args: { net?: 'GND', layers?: [1,2], inset?: 8, rect?: {X,Y,W,H} }
// 返回: { ok, net, layers, rectUsed, replaced, created, rebuilt, pourBorders, badBorders }
const a = __CLI__.args || {};
const NET = a.net || 'GND';
const LAYERS = (Array.isArray(a.layers) && a.layers.length) ? a.layers.map(Number) : [1, 2];
const INSET = Number.isFinite(a.inset) ? Number(a.inset) : 8;
const arr = v => Array.isArray(v) ? v : (v && Array.isArray(v.items) ? v.items : []);

// 1. 板框：优先实读 layer 11 折线（rect 仅作显式覆盖）
let rect = (a.rect && Number.isFinite(a.rect.X) && Number.isFinite(a.rect.W)) ? a.rect : null;
if (!rect) {
  const pls = arr(await eda.pcb_PrimitivePolyline.getAll()).filter(p => p.layer === 11);
  for (const p of pls) {
    const s = p.polygon && p.polygon.polygon;
    if (Array.isArray(s) && s[0] === 'R' && Number(s[3]) > 0 && Number(s[4]) > 0) {
      rect = { X: Number(s[1]), Y: Number(s[2]), W: Number(s[3]), H: Number(s[4]) };
      break;
    }
  }
}
if (!rect || !(rect.W > 0 && rect.H > 0)) {
  throw new Error('未找到有效板框：请先 eda_set_board_outline 画板框，再铺铜');
}

// 2. 幂等：已有覆盖全部目标层、网名一致的覆铜 → 直接复用（不删不建，避免破坏已有铜皮）；
//    否则清掉旧覆铜边框再重建。重复调用不会叠加。
const existing = arr(await eda.pcb_PrimitivePour.getAll());
const reusable = existing.filter(p => (p.net || '') === NET && LAYERS.includes(Number(p.layer)));
const covered = new Set(reusable.map(p => Number(p.layer)));
const allCovered = LAYERS.every(l => covered.has(l));
let replaced = 0;
if (!allCovered) {
  for (const p of existing) {
    if (p.primitiveId) {
      await eda.pcb_PrimitivePour.delete([p.primitiveId]);
      replaced++;
    }
  }
}

// 3. 内缩矩形（避开板框线，单位 mil）
const X = rect.X + INSET;
const Y = rect.Y - INSET;
const W = rect.W - 2 * INSET;
const H = rect.H - 2 * INSET;
if (!(W > 0 && H > 0)) {
  throw new Error('板框内缩后尺寸非正：inset=' + INSET + ' rect=' + JSON.stringify(rect));
}
const poly = eda.pcb_MathPolygon.createPolygon(['R', X, Y, W, H, 0, 0]);
if (!poly) throw new Error('createPolygon 返回 undefined：覆铜多边形格式不合法');

// 4. 逐层创建（只传 3 个必需参数，可选参数传 undefined 会 PARAM_INVALID —— 实测教训）
//    已铺好则跳过，只走后面的 rebuild + save + 回读自验。
const created = [];
if (!allCovered) {
  for (const layer of LAYERS) {
    const r = await eda.pcb_PrimitivePour.create(NET, layer, poly);
    if (!r) throw new Error('第 ' + layer + ' 层覆铜创建失败（create 返回空）');
    let pid = null;
    try { pid = (typeof r.getState_PrimitiveId === 'function') ? await r.getState_PrimitiveId() : (r.primitiveId || null); }
    catch (e) { /* 取不到 ID 不影响，靠 getAll 回读自验 */ }
    created.push({ layer, primitiveId: pid });
  }
}

// 5. 重建覆铜区域（考试要求「加泪滴后必须重建」；本机无泪滴 API，但 create 后也必须重建）
let rebuilt = null;
try {
  const v = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  rebuilt = Array.isArray(v) ? v.length : String(v);
} catch (e) {
  throw new Error('rebuildAllCopperRegions 失败：' + String(e && e.message || e).slice(0, 200));
}

// 6. 保存（DRC 读的是持久化后的铜皮）
await eda.pcb_Document.save();

// 7. 回读自验：数量 ≥ 层数、网名与层号全部匹配
const now = arr(await eda.pcb_PrimitivePour.getAll());
const bad = now.filter(p => (p.net || '') !== NET || !LAYERS.includes(Number(p.layer)));
if (now.length < LAYERS.length) {
  throw new Error('覆铜回读只有 ' + now.length + ' 块，期望至少 ' + LAYERS.length + ' 块');
}
if (bad.length) {
  throw new Error('覆铜回读有 ' + bad.length + ' 块网名/层号不符：' + JSON.stringify(bad.slice(0, 3)));
}

return {
  ok: true, net: NET, layers: LAYERS,
  rectUsed: { X, Y, W, H, unit: 'mil' }, inset: INSET,
  replaced, created, rebuilt,
  reused: allCovered ? reusable.length : 0,
  pourBorders: now.length, badBorders: bad.length,
};
