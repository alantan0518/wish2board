// easyeda-cli Skill 练习 · 阶段 6：顶层/底层 GND 铺铜 + 重建覆铜区域
// 本机 4.1.128 实测存在 pcb_PrimitivePour.create / rebuildAllCopperRegions（doc api 发现）。
// 注意：teardrop 泪滴在本机 doc api 中 0 命中 —— 客户端不提供该能力，如实不造。
// args: { rect:{X,Y,W,H} }  单位 mil，R 模式 (X,Y) 为左上角
const a = __CLI__.args;
const INSET = 8;
const X = a.rect.X + INSET;
const Y = a.rect.Y - INSET;
const W = a.rect.W - 2 * INSET;
const H = a.rect.H - 2 * INSET;
const out = { rectUsed: { X, Y, W, H }, layers: [], errors: [] };

let poly;
try {
  poly = eda.pcb_MathPolygon.createPolygon(['R', X, Y, W, H, 0, 0]);
} catch (e) { out.errors.push('createPolygon: ' + String(e && e.message || e).slice(0, 200)); }
out.polygon = !!poly;
if (!poly) return out;

// 1=顶层铜 / 2=底层铜（与 auto_route.js 中走线层判定一致）
for (const layer of [1, 2]) {
  try {
    // 只传 3 个必需参数；可选参数传 undefined 会 PARAM_INVALID（实测教训）
    const r = await eda.pcb_PrimitivePour.create('GND', layer, poly);
    let pid = null;
    try { pid = r && r.getState_PrimitiveId ? await r.getState_PrimitiveId() : null; } catch (e) { /* 取不到不影响 */ }
    out.layers.push({ layer, ok: !!r, primitiveId: pid });
  } catch (e) {
    out.layers.push({ layer, ok: false, error: String(e && e.message || e).slice(0, 220) });
  }
}

// 考试要求：加泪滴后需重建铺铜，否则 DRC 报错。本机无泪滴 API，
// 但铺铜本身也必须 rebuild 才会生成实际铜皮（create 只建边框）。
try {
  const rebuilt = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  out.rebuilt = Array.isArray(rebuilt) ? rebuilt.length : String(rebuilt);
} catch (e) { out.errors.push('rebuild: ' + String(e && e.message || e).slice(0, 220)); }

try { await eda.pcb_Document.save(); out.saved = true; }
catch (e) { out.errors.push('save: ' + String(e && e.message || e).slice(0, 200)); }

try {
  const all = await eda.pcb_PrimitivePour.getAll();
  out.pourBorders = Array.isArray(all) ? all.length : String(all);
} catch (e) { out.errors.push('getAll: ' + String(e && e.message || e).slice(0, 200)); }
return out;
