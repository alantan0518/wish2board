// 枚举原理图侧与「网络端口 / 网络符号 / 网络标签」相关的 API 方法名
const out = { ns: {}, errors: [] };
for (const k of ['sch_PrimitiveComponent', 'sch_SourcePrimitiveComponent',
                 'sch_PrimitiveAttribute', 'sch_SourcePrimitiveAttribute',
                 'sch_Document', 'sch_SourcePrimitiveWire']) {
  const o = eda[k];
  if (!o) { out.ns[k] = null; continue; }
  let names = [], p = o;
  for (let i = 0; i < 3 && p; i++) {
    try { names = names.concat(Object.getOwnPropertyNames(p)); } catch (e) {}
    p = Object.getPrototypeOf(p);
  }
  out.ns[k] = [...new Set(names)].filter(n => /net|port|flag|label|wire/i.test(n)).slice(0, 60);
}
return out;
