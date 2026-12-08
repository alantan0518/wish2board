// eda.run_drc —— 跑 DRC（严格模式、不弹窗、含详细错误）。
// 返回: { passed, errors }
const res = await eda.pcb_Drc.check(true, false, true);
// 官方：includeVerboseError=true 时返回值始终为数组（错误列表）；boolean 表示通过与否
if (Array.isArray(res)) return { passed: res.length === 0, errors: res };
return { passed: res === true, errors: [] };
