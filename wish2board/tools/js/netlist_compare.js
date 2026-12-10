// eda.netlist_compare —— 原理图↔PCB 网表一致性比对（NET-005 硬闸门数据源）。
// args: { schematicUuid, pcbUuid, pageUuid? }
// 返回: { ok, netDiff, componentDiff, pinDiff, items, method, warnings }
// 铁律：网表一致性是「导入后的另一套检查」，不在 pcb_Drc.check() 返回值里；
// 差异非 0 必须如实返回，由 Python 侧硬闸门拦截，绝不因为「设计规则 DRC 已 0」而放行。
//
// 数据源口径（2026-12-10 实测定案）：
//   主路径 = 本地解析两侧 Protel2 网表文本（sch_Netlist.getNetlist('Protel2') 与
//   pcb_Net.getNetlist('Protel2')），比对：网名集合、每网引脚端点、器件集合。
//   原因：sys_Tool.netlistComparison(uuid1, uuid2) 在 4.1.128 上无法跨 sch/PCB 比对——
//   第二源按 PCB uuid 解析得 0 网（15 条假差异 net2=[]）；文本入参被当 uuid 解析。
//   该 API 的返回值只作参考信号（sysToolReference），不参与闸门判定。
// 注意：读 sch 网表前需激活原理图页（pageUuid）；读 pcb 网表前激活 PCB。
const a = __CLI__.args || {};
if (!a.schematicUuid || !a.pcbUuid) throw new Error('netlist_compare 需要 schematicUuid 与 pcbUuid');

function toArr(v) { return Array.isArray(v) ? v : []; }

// ---- Protel2 解析（网络 -> 引脚端点列表；器件集合） ----
function parseProtel2(text) {
  const nets = {};
  const comps = new Set();
  let cur = null;
  const lines = (text || '').split(/\r?\n/);
  for (const l of lines) {
    const t = l.trim();
    if (t === '(') { cur = 'PENDING'; continue; }
    if (t === ')') { cur = null; continue; }
    if (cur === 'PENDING') {
      if (t && !t.startsWith('[')) { cur = t; nets[cur] = nets[cur] || []; }
      continue;
    }
    if (cur) {
      const m = t.match(/^(\S+?)-(\S+)\s/);
      if (m) { nets[cur].push(m[1] + '-' + m[2]); comps.add(m[1]); }
    }
  }
  // 器件段：DESIGNATOR 后到 FOOTPRINT 前的每行
  let dcur = false;
  for (const l of lines) {
    const t = l.trim();
    if (t === 'DESIGNATOR') { dcur = true; continue; }
    if (dcur) { if (t === 'FOOTPRINT' || t === 'PARTTYPE') dcur = false; else if (t) comps.add(t); }
  }
  return { nets, comps: [...comps] };
}

const out = { ok: false, netDiff: [], componentDiff: [], pinDiff: [],
              items: [], method: 'local-protel2', warnings: [] };

// ---- ① 激活原理图页（读 sch 网表前置），失败时尝试不激活直读 ----
if (a.pageUuid) {
  try {
    const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
    for (let i = 0; i < 3; i++) {
      if (await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true) break;
    }
  } catch (e) { out.warnings.push('激活原理图页失败: ' + String(e && e.message || e).slice(0, 150)); }
}
let schText = '';
try { schText = await eda.sch_Netlist.getNetlist('Protel2') || ''; }
catch (e) { out.warnings.push('读 sch 网表失败: ' + String(e && e.message || e).slice(0, 150)); }

// ---- ② 激活 PCB（读 pcb 网表前置） ----
try {
  const tab2 = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
  for (let i = 0; i < 3; i++) {
    if (await eda.dmt_EditorControl.waitForDocumentReady(tab2, 20000) === true) break;
  }
} catch (e) { out.warnings.push('激活 PCB 失败: ' + String(e && e.message || e).slice(0, 150)); }
let pcbText = '';
try { pcbText = await eda.pcb_Net.getNetlist('Protel2') || ''; }
catch (e) { out.warnings.push('读 pcb 网表失败: ' + String(e && e.message || e).slice(0, 150)); }

if (!schText) out.warnings.push('原理图 Protel2 网表为空（先保存并等待画布一致）');
if (!pcbText) out.warnings.push('PCB Protel2 网表为空（可能未导入 / 游离 PCB）');

// ---- ③ 本地比对（主路径） ----
const S = parseProtel2(schText);
const P = parseProtel2(pcbText);
const sNames = Object.keys(S.nets).sort();
const pNames = Object.keys(P.nets).sort();
out.netDiff = [
  ...sNames.filter(n => !pNames.includes(n)).map(n => ({ object: n, sch: [n], pcb: [] })),
  ...pNames.filter(n => !sNames.includes(n)).map(n => ({ object: n, sch: [], pcb: [n] })),
];
out.componentDiff = [
  ...S.comps.filter(c => !P.comps.includes(c)).map(c => ({ object: c, sch: [c], pcb: [] })),
  ...P.comps.filter(c => !S.comps.includes(c)).map(c => ({ object: c, sch: [], pcb: [c] })),
];
for (const n of sNames.filter(n => pNames.includes(n))) {
  const s = [...S.nets[n]].sort();
  const p = [...P.nets[n]].sort();
  if (JSON.stringify(s) !== JSON.stringify(p)) {
    out.pinDiff.push({ object: n, sch: s, pcb: p });
  }
}
out.netCount = { sch: sNames.length, pcb: pNames.length };
out.ok = true;

// ---- ④ sys_Tool 参考信号（不参与闸门判定） ----
try {
  const d = await eda.sys_Tool.netlistComparison(a.schematicUuid, a.pcbUuid);
  out.sysToolReference = { count: toArr(d).length,
    note: '4.1.128 上跨 sch/PCB uuid 比对不可用（第二源解析 PCB 得 0 网），仅记录不判定' };
} catch (e) { /* 参考信号缺失不影响主判定 */ }

return out;
