// eda.sch_drc —— 原理图 DRC（SCH 层，区别于 pcb_Drc 的 PCB DRC）
// 返回结构化结果供硬闸门使用；官方 sch_Drc.check(strict, silent, verbose) 返回警告数组
const res = await eda.sch_Drc.check(true, false, true);
const list = Array.isArray(res) ? res : [];
const counts = {};
for (const e of list) {
  const k = String(e.type || '?') + ':' + String(e.rule || '?');
  counts[k] = (counts[k] || 0) + 1;
}
return {
  passed: list.length === 0,
  total: list.length,
  counts,
  fatal: list.filter(e => e.type === 'fatalError').length,
  errors: list.slice(0, 60),
};
