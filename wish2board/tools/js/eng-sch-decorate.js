// eng-sch-decorate.js —— 工程化原理图的「装饰 / 规范」图元批量落图。
// 对照 1.pdf 真实原理图补齐的 6 项画法：分区矩形框、分区标题文字、电源/地符号、
// 菱形网络端口（Source 多边形 + 网名短桩）、未用脚 No-Connect X、器件参数属性。
// args: { projectUuid, schematicName?, pageName?, ops: [...] }
// 每项 op 独立 try/catch，单项失败不会连累整张图；返回逐项结果与落盘等待状态。
const a = __CLI__.args || {};
const P = a.projectUuid;
const S = a.schematicName || 'Schematic1';
const PG = a.pageName || 'P1';
const IDENT = { projectId: P, schematicName: S, pageName: PG };
const out = { ok: true, results: [], errors: [] };
const short = (v) => JSON.stringify(v).slice(0, 240);

for (let i = 0; i < (a.ops || []).length; i++) {
  const o = a.ops[i];
  const rec = { i, kind: o.kind, tag: o.tag || '' };
  try {
    let r;
    switch (o.kind) {
      case 'rect':
        r = await eda.sch_SourcePrimitiveRectangle.add({
          ...IDENT, x: o.x, y: o.y, width: o.width, height: o.height,
          rotation: o.rotation || 0,
        });
        break;
      case 'text':
        r = await eda.sch_SourcePrimitiveText.add({
          ...IDENT, text: o.text, x: o.x, y: o.y, rotation: o.rotation || 0,
        });
        break;
      case 'poly':
        r = await eda.sch_SourcePrimitivePolygon.add({ ...IDENT, points: o.points });
        break;
      case 'flag':
        r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
          ...IDENT, type: o.flagType, net: o.net, x: o.x, y: o.y,
          rotation: o.rotation || 0, mirror: o.mirror || false,
        });
        break;
      case 'rail':
        // 模块电源/地轨道（2026-12-10，对照 1.pdf 模块化画法）：
        // 画布级 create（Source 版 headless 不持久化）；轨显式带 net
        //（PoC 实测：符号网名不沿轨传播，轨不带 net 会让并组脚断网）。
        r = await eda.sch_PrimitiveWire.create([[o.x0, o.y, o.x1, o.y]], o.net);
        break;
      case 'rail_drop':
        // 引脚垂直引到轨（带 net；T 型自动并组安全）。
        // py > ry（轨在下方）向下引；py < ry（轨在上方）向上引。
        r = await eda.sch_PrimitiveWire.create([[o.px, o.py, o.px, o.ry]], o.net);
        break;
      case 'label':
        r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({
          ...IDENT, net: o.net, x: o.x, y: o.y, rotation: o.rotation || 0,
        });
        break;
      case 'nc':
        r = await eda.sch_SourcePin.setNoConnect({
          ...IDENT, primitiveId: o.primitiveId, pinId: o.pinId, noConnect: true,
        });
        break;
      case 'setname': {
        // 只把 Name 规范成 ={Value}（消除 ATTRMATCHCODE），绝不改 Value——
        // 实测改写 Value 会破坏库器件的属性匹配码，反而引入警告。
        const g = await eda.sch_SourcePrimitiveComponent.get({
          ...IDENT, primitiveId: o.primitiveId,
        });
        const props = (g && g.value && g.value.properties) || {};
        const FORBID = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
                        'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];
        const clean = {};
        for (const [k, v] of Object.entries(props)) if (!FORBID.includes(k)) clean[k] = v;
        clean['Name'] = '={Value}';
        if (!clean['Value']) clean['Value'] = clean['Manufacturer Part'] || clean['3D Model Title'] || 'Part';
        r = await eda.sch_SourcePrimitiveComponent.update({
          ...IDENT, primitiveId: o.primitiveId, properties: clean,
        });
        rec.before = { name: props['Name'], value: props['Value'] };
        break;
      }
      case 'setvalue': {
        const g = await eda.sch_SourcePrimitiveComponent.get({
          ...IDENT, primitiveId: o.primitiveId,
        });
        const props = (g && g.value && g.value.properties) || {};
        const FORBID = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
                        'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];
        const clean = {};
        for (const [k, v] of Object.entries(props)) if (!FORBID.includes(k)) clean[k] = v;
        clean['Name'] = '={Value}';
        clean['Value'] = o.value;
        r = await eda.sch_SourcePrimitiveComponent.update({
          ...IDENT, primitiveId: o.primitiveId, properties: clean,
        });
        rec.before = { name: props['Name'], value: props['Value'] };
        rec.after = { name: clean['Name'], value: clean['Value'] };
        break;
      }
      default:
        rec.ok = false; rec.error = 'unknown kind'; out.results.push(rec); out.errors.push(rec);
        continue;
    }
    rec.ok = !!(r && r.ok !== false);
    rec.value = short(r && r.value !== undefined ? r.value : r);
    if (!rec.ok) rec.error = short(r && r.error || r);
  } catch (e) {
    rec.ok = false;
    rec.error = String(e && e.message || e).slice(0, 260);
  }
  out.results.push(rec);
  if (!rec.ok) out.errors.push(rec);
}

// Source 写入是异步落盘：写完必须等画布重建 + 磁盘落盘，否则 DRC / 网表 / 导出会读到旧快照。
try {
  out.consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
} catch (e) { out.consistentError = String(e && e.message || e).slice(0, 200); }
try {
  out.persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: P, timeoutMs: 60000 });
} catch (e) { out.persistError = String(e && e.message || e).slice(0, 200); }
return out;
