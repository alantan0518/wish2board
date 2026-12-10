// easyeda-cli Skill 练习 · 阶段 3：读全部已放器件的引脚几何
// args: { projectUuid, schematicName, pageName, placed:[{ref,primitiveId}] }
const a = __CLI__.args;
const out = [];
for (const p of a.placed) {
  let res;
  try {
    res = await eda.sch_SourcePin.getGeometry({
      projectId: a.projectUuid, schematicName: a.schematicName,
      pageName: a.pageName, primitiveId: p.primitiveId,
    });
  } catch (e) {
    out.push({ ref: p.ref, primitiveId: p.primitiveId, pins: [], error: String(e && e.message || e).slice(0, 200) });
    continue;
  }
  if (!res || res.ok !== true) {
    out.push({ ref: p.ref, primitiveId: p.primitiveId, pins: [], error: JSON.stringify(res && res.error || res).slice(0, 200) });
    continue;
  }
  const pins = Array.isArray(res.value) ? res.value : (res.value && res.value.pins) || [];
  out.push({
    ref: p.ref, primitiveId: p.primitiveId,
    pins: pins.map(q => ({
      pinId: q.pinId || q.id || q.pinUuid,
      pinNumber: String(q.pinNumber ?? q.number ?? q.pinNum ?? ''),
      pinName: String(q.pinName ?? q.name ?? ''),
      x: q.x, y: q.y, side: String(q.side || q.pinSide || ''),
    })),
  });
}
return { items: out };
