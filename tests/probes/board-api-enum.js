// 枚举 v2：命名空间是 Proxy，Object.keys 为空 → 改走 prototype 链 + getOwnPropertyNames
const out = {};

function enumMethods(obj) {
  const seen = new Set();
  let cur = obj;
  for (let i = 0; i < 4 && cur; i++) {
    for (const k of Object.getOwnPropertyNames(cur)) {
      try { if (typeof obj[k] === 'function') seen.add(k); } catch (e) { }
    }
    cur = Object.getPrototypeOf(cur);
  }
  return [...seen];
}

const KEY = /board|outline|area|region|boundary|profile|shape/i;

for (const ns of ['pcb_Document', 'pcb_Primitive', 'pcb_PrimitiveLine', 'pcb_PrimitivePolyline',
                  'pcb_PrimitiveRegion', 'pcb_PrimitiveArc', 'pcb_MathPolygon', 'pcb_Layer',
                  'dmt_SourceBoard', 'dmt_Board', 'dmt_EditorControl', 'sys_FileManager',
                  'pcb_AutoRoute', 'pcb_Route', 'pcb_Setting']) {
  try {
    const obj = eda[ns];
    if (!obj) { out[ns] = 'undefined'; continue; }
    const ms = enumMethods(obj);
    out[ns] = {
      count: ms.length,
      boardHits: ms.filter(m => KEY.test(m)),
      methods: ms.slice(0, 60)
    };
  } catch (e) { out[ns] = 'ERR: ' + String(e.message).slice(0, 100); }
}
return out;
