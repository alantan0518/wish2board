// diagnose-sch-render.js —— 诊断当前 GUI 会话里原理图到底有哪些图元
const a = __CLI__.args || {};
const out = {};
try { out.doc = await eda.dmt_SelectControl.getCurrentDocumentInfo(); }
catch (e) { out.docError = String(e); }

const region = { minX: -100000, minY: -100000, maxX: 100000, maxY: 100000 };
try {
  const r = await eda.sch_Document.getElementsInRegion({
    schematicName: a.schematicName || 'Schematic1',
    pageName: a.pageName || 'P1',
    region: region,
  });
  const l = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
  const stats = {};
  for (const e of l) { const t = String((e && e.type) || '?'); stats[t] = (stats[t] || 0) + 1; }
  out.region = { total: l.length, stats };
  out.wireSamples = l.filter(e => String(e.type) === 'Wire').slice(0, 6)
    .map(e => JSON.stringify(e).slice(0, 320));
  out.compSamples = l.filter(e => String(e.type) === 'Component').slice(0, 12)
    .map(e => JSON.stringify(e).slice(0, 320));
} catch (e) { out.regionError = String(e); }

try {
  const g = await eda.sch_PrimitiveWire.getAll();
  const l = Array.isArray(g) ? g : [];
  out.wireGetAll = l.length;
  out.wireGetAllSamples = l.slice(0, 5).map(w => JSON.stringify(w).slice(0, 400));
} catch (e) { out.wireGetAllError = String(e); }

try {
  const c = await eda.sch_PrimitiveComponent.getAll();
  const l = Array.isArray(c) ? c : [];
  out.compGetAll = l.length;
  out.compGetAllSamples = l.slice(0, 12).map(x => JSON.stringify(x).slice(0, 320));
} catch (e) { out.compGetAllError = String(e); }
return out;
