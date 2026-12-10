// eda.verify_persist —— 跨会话持久化验证（在「重开会话」后调用，2026-12-10 铁律沉淀）。
// args: { projectUuid, schematicName, pageName, pageUuid? }
// 返回: { ok, wireCount, netFlagCount, componentCount, netCount, netNames }
// 铁律：判定「真持久化」的唯一标准 = 本读数（重开会话后的工程数据）；
// 写入会话内的回读（save/persist/consistent）可能假成功——实测 Source 导线即如此：
// 同会话读在、关会话重开即消失。本脚本只做只读统计，不修改任何数据。
const a = __CLI__.args || {};
const out = { ok: false };

// ---- ① 激活原理图页（区域统计与网表读取的前置）----
let pageReady = false;
if (a.pageUuid) {
  try {
    const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
    for (let i = 0; i < 4 && !pageReady; i++) {
      pageReady = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
    }
    out.pageReady = pageReady;
  } catch (e) {
    out.pageActivateErr = String(e && e.message || e).slice(0, 150);
  }
}

// ---- ② 区域统计：Wire / NetFlag / Component ----
const REGION = { minX: -2000, minY: -2000, maxX: 20000, maxY: 20000 };
for (const t of ['Wire', 'NetFlag', 'Component']) {
  try {
    const r = await eda.sch_Document.getElementsInRegion({
      projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName,
      region: REGION, types: [t],
    });
    if (r && r.ok && Array.isArray(r.value)) {
      out[t === 'Wire' ? 'wireCount' : t === 'NetFlag' ? 'netFlagCount' : 'componentCount'] = r.value.length;
    } else {
      out['n_' + t] = -1;
    }
  } catch (e) { out['n_' + t + '_err'] = String(e && e.message || e).slice(0, 120); }
}

// ---- ③ Protel2 网表网络数（尽力而为的参考信号，不作判定依据）----
// 实测（2026-12-10）：headless 重挂载后 waitForDocumentReady 可能长期 false，
// 画布级 sch_Netlist.getNetlist 读 0；而区域统计（getElementsInRegion，Source 路径）
// 不需要画布 ready，稳定可读。故本节只作参考，判定以 ① ② 的图元计数为准。
try {
  let text = await eda.sch_Netlist.getNetlist('Protel2') || '';
  if (!text && a.pageUuid) {
    await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-vp-' + Math.random(), 2000, r));
    text = await eda.sch_Netlist.getNetlist('Protel2') || '';
  }
  const nets = [];
  let cur = null;
  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() === '(') { cur = 'PENDING'; continue; }
    if (lines[i].trim() === ')') { cur = null; continue; }
    if (cur === 'PENDING') {
      const cand = lines[i].trim();
      if (cand && !cand.startsWith('[')) { cur = cand; nets.push(cand); continue; }
    }
  }
  out.netCount = nets.length;
  out.netNames = nets.slice(0, 40);
  out.netlistLen = text.length;
  out.netCountNote = 'headless 重挂载下画布可能未 ready，读 0 只代表本信号不可用，不代表网表丢失';
} catch (e) { out.netErr = String(e && e.message || e).slice(0, 150); }

out.ok = true;
return out;
