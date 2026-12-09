// 诊断 ATTRMATCHCODE：对比报错器件与正常器件的源数据属性
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const out = { components: {}, errors: [] };
for (const [ref, id] of Object.entries(a.ids || {})) {
  try {
    const r = await eda.sch_SourcePrimitiveComponent.get({
      projectId: P, schematicName: S, pageName: PG, primitiveId: id,
    });
    out.components[ref] = JSON.stringify(r).slice(0, 1200);
  } catch (e) { out.errors.push(ref + ': ' + String(e && e.message || e).slice(0, 160)); }
}
// 顺带读当前 DRC 详细项
try { out.drc = JSON.stringify(await eda.sch_Drc.check(true, false, true)).slice(0, 1600); }
catch (e) { out.errors.push('drc: ' + String(e && e.message || e).slice(0, 150)); }
return out;
