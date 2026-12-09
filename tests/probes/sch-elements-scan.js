const a = __CLI__.args;
const out = { projectInfo: null, wireGets: [], region: null, errors: [] };
// 1. 拿当前工程信息（找 pageId）
let pageId = null;
try {
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  out.projectInfo = JSON.stringify(info).slice(0, 1200);
  const s = JSON.stringify(info);
  const m = s.match(/"(?:pageUuid|pageId|uuid)"\s*:\s*"([^"]+)"/g);
  out.uuidHits = (m || []).slice(0, 12);
} catch (e) { out.errors.push('info: ' + String(e && e.message || e).slice(0,150)); }

// 2. 用多种上下文读导线
const W = eda.sch_PrimitiveWire;
const ctxs = [
  ['pageName', { schematicName: 'Schematic1', pageName: 'P1' }],
  ['withProject', { projectId: a.projectUuid, schematicName: 'Schematic1', pageName: 'P1' }],
];
for (const [tag, ctx] of ctxs) {
  for (const [m, fn] of [['getAll', () => W.getAll(ctx)], ['getAllPrimitiveId', () => W.getAllPrimitiveId(ctx)]]) {
    try { const r = await fn(); out.wireGets.push({ tag: tag+'/'+m, val: JSON.stringify(r).slice(0, 300) }); }
    catch (e) { out.wireGets.push({ tag: tag+'/'+m, err: String(e && e.message || e).slice(0,140) }); }
  }
}

// 3. 区域扫描（带 pageId 若可得，否则带 name）
const D = eda.sch_Document;
const region = { minX: -500, minY: -500, maxX: 3000, maxY: 1800 };
for (const [tag, arg] of [
  ['ctxNames', { schematicName: 'Schematic1', pageName: 'P1', region }],
  ['projectId', { projectId: a.projectUuid, region }],
]) {
  try { const r = await D.getElementsInRegion(arg); out.region = { tag, val: JSON.stringify(r).slice(0, 1200) }; if (r && r.ok !== false) break; }
  catch (e) { out.errors.push('region '+tag+': '+String(e && e.message || e).slice(0,140)); }
}
return out;
