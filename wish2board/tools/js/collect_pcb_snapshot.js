// eda.collect_pcb_snapshot —— 从画布实读 PCB 真数据，供 run_rule_scan 喂给 PCB-001 / ASM-001
//
// 为什么单独采集：PCB 侧 2 条规则读的是设计规则 / 走线 / 器件 / 板框，
// 与网表侧 14 条的数据源完全不同。不给快照就不执行、也不虚报（见 rules/pcb.py 模块说明）。
// 本脚本【只读】，输出的是归一化前的原始读数；单位换算与坐标平移在 Python 侧
// rules.pcb.normalize_pcb_raw() 完成（确定性代码，可单测）。
//
// 2026-12-10 实机探测确认的字段（JLCEDA Pro 4.1.128，getAll() 返回同步图元对象）：
//   · PCB_Drc.getCurrentRuleConfiguration() -> { name, config }
//       config.Spacing['Safe Spacing'].copperThickness1oz.tables['1'].content[0][0]  (mm)
//       config.Physics.Track.copperThickness1oz.form.data['1'].{minValue,defaultValue} (mm)
//       config.Physics['Via Size'].viaSize.form.{viaOuterdiameterMin,viaInnerdiameterMin} (mm)
//   · PCB_PrimitiveLine.getAll()    -> net / layer / lineWidth (mil)
//   · PCB_PrimitiveComponent.getAll()-> designator / layer / x,y / rotation / primitiveLock / primitiveId (mil)
//   · PCB_Primitive.getPrimitivesBBox([id]) -> minX/minY/maxX/maxY (mil)
//   · PCB_PrimitiveVia.getAll()     -> net / diameter / holeDiameter (mil)
//   · PCB_PrimitivePour.getAll()    -> net / layer
//   · PCB_PrimitivePolyline.getAll() layer 11 -> polygon.polygon = ['R',X,Y,W,H,rot,fillet] (mil)
//   · PCB_Net.getAllNets()          -> [{ net, color, length }]
//   · PCB_Drc.getAllNetClasses()    -> [{ name, nets, color }]
//
// 读不到的字段一律记 warnings 并留 null —— 绝不臆造数值。
const out = { warnings: [] };
const arr = v => Array.isArray(v) ? v : (v && Array.isArray(v.items) ? v.items : []);
const num = v => (typeof v === 'number' && isFinite(v)) ? v : null;
const W = (key, e) => out.warnings.push(key + ': ' + String(e && e.message || e).slice(0, 180));
const T = async (key, fn) => { try { return await fn(); } catch (e) { W(key, e); return null; } };

// ---- 设计规则配置 ----
out.rule_config_name = '';
out.design_rules = {
  clearance_mm: null, min_width_mm: null, default_width_mm: null,
  via_outer_mm: null, via_inner_mm: null, unit: 'mm',
};
const cur = await T('getCurrentRuleConfiguration', () => eda.pcb_Drc.getCurrentRuleConfiguration());
if (cur) {
  out.rule_config_name = cur.name || '';
  const cfg = cur.config || {};
  try {
    const safe = cfg.Spacing && cfg.Spacing['Safe Spacing'];
    const s1 = safe && (safe.copperThickness1oz || safe[Object.keys(safe)[0]]);
    if (s1) {
      out.design_rules.unit = s1.unit || 'mm';
      const t = s1.tables && s1.tables['1'] && s1.tables['1'].content;
      if (t && t[0] && typeof t[0][0] === 'number') out.design_rules.clearance_mm = t[0][0];
      else if (Array.isArray(s1.table) && s1.table[0]) out.design_rules.clearance_mm = num(s1.table[0][0]);
    }
    const track = cfg.Physics && cfg.Physics.Track;
    const t1 = track && (track.copperThickness1oz || track[Object.keys(track)[0]]);
    const td = t1 && t1.form && t1.form.data && t1.form.data['1'];
    if (td) {
      out.design_rules.min_width_mm = num(td.minValue);
      out.design_rules.default_width_mm = num(td.defaultValue);
    }
    const via = cfg.Physics && cfg.Physics['Via Size'] && cfg.Physics['Via Size'].viaSize;
    const vf = via && via.form;
    if (vf) {
      out.design_rules.via_outer_mm = num(vf.viaOuterdiameterMin);
      out.design_rules.via_inner_mm = num(vf.viaInnerdiameterMin);
    }
  } catch (e) { W('parse rule config', e); }
}
for (const k of Object.keys(out.design_rules)) {
  if (k !== 'unit' && out.design_rules[k] === null) out.warnings.push('设计规则字段读不到：' + k);
}

// 客户端 4.1.128 没有「PWR 导线规则」这一层配置对象（Physics.Track 是全局线宽表），
// 如实留空；网络类则可从 getAllNetClasses() 真实读到。
out.net_classes = [];
const ncs = await T('getAllNetClasses', () => eda.pcb_Drc.getAllNetClasses());
if (Array.isArray(ncs)) {
  out.net_classes = ncs.map(c => ({ name: c.name || '', nets: Array.isArray(c.nets) ? c.nets : [] }));
}

// ---- 网络 / 走线 / 过孔 / 覆铜 ----
const netsRaw = await T('getAllNets', () => eda.pcb_Net.getAllNets());
out.all_nets = arr(netsRaw).map(n => (n && (n.net || n.name)) || '').filter(Boolean);

const lines = arr(await T('getAllLines', () => eda.pcb_PrimitiveLine.getAll()));
out.tracks = lines.map(l => ({ net: l.net || '', width_mil: num(l.lineWidth), layer: num(l.layer) }))
                  .filter(t => t.width_mil !== null);

const vias = arr(await T('getAllVias', () => eda.pcb_PrimitiveVia.getAll()));
out.vias = vias.map(v => ({ net: v.net || '', diameter_mil: num(v.diameter), hole_mil: num(v.holeDiameter) }));

const pours = arr(await T('getAllPours', () => eda.pcb_PrimitivePour.getAll()));
out.pours = pours.map(p => ({ net: p.net || '', layer: num(p.layer) }));

// ---- 板框（layer 11 折线，R 模式 Y 为顶边）----
out.outline = null;
const pls = arr(await T('getAllPolylines', () => eda.pcb_PrimitivePolyline.getAll()))
  .filter(p => Number(p.layer) === 11);
for (const p of pls) {
  const s = p.polygon && p.polygon.polygon;
  if (Array.isArray(s) && s[0] === 'R' && Number(s[3]) > 0 && Number(s[4]) > 0) {
    out.outline = {
      x_mil: Number(s[1]), y_mil: Number(s[2]),
      w_mil: Number(s[3]), h_mil: Number(s[4]),
      fillet_mil: num(s[6]) || 0, locked: !!p.primitiveLock,
    };
    break;
  }
}
if (!out.outline) out.warnings.push('未读到 layer 11 板框折线：ASM-001 将判「PCB 没有板框」');

// ---- 器件 + 逐颗包围盒 ----
out.parts = [];
const comps = arr(await T('getAllComponents', () => eda.pcb_PrimitiveComponent.getAll()));
for (const c of comps) {
  let w_mil = 0, h_mil = 0;
  if (c.primitiveId) {
    try {
      const b = await eda.pcb_Primitive.getPrimitivesBBox([c.primitiveId]);
      if (b && isFinite(b.minX) && isFinite(b.maxX) && isFinite(b.minY) && isFinite(b.maxY)) {
        w_mil = b.maxX - b.minX; h_mil = b.maxY - b.minY;
      }
    } catch (e) { W('bbox ' + (c.designator || '?'), e); }
  }
  out.parts.push({
    refdes: c.designator || '', layer: num(c.layer),
    x_mil: num(c.x), y_mil: num(c.y), w_mil, h_mil,
    rotation_deg: num(c.rotation) || 0, locked: !!c.primitiveLock,
  });
}

out.counts = {
  nets: out.all_nets.length, tracks: out.tracks.length, parts: out.parts.length,
  vias: out.vias.length, pours: out.pours.length, net_classes: out.net_classes.length,
  has_outline: !!out.outline,
};
return out;
