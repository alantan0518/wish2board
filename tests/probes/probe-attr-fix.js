// 尝试修 ATTRMATCHCODE：按多种策略改器件 Name/Value 属性，逐一看 DRC
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const ids = a.ids || [];
const out = { strategies: {}, errors: [] };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-am-' + Math.random(), ms, r));
const drc = async () => { try { return JSON.stringify(await eda.sch_Drc.check(true, false, true)).slice(0, 900); } catch (e) { return 'ERR ' + String(e && e.message || e).slice(0, 160); } };
const FORBID = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
                'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];

// 先缓存每个器件的原始属性
const orig = {};
for (const id of ids) {
  try {
    const g = await eda.sch_SourcePrimitiveComponent.get({ projectId: P, schematicName: S, pageName: PG, primitiveId: id });
    orig[id] = (g && g.value && g.value.properties) || {};
  } catch (e) { out.errors.push('get ' + id + ': ' + String(e && e.message || e).slice(0, 140)); }
}
out.baseline = { drc: await drc(), props: JSON.stringify(orig).slice(0, 800) };

const strategies = [
  ['name_formula_value', (p) => { p['Name'] = '={Value}'; if (!p['Value']) p['Value'] = 'Conn_2P'; }],
  ['drop_name', (p) => { delete p['Name']; }],
  ['name_formula_supplier', (p) => { p['Name'] = '={Supplier Part}'; }],
  ['name_plain', (p) => { p['Name'] = 'Part'; }],
];
for (const [label, transform] of strategies) {
  const rec = { updates: [], drc: null };
  for (const id of ids) {
    try {
      const props = {};
      for (const [k, v] of Object.entries(orig[id] || {})) {
        if (FORBID.includes(k)) continue;
        props[k] = v;
      }
      transform(props);
      const r = await eda.sch_SourcePrimitiveComponent.update({
        projectId: P, schematicName: S, pageName: PG, primitiveId: id, properties: props,
      });
      rec.updates.push(id.slice(0, 8) + ':' + JSON.stringify(r).slice(0, 90));
    } catch (e) { rec.updates.push(id.slice(0, 8) + ':ERR ' + String(e && e.message || e).slice(0, 120)); }
  }
  await sleep(1600);
  rec.drc = await drc();
  out.strategies[label] = rec;
  if (rec.drc === '[]' || rec.drc === 'true') { out.winner = label; break; }
}
return out;
