// 第二轮：给缺属性的排针补齐 BOM 属性，看 ATTRMATCHCODE 能否清零
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const ids = a.ids || [];
const out = { rounds: {}, errors: [] };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-am2-' + Math.random(), ms, r));
const drc = async () => { try { return JSON.stringify(await eda.sch_Drc.check(true, false, true)).slice(0, 900); } catch (e) { return 'ERR ' + String(e && e.message || e).slice(0, 160); } };
const FORBID = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
                'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];

const variants = [
  ['fill_bom', (p) => {
    p['Name'] = '={Value}';
    if (!p['Value']) p['Value'] = 'Conn_1x2_P2.54';
    if (!p['Manufacturer Part']) p['Manufacturer Part'] = 'HDR-M_2.54_1x2P';
    if (!p['LCSC Part Name']) p['LCSC Part Name'] = '2.54mm 排针 1x2P';
    if (!p['Manufacturer']) p['Manufacturer'] = 'Generic';
    if (!p['Supplier']) p['Supplier'] = 'LCSC';
    if (!p['Description']) p['Description'] = '2.54mm 1x2P 排针';
    if (!p['Type']) p['Type'] = 'Connector';
    p['Add into BOM'] = 'yes'; p['Convert to PCB'] = 'yes';
  }],
  ['fill_plus_jlcpcb', (p) => {
    p['Name'] = '={Value}';
    if (!p['Value']) p['Value'] = 'Conn_1x2_P2.54';
    if (!p['Manufacturer Part']) p['Manufacturer Part'] = 'HDR-M_2.54_1x2P';
    if (!p['LCSC Part Name']) p['LCSC Part Name'] = '2.54mm 排针 1x2P';
    if (!p['Manufacturer']) p['Manufacturer'] = 'Generic';
    if (!p['Supplier']) p['Supplier'] = 'LCSC';
    if (!p['JLCPCB Part Class']) p['JLCPCB Part Class'] = 'Extended Part';
    if (!p['Supplier Footprint']) p['Supplier Footprint'] = '插件';
    if (!p['Datasheet']) p['Datasheet'] = '';
  }],
  ['only_value_name', (p) => {
    p['Name'] = '={Value}';
    p['Value'] = 'Conn_1x2_P2.54';
    p['Manufacturer Part'] = 'HDR-M_2.54_1x2P';
  }],
];
for (const [label, transform] of variants) {
  const rec = { updates: [], drc: null };
  for (const id of ids) {
    try {
      const g = await eda.sch_SourcePrimitiveComponent.get({ projectId: P, schematicName: S, pageName: PG, primitiveId: id });
      const props = {};
      for (const [k, v] of Object.entries((g && g.value && g.value.properties) || {})) {
        if (FORBID.includes(k)) continue;
        props[k] = v;
      }
      transform(props);
      const r = await eda.sch_SourcePrimitiveComponent.update({
        projectId: P, schematicName: S, pageName: PG, primitiveId: id, properties: props,
      });
      rec.updates.push(id.slice(0, 8) + ':' + JSON.stringify(r).slice(0, 80));
    } catch (e) { rec.updates.push(id.slice(0, 8) + ':ERR ' + String(e && e.message || e).slice(0, 120)); }
  }
  await sleep(1700);
  rec.drc = await drc();
  out.rounds[label] = rec;
  if (rec.drc === '[]' || rec.drc === 'true') { out.winner = label; break; }
}
return out;
