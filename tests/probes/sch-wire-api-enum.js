// probe-sch-drc.js —— 原理图 DRC「引脚悬空」根因探测
// 目标：对比导线端点坐标 vs 引脚几何坐标，判断 eda_wire 是否形成真实电气连接
// args: { projectUuid, schematicName, pageName, u1PrimitiveId }
const a = __CLI__.args;
const P = a.projectUuid, S = a.schematicName || 'Schematic1', PG = a.pageName || 'P1';
const out = { api: {}, wireCalls: [], pinSample: null, errors: [] };

// 1. 枚举 sch 源数据相关命名空间方法
for (const ns of ['sch_SourcePrimitiveWire', 'sch_SourcePrimitiveComponent', 'sch_SourcePin',
                  'sch_PrimitiveWire', 'sch_Document', 'sch_SourcePrimitiveNetLabel']) {
  const o = eda[ns];
  if (!o) { out.api[ns] = null; continue; }
  const s = new Set();
  let cur = o;
  while (cur && cur !== Object.prototype) {
    for (const k of Object.getOwnPropertyNames(cur)) {
      try { if (typeof o[k] === 'function') s.add(k); } catch (e) {}
    }
    cur = Object.getPrototypeOf(cur);
  }
  out.api[ns] = [...s].sort();
}

// 2. 盲试各种「读所有导线」的调用方式
const W = eda.sch_SourcePrimitiveWire;
const candidates = [
  ['getAll()', () => W.getAll()],
  ['getAll(P,S,PG)', () => W.getAll(P, S, PG)],
  ['getAll({ctx})', () => W.getAll({ projectId: P, schematicName: S, pageName: PG })],
  ['find()', () => W.find()],
  ['getAllWires()', () => W.getAllWires()],
  ['get()', () => W.get()],
];
for (const [tag, fn] of candidates) {
  try {
    const r = await fn();
    const txt = JSON.stringify(r);
    out.wireCalls.push({ tag, len: (txt || '').length, head: (txt || '').slice(0, 900) });
  } catch (e) {
    out.wireCalls.push({ tag, err: String(e && e.message || e).slice(0, 180) });
  }
}

// 3. 读 U1 引脚几何（绝对坐标样本）
try {
  const g = await eda.sch_SourcePin.getGeometry({
    projectId: P, schematicName: S, pageName: PG, primitiveId: a.u1PrimitiveId,
  });
  out.pinSample = g && g.value ? g.value : g;
} catch (e) {
  out.errors.push('getGeometry: ' + String(e && e.message || e));
}

// 4. 读符号几何（找元件图框范围，判断「超出图纸外」）
try {
  const sg = await eda.sch_SourcePrimitiveComponent.getGeometry({
    projectId: P, schematicName: S, pageName: PG, primitiveId: a.u1PrimitiveId,
  });
  out.symbolGeom = sg && sg.value ? sg.value : sg;
} catch (e) {
  out.errors.push('component.getGeometry: ' + String(e && e.message || e).slice(0, 180));
}

return out;
