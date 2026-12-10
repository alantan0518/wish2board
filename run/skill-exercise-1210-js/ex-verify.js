// easyeda-cli Skill 练习 · 阶段 5：写后屏障 + 原理图 DRC + 网表 + 器件重叠复核
// 遵循 SKILL.md 规则 3/4：读网表/DRC 前必须 waitForAllDocsConsistent；产物必须回读验证。
// args: { pageUuid }
const a = __CLI__.args;
const out = { errors: [] };

try {
  await eda.dmt_EditorControl.openDocument(a.pageUuid);
} catch (e) { out.errors.push('openDocument(可选): ' + String(e && e.message || e).slice(0, 120)); }

try {
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
  out.consistent = c;
  if (c && c.timeout) out.errors.push('画布一致性等待超时');
} catch (e) { out.errors.push('consistent: ' + String(e && e.message || e).slice(0, 160)); }

try {
  const d = await eda.sch_Drc.check(true, false, true);
  const l = Array.isArray(d) ? d : [];
  const counts = {};
  for (const e of l) {
    const k = String(e.type || '?') + ':' + String(e.rule || '?');
    counts[k] = (counts[k] || 0) + 1;
  }
  out.drc = {
    passed: l.length === 0, total: l.length,
    fatal: l.filter(e => e.type === 'fatalError').length,
    counts, errors: l.slice(0, 50),
  };
} catch (e) { out.errors.push('drc: ' + String(e && e.message || e).slice(0, 160)); }

try {
  out.netlistProtel2 = await eda.sch_Netlist.getNetlist('Protel2');
} catch (e) { out.errors.push('netlist: ' + String(e && e.message || e).slice(0, 160)); }

try {
  const ov = await eda.sch_Document.checkComponentOverlaps();
  out.overlaps = {
    checkedCount: ov && ov.checkedCount,
    count: (ov && ov.overlaps || []).length,
    overlaps: (ov && ov.overlaps || []).slice(0, 20),
  };
} catch (e) { out.errors.push('overlaps: ' + String(e && e.message || e).slice(0, 160)); }

return out;
