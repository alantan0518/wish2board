// eda.verify_schematic —— 写后独立通道回读（防「ok:true ≠ 业务成功」）
// ① 导线数 ② 区域图元类型统计 ③ 原理图 DRC 结构化结果
const a = __CLI__.args;
const out = { errors: [] };
const region = a.region || { minX: -500, minY: -500, maxX: 2000, maxY: 1500 };
try {
  const g = await eda.sch_PrimitiveWire.getAll();
  const l = Array.isArray(g) ? g : [];
  out.wireCount = l.length;
  out.wireNets = l.map(w => w.net);
} catch (e) { out.errors.push('getAll: ' + String(e && e.message || e).slice(0, 160)); }
try {
  const r = await eda.sch_Document.getElementsInRegion({
    schematicName: a.schematicName,
    pageName: a.pageName,
    region: region,
  });
  const l = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
  const stats = {};
  for (const e of l) { const t = String((e && e.type) || '?'); stats[t] = (stats[t] || 0) + 1; }
  out.region = { total: l.length, stats, wireCount: stats.Wire || 0 };
} catch (e) { out.errors.push('region: ' + String(e && e.message || e).slice(0, 160)); }
try {
  const d = await eda.sch_Drc.check(true, false, true);
  const l = Array.isArray(d) ? d : [];
  const counts = {};
  for (const e of l) {
    const k = String(e.type || '?') + ':' + String(e.rule || '?');
    counts[k] = (counts[k] || 0) + 1;
  }
  out.drc = { passed: l.length === 0, total: l.length, counts,
              fatal: l.filter(e => e.type === 'fatalError').length,
              errors: l.slice(0, 40) };
} catch (e) { out.errors.push('drc: ' + String(e && e.message || e).slice(0, 160)); }
return out;
