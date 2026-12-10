// easyeda-cli Skill 练习 · 阶段 2：立创商城实查 + 逐个试放（含换料重试）
// 遵循 SKILL.md：ok:true 只代表代码跑完，业务成功必须检查 Source 方法自身的 ok 并回读。
// args: { projectUuid, schematicName, pageName, parts:[{ref,keywords,x,y,desc}] }
const a = __CLI__.args;
const results = [];
const failures = [];

function isRealLcsc(s) {
  const v = String(s || '').trim();
  if (!/^C\d+$/.test(v)) return false;
  // 社区/伪编号：C99 开头 8 位以上（商城实查常见噪声），优先真货
  if (/^C99\d{7,}$/.test(v)) return false;
  return true;
}

for (const part of a.parts) {
  const candidates = [];
  const seen = new Set();
  for (const kw of part.keywords) {
    let r;
    try { r = await eda.lib_Device.search(kw, undefined, undefined, undefined, 8, 1); }
    catch (e) { continue; }
    if (!Array.isArray(r)) continue;
    for (const x of r) {
      const lcsc = String(x.supplierId || '').trim();
      const libUuid = String(x.libraryUuid || (x.symbol && x.symbol.libraryUuid) || '').trim();
      const name = String(x.name || '').trim();
      if (!lcsc || !libUuid || !name) continue;
      const key = lcsc + '|' + name;
      if (seen.has(key)) continue;
      seen.add(key);
      candidates.push({ lcsc, name, libraryUuid: libUuid, real: isRealLcsc(lcsc) });
    }
  }
  // 真编号优先，其次按搜索顺序
  candidates.sort((p, q) => (q.real ? 1 : 0) - (p.real ? 1 : 0));

  let placed = null;
  const tried = [];
  for (const c of candidates.slice(0, 12)) {
    const opts = {
      projectId: a.projectUuid,
      schematicName: a.schematicName,
      pageName: a.pageName,
      libraryUuid: c.libraryUuid,
      name: c.name,
      x: part.x,
      y: part.y,
      designator: part.ref,
    };
    let res;
    try { res = await eda.sch_SourcePrimitiveComponent.add(opts); }
    catch (e) { tried.push({ lcsc: c.lcsc, err: String(e && e.message || e).slice(0, 120) }); continue; }
    if (!res || res.ok !== true) {
      tried.push({ lcsc: c.lcsc, err: JSON.stringify(res && res.error || res).slice(0, 140) });
      continue;
    }
    const v = res.value || {};
    const pid = v.primitiveId || v.id;
    if (!pid) { tried.push({ lcsc: c.lcsc, err: 'add 返回无 primitiveId' }); continue; }
    // 回读验证（Skill 铁律）
    const back = await eda.sch_SourcePrimitiveComponent.get({
      projectId: a.projectUuid, schematicName: a.schematicName,
      pageName: a.pageName, primitiveId: pid,
    });
    if (!back || back.ok !== true) {
      tried.push({ lcsc: c.lcsc, err: '回读失败' });
      continue;
    }
    // 引脚数校验：模糊搜索会把「1k」匹配到 4P 接线端子、把「10nF」匹配到 4 脚滤波器。
    // 放错料会让整块板的电气连接全错，必须在放件阶段就挡住。
    let pinCount = null;
    if (typeof part.expectPins === 'number') {
      try {
        const pg = await eda.sch_SourcePin.getGeometry({
          projectId: a.projectUuid, schematicName: a.schematicName,
          pageName: a.pageName, primitiveId: pid,
        });
        const pl = pg && pg.ok ? (Array.isArray(pg.value) ? pg.value : (pg.value && pg.value.pins) || []) : [];
        pinCount = pl.length;
      } catch (e) { pinCount = null; }
      if (pinCount !== null && pinCount !== part.expectPins) {
        // 删掉错料再换下一个候选（remove 失败只记录，不阻断换料）
        try {
          await eda.sch_SourcePrimitiveComponent.remove({
            projectId: a.projectUuid, schematicName: a.schematicName,
            pageName: a.pageName, primitiveId: pid,
          });
        } catch (e) { /* 删除失败由后续位号冲突暴露，不隐瞒 */ }
        tried.push({ lcsc: c.lcsc, err: `引脚数 ${pinCount} != 期望 ${part.expectPins}，已剔除` });
        continue;
      }
    }
    placed = {
      ref: part.ref, desc: part.desc, x: part.x, y: part.y,
      primitiveId: pid, designator: v.designator || part.ref,
      lcsc: c.lcsc, name: c.name, libraryUuid: c.libraryUuid,
      pinCount, candidatesTried: tried.length,
    };
    break;
  }
  if (placed) results.push(placed);
  else failures.push({ ref: part.ref, desc: part.desc, keywords: part.keywords, tried: tried.slice(0, 6), nCandidates: candidates.length });
}
return { placed: results, failures };
