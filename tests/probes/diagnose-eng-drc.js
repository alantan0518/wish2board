// 诊断工程化原理图的两条 DRC 警告：SHOWDANDLING 的线在哪、ATTRMATCHCODE 属性差什么
const a = __CLI__.args || {};
const P = a.projectUuid, S = a.schematicName || 'Schematic1', PG = a.pageName || 'P1';
const out = { errors: [] };
const short = (v) => JSON.stringify(v).slice(0, 700);

// 1) 区域元素：找悬空线的 primitiveId，列出全部 Wire 的几何
try {
  const r = await eda.sch_Document.getElementsInRegion({
    schematicName: S, pageName: PG,
    region: { minX: 0, minY: 0, maxX: 1400, maxY: 900 },
  });
  const l = Array.isArray(r) ? r : (r && (r.value || r.elements)) || [];
  const wires = l.filter(e => String(e && (e.type || e.primitiveType || '')).toLowerCase().includes('wire'));
  out.elementTotal = l.length;
  out.typeStats = {};
  for (const e of l) {
    const t = String((e && (e.type || e.primitiveType)) || '?');
    out.typeStats[t] = (out.typeStats[t] || 0) + 1;
  }
  out.wires = wires.map(e => ({
    id: e.primitiveId || e.id, net: e.net || e.netName,
    geom: short(e.geometry || e.line || e.points || e),
  }));
  out.suspect = l.filter(e => String(e && (e.primitiveId || e.id)) === a.suspectId)
                 .map(e => short(e));
  out.netLabels = l.filter(e => String(e && (e.type || e.primitiveType || '')).toLowerCase().includes('netlabel'))
                   .map(e => short(e.geometry || e));
  out.flags = l.filter(e => String(e && (e.type || e.primitiveType || '')).toLowerCase().includes('netflag'))
               .map(e => short(e.geometry || e));
} catch (e) { out.errors.push('region: ' + String(e && e.message || e)); }

// 2) 报错器件的属性对比（R4 报错 / U3 正常）
try {
  const ids = a.ids || {};
  out.props = {};
  for (const [ref, id] of Object.entries(ids)) {
    try {
      const g = await eda.sch_SourcePrimitiveComponent.get({
        projectId: P, schematicName: S, pageName: PG, primitiveId: id,
      });
      const p = (g && g.value && g.value.properties) || {};
      out.props[ref] = {
        Name: p['Name'], Value: p['Value'],
        ManufacturerPart: p['Manufacturer Part'],
        LCSC: p['LCSC Part Name'] || p['LCSC'],
        keys: Object.keys(p).slice(0, 22),
      };
    } catch (e) { out.props[ref] = { err: String(e && e.message || e).slice(0, 160) }; }
  }
} catch (e) { out.errors.push('props: ' + String(e && e.message || e)); }

// 3) 当前 DRC 明细
try { out.drc = await eda.sch_Drc.check(true, false, true); }
catch (e) { out.errors.push('drc: ' + String(e && e.message || e)); }
return out;
