// 规范化器件 Name 属性：把非公式的 Name 统一为 ={Value}
// 目的：消除库器件自带的 ATTRMATCHCODE 属性匹配码警告（非电气问题）
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const ids = a.ids || [];
const out = { checked: [], fixed: [], errors: [] };
const FORBID = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
                'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];
for (const id of ids) {
  try {
    const g = await eda.sch_SourcePrimitiveComponent.get({
      projectId: P, schematicName: S, pageName: PG, primitiveId: id,
    });
    const props = (g && g.value && g.value.properties) || {};
    out.checked.push({ id: id.slice(0, 10), name: props['Name'], value: props['Value'] });
    if (props['Name'] === '={Value}') continue;
    const clean = {};
    for (const [k, v] of Object.entries(props)) {
      if (FORBID.includes(k)) continue;
      clean[k] = v;
    }
    clean['Name'] = '={Value}';
    if (!clean['Value']) clean['Value'] = clean['Manufacturer Part'] || clean['3D Model Title'] || 'Part';
    const r = await eda.sch_SourcePrimitiveComponent.update({
      projectId: P, schematicName: S, pageName: PG, primitiveId: id, properties: clean,
    });
    out.fixed.push({ id: id.slice(0, 10), ok: !!(r && r.ok) });
  } catch (e) { out.errors.push(id.slice(0, 10) + ': ' + String(e && e.message || e).slice(0, 160)); }
}
return out;
