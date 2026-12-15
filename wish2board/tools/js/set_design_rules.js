// eda.set_design_rules —— 覆写 PCB 设计规则（PCB-001 修复路径，2026-12-15 v23）。
// 机制：pcb_Drc.getCurrentRuleConfiguration() 拿全量配置 → 修改目标字段 →
// overwriteCurrentRuleConfiguration(改后配置) → 回读验证。
// 规则名不动（JLCPCB Capability 模板）——只改数值，模板结构保持。
// 单位注意：config 内部全部 mm（0.15200122mm = 6mil）；mil↔mm 换算代码做。
// 网络类：createNetClass('PWR') + addNetToNetClass。
// args: { pcbUuid, minTrackMil?: 8, minClearanceMil?: 6,
//         viaOuterMil?: 24, viaInnerMil?: 12, powerNets?: ['VBUS','VBAT'] }
// 返回: { ok, changed: {...}, verify: {...}, netClass: {...} }
const a = __CLI__.args || {};
const out = { ok: false };
const MIL2MM = 0.0254;
const round6 = v => Math.round(v * 1e6) / 1e6;

// ---- 激活 PCB 画布 ----
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
let ready = false;
for (let i = 0; i < 12 && !ready; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (!ready) await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-dr-' + i, 3000, r));
}
if (!ready) throw new Error('PCB 画布未 ready（set_design_rules 前置失败）');

// ---- 读当前配置 ----
const cfgWrap = await eda.pcb_Drc.getCurrentRuleConfiguration();
if (!cfgWrap || !cfgWrap.config) throw new Error('getCurrentRuleConfiguration 返回空');
const cfg = cfgWrap.config;
out.ruleName = cfgWrap.name;
const changed = {};

// ---- ① 最小线宽（Track）----
if (Number.isFinite(a.minTrackMil)) {
  const track = cfg.Physics && cfg.Physics.Track && cfg.Physics.Track.copperThickness1oz;
  if (track && track.form && track.form.data) {
    for (const key of Object.keys(track.form.data)) {
      const d = track.form.data[key];
      if (d && Number.isFinite(a.minTrackMil) && Number.isFinite(d.minValue)) {
        const nv = round6(a.minTrackMil * MIL2MM);
        changed['track_' + key + '_min'] = { from: d.minValue, to: nv };
        d.minValue = nv;
        if (Number.isFinite(d.defaultValue) && d.defaultValue < nv) d.defaultValue = nv;
      }
    }
  } else out.warnTrack = 'Track 结构未找到';
}

// ---- ② 最小间距（Safe Spacing 表对角线 = Track×Track）----
if (Number.isFinite(a.minClearanceMil)) {
  const ss = cfg.Spacing && cfg.Spacing['Safe Spacing'] && cfg.Spacing['Safe Spacing'].copperThickness1oz;
  if (ss && ss.tables) {
    const nv = round6(a.minClearanceMil * MIL2MM);
    // tables['1'].content 为下三角矩阵：把所有 < nv 的项提到 nv
    for (const tk of Object.keys(ss.tables)) {
      const t = ss.tables[tk];
      if (!t || !Array.isArray(t.content)) continue;
      let bumped = 0;
      for (const row of t.content) {
        if (!Array.isArray(row)) continue;
        for (let i = 0; i < row.length; i++) {
          if (Number.isFinite(row[i]) && row[i] < nv && row[i] > 0) { row[i] = nv; bumped++; }
        }
      }
      if (bumped) changed['spacing_' + tk] = { raised: bumped, to: nv };
    }
  } else out.warnSpacing = 'Safe Spacing 结构未找到';
}

// ---- ③ 过孔 ----
if (Number.isFinite(a.viaOuterMil) || Number.isFinite(a.viaInnerMil)) {
  const via = cfg.Physics && cfg.Physics['Via Size'] && cfg.Physics['Via Size'].viaSize;
  if (via && via.form) {
    const f = via.form;
    if (Number.isFinite(a.viaOuterMil) && f.viaOuterdiameterMin !== undefined) {
      const nv = round6(a.viaOuterMil * MIL2MM);
      changed.via_outer = { from: f.viaOuterdiameterMin, to: nv };
      f.viaOuterdiameterMin = nv;
    }
    if (Number.isFinite(a.viaInnerMil) && f.viaInnerdiameterMin !== undefined) {
      const nv = round6(a.viaInnerMil * MIL2MM);
      changed.via_inner = { from: f.viaInnerdiameterMin, to: nv };
      f.viaInnerdiameterMin = nv;
    }
  } else out.warnVia = 'Via Size 结构未找到';
}

// ---- 覆写 ----
if (Object.keys(changed).length === 0) {
  out.note = '无可改项（参数未传或结构未匹配）';
}
// 官方签名：传 current.config（非 wrapper）——doc 示例原样
const overwritten = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg);
out.overwritten = overwritten;
if (overwritten !== true) {
  // 有些版本返回对象——如实记录不硬抛
  out.overwriteRaw = JSON.stringify(overwritten).slice(0, 200);
}

// ---- 回读验证 ----
const cfg2 = await eda.pcb_Drc.getCurrentRuleConfiguration();
const verify = {};
try {
  const track = cfg2.config.Physics.Track.copperThickness1oz.form.data;
  const first = track[Object.keys(track)[0]];
  verify.track_min_mm = first && first.minValue;
} catch (e) { verify.track = 'n/a'; }
try {
  const f = cfg2.config.Physics['Via Size'].viaSize.form;
  verify.via_outer_mm = f.viaOuterdiameterMin;
  verify.via_inner_mm = f.viaInnerdiameterMin;
} catch (e) { verify.via = 'n/a'; }
out.verify = verify;

// ---- ④ PWR 网络类 ----
if (Array.isArray(a.powerNets) && a.powerNets.length) {
  const nc = { created: null, added: [] };
  try {
    const classes = await eda.pcb_Drc.getAllNetClasses();
    const has = Array.isArray(classes) && classes.some(c => c && c.name === 'PWR');
    if (!has) {
      const r = await eda.pcb_Drc.createNetClass('PWR', [], { r: 255, g: 0, b: 0, alpha: 1 });
      nc.created = r;
    } else nc.created = 'exists';
    // 网必须在 PCB 实际存在（doc 示例：先放焊盘才有网）——查 getAllNets 过滤
    let existing = null;
    try {
      const all = await eda.pcb_Net.getAllNets();
      existing = new Set((Array.isArray(all) ? all : []).map(n => n && n.net).filter(Boolean));
    } catch (e) { /* 查不到就试加 */ }
    for (const net of a.powerNets) {
      if (existing && !existing.has(net)) {
        nc.added.push({ net, skipped: 'PCB 中无此网（布线后才有）' });
        continue;
      }
      try {
        const r2 = await eda.pcb_Drc.addNetToNetClass('PWR', net);
        nc.added.push({ net, ok: r2 === true });
      } catch (e) { nc.added.push({ net, err: String(e).slice(0, 80) }); }
    }
  } catch (e) { nc.err = String(e).slice(0, 120); }
  out.netClass = nc;
}

// ---- 保存 ----
try { await eda.pcb_Document.save(); out.saved = true; } catch (e) { out.saveErr = String(e).slice(0, 100); }

out.changed = changed;
out.ok = overwritten === true || Object.keys(changed).length > 0;
return out;
