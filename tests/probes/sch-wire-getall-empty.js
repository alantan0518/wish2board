// probe-sch-wires.js —— 读画布真实导线 + 全器件引脚坐标，判断电气连接是否真的成立
// args: { projectUuid, schematicName, pageName, components: [{d,id,x,y}] }
const a = __CLI__.args;
const P = a.projectUuid, S = a.schematicName || 'Schematic1', PG = a.pageName || 'P1';
const out = { wireTries: [], pinCount: 0, pinPoints: [], errors: [] };
const W = eda.sch_PrimitiveWire;

const tries = [
  ['getAll()', () => W.getAll()],
  ['getAll(P,S,PG)', () => W.getAll(P, S, PG)],
  ['getAll({ctx})', () => W.getAll({ projectId: P, schematicName: S, pageName: PG })],
  ['getAllPrimitiveId()', () => W.getAllPrimitiveId()],
];
for (const [tag, fn] of tries) {
  try {
    const r = await fn();
    const txt = JSON.stringify(r);
    out.wireTries.push({ tag, len: (txt || '').length, head: (txt || '').slice(0, 2200) });
  } catch (e) {
    out.wireTries.push({ tag, err: String(e && e.message || e).slice(0, 200) });
  }
}

// 全器件引脚绝对坐标
for (const c of a.components || []) {
  try {
    const g = await eda.sch_SourcePin.getGeometry({
      projectId: P, schematicName: S, pageName: PG, primitiveId: c.id,
    });
    const pins = (g && g.value) ? g.value : (g || []);
    for (const p of pins) {
      out.pinPoints.push({ ref: c.d, num: p.pinNumber, name: p.pinName, x: p.x, y: p.y });
    }
  } catch (e) {
    out.errors.push(c.d + ': ' + String(e && e.message || e).slice(0, 160));
  }
}
out.pinCount = out.pinPoints.length;
return out;
