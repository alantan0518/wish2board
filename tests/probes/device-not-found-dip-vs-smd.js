// 翻车 #11 探测：为什么实查通过的直插电阻全部 DEVICE_NOT_FOUND？
// 对比直插 vs 贴片候选的库坐标字段，并各自试放一次拿完整错误。
const a = __CLI__.args;
const out = { searches: {}, adds: [] };

async function srch(key) {
  const rs = await eda.lib_Device.search(key, undefined, undefined, undefined, 10, 1);
  return (rs || []).map(r => ({
    name: r.name,
    supplierId: r.supplierId,
    libraryUuid: r.libraryUuid,
    uuid: r.uuid,
    symbolUuid: r.symbolUuid || (r.symbol && r.symbol.uuid),
    symbolLibraryUuid: (r.symbol && r.symbol.libraryUuid) || null,
    footprintName: r.footprintName || (r.footprint && r.footprint.name),
    footprintUuid: r.footprintUuid || (r.footprint && r.footprint.uuid),
    description: (r.description || '').slice(0, 120),
  }));
}

out.searches.dip = await srch('5.1kΩ 直插电阻');
out.searches.smd = await srch('5.1k 0603 电阻');
out.searches.dip2 = await srch('10k 直插电阻');
out.searches.smd2 = await srch('10k 0603 电阻');

for (const [tag, list] of [
  ['dip', out.searches.dip], ['smd', out.searches.smd],
  ['dip2', out.searches.dip2], ['smd2', out.searches.smd2],
]) {
  const c = (list || []).find(x => x.supplierId && !String(x.supplierId).startsWith('C99')) || (list || [])[0];
  if (!c) { out.adds.push({ tag, err: 'no candidate' }); continue; }
  try {
    const res = await eda.sch_SourcePrimitiveComponent.add({
      projectId: a.projectId,
      schematicName: 'Schematic1',
      pageName: 'P1',
      libraryUuid: c.libraryUuid,
      name: c.name,
      x: 2000, y: 2000,
      designator: 'T_' + tag,
    });
    out.adds.push({ tag, id: c.supplierId, name: c.name,
      libraryUuid: c.libraryUuid, symbolUuid: c.symbolUuid,
      footprintName: c.footprintName, res: JSON.stringify(res).slice(0, 500) });
  } catch (e) {
    out.adds.push({ tag, id: c.supplierId, name: c.name,
      libraryUuid: c.libraryUuid, symbolUuid: c.symbolUuid,
      footprintName: c.footprintName, err: String(e).slice(0, 500) });
  }
}
return out;
