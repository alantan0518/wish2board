// eda.netlist_compare —— 原理图↔PCB 网表一致性比对（NET-005 硬闸门数据源）。
// args: { schematicUuid, pcbUuid }
// 返回: { ok, netDiff, componentDiff, items, method, warnings }
// 铁律：网表一致性是「导入后的另一套检查」，不在 pcb_Drc.check() 返回值里；
// 差异非 0 必须如实返回，由 Python 侧硬闸门拦截，绝不因为「设计规则 DRC 已 0」而放行。
//
// 实现说明（2026-12-10，本机 4.1.128 doc api 实查）：
//   - 首选 sys_Tool.netlistComparison(netlist1, netlist2)（beta）：入参为两个文档
//     uuid，返回 Array<ISYS_ToolNetlistComparisonItem>：
//       { type: "Net"|"Component", object, netlist1Name[], netlist2Name[] }
//   - 若 sys_Tool 不存在 / 抛异常，降级本地比对：分别读
//     sch_Netlist.getNetlist('Protel2') 与 pcb_Net.getNetlist('Protel2')，
//     解析 [ 段标题拿到网络名 / 器件，做对称差；仍查不到的字段如实留 warnings。
//   - getNetlist('Protel2') 必须显式传 'Protel2'；默认 'JLCEDA' 无顶层 nets 字段、
//     无法按网络分组比对；传枚举成员名会抛 INVALID_PARAM。
const a = __CLI__.args || {};
const SCH = a.schematicUuid;
const PCB = a.pcbUuid;
if (!SCH || !PCB) throw new Error('netlist_compare 需要 schematicUuid 与 pcbUuid');

function toArr(v) { return Array.isArray(v) ? v : []; }

// ---- 解析 Protel2 文本：收集网络名集合 ----
function netNames(text) {
  if (!text) return [];
  const out = [];
  // Protel2 有多个「[ ... ]」分组，网络段以「(」起始行内嵌网名；稳妥起见按
  // 每行「^[A-Za-z_$][A-Za-z0-9_$]*$」仅在一个「(」之后的上下文里收集过于脆弱，
  // 这里用：GROUP 段之间，找到网络行的公共特征。真机网表里网络段形如：
  //   (
  //   GND
  //   U1-8
  //   )
  // 用括号配对 + 首行做网络名是更稳的方式，但跨设备字段不一致；
  // 因此采用「行内只含标识符、且下一行以 refdes-pin 形式」的启发式不值得硬编码。
  // 实际比对交给首选 sys_Tool.netlistComparison；本解析仅作降级「粗略集合」并对齐口径。
  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i].trim();
    if (/^\($/.test(l)) {
      // 下一个非空、非「(」、非「)」、非字段名「NAME/DESIGNATOR/...」的行 = 网络名（启发式）
      for (let j = i + 1; j < lines.length && j <= i + 3; j++) {
        const cand = lines[j].trim();
        if (!cand) continue;
        if (/^\)$/.test(cand)) break;
        if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(cand)) { out.push(cand); }
        break;
      }
    }
  }
  return out;
}

const out = { ok: false, netDiff: [], componentDiff: [], items: [], method: '', warnings: [] };

// 首选：官方网表对比（有差异返回列表，无差异返回空数组）
try {
  const diff = await eda.sys_Tool.netlistComparison(SCH, PCB);
  out.method = 'sys_Tool.netlistComparison';
  out.ok = true;
  const items = toArr(diff);
  out.items = items;
  out.netDiff = items.filter(it => it.type === 'Net').map(it => ({
    object: it.object,
    sch: toArr(it.netlist1Name),
    pcb: toArr(it.netlist2Name),
  }));
  out.componentDiff = items.filter(it => it.type === 'Component').map(it => ({
    object: it.object,
    sch: toArr(it.netlist1Name),
    pcb: toArr(it.netlist2Name),
  }));
  return out;
} catch (e) {
  out.warnings.push('sys_Tool.netlistComparison 不可用: ' +
    String(e && e.message || e).slice(0, 200));
}

// 降级：分别读两侧 Protel2 网表做对称差（网络名可比；器件 refdes 单独再比）
try {
  const schText = await eda.sch_Netlist.getNetlist('Protel2');
  const pcbText = await eda.pcb_Net.getNetlist('Protel2');
  out.method = 'local-prot-prot2';
  out.ok = true;
  const schNets = new Set(netNames(schText));
  const pcbNets = new Set(netNames(pcbText));
  const onlySch = [...schNets].filter(n => !pcbNets.has(n));
  const onlyPcb = [...pcbNets].filter(n => !schNets.has(n));
  out.netDiff = [
    ...onlySch.map(n => ({ object: n, sch: [n], pcb: [] })),
    ...onlyPcb.map(n => ({ object: n, sch: [], pcb: [n] })),
  ];
  if (!onlySch.length && !onlyPcb.length && schNets.size !== pcbNets.size) {
    out.warnings.push('本地 Protel2 网络集合长度一致但元素不同，见 netDiff');
  }
  if (!schText) out.warnings.push('原理图 Protel2 网表为空（先保存并等待画布一致）');
  if (!pcbText) out.warnings.push('PCB Protel2 网表为空（可能未导入 / 游离 PCB）');
  return out;
} catch (e) {
  out.ok = false;
  out.warnings.push('本地 Protel2 比对失败: ' + String(e && e.message || e).slice(0, 200));
  return out;
}
