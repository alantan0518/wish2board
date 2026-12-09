// probe-wire-format.js —— 决定性实验：add 的 line 格式 + 异步生效后导线是否真落图
// 干净工程 W2B-WireProbe-1209，四种格式各画一根线（互不重叠），等待后回读
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const out = { adds: [], afterWait: {}, afterSave: {}, save: null, errors: [] };
const W = eda.sch_SourcePrimitiveWire;

const cases = [
  ['flat2',    [100, 100, 300, 100],                          'NET_FLAT'],
  ['nested2',  [[100, 200], [300, 200]],                      'NET_NEST'],
  ['flatL',    [100, 300, 200, 300, 200, 400, 300, 400],      'NET_FLATL'],
  ['nestedL',  [[100, 500], [200, 500], [200, 600], [300, 600]], 'NET_NESTL'],
];
for (const [tag, line, net] of cases) {
  try {
    const r = await W.add({ projectId: P, schematicName: S, pageName: PG, line, net });
    out.adds.push({ tag, r: JSON.stringify(r).slice(0, 400) });
  } catch (e) {
    out.adds.push({ tag, err: String(e && e.message || e).slice(0, 200) });
  }
}

const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-p-' + Math.random(), ms, r));
async function snap(tag) {
  const o = { wires: {}, region: {} };
  for (const n of [undefined, 'NET_FLAT', 'NET_NEST', 'NET_FLATL', 'NET_NESTL']) {
    try {
      const g = await eda.sch_PrimitiveWire.getAll(n);
      o.wires[String(n)] = { len: JSON.stringify(g).length, head: JSON.stringify(g).slice(0, 500) };
    } catch (e) { o.wires[String(n)] = { err: String(e && e.message || e).slice(0, 120) }; }
  }
  try {
    const r = await eda.sch_Document.getElementsInRegion({
      schematicName: S, pageName: PG,
      region: { minX: -500, minY: -500, maxX: 2000, maxY: 1500 },
    });
    const list = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
    const stats = {};
    for (const e of list) {
      const t = String((e && (e.type || e.primitiveType)) || '?');
      stats[t] = (stats[t] || 0) + 1;
    }
    o.region = { total: list.length, stats, sample: JSON.stringify(list.slice(0, 8)).slice(0, 1000) };
  } catch (e) { o.region = { err: String(e && e.message || e).slice(0, 150) }; }
  out[tag] = o;
}

await sleep(2000);
await snap('afterWait');
try {
  const sr = await eda.sch_Document.save({ projectId: P, schematicName: S, pageName: PG });
  out.save = JSON.stringify(sr).slice(0, 300);
} catch (e) { out.save = 'ERR ' + String(e && e.message || e).slice(0, 180); }
await sleep(1500);
await snap('afterSave');
return out;
