// eda.ensure_pcb —— 确保工程内有 PCB（幂等：优先复用 data 树里的 PCB1）。
// args: { projectUuid, pcbName }
// 返回: { pcbUuid, pcbName, boardName, created }
// 实测纠正（2026-12-08）：createProject 后 Board1 已自动带 PCB1（与 Schematic1 同理）；
// createPcb 的 remarks 警告：不指定 boardName 会产生游离 PCB、多出一块 Board，
// 后续按名称选原理图/PCB 会命中错误对象 —— 故一律复用 data 树，不主动 createPcb。
const a = __CLI__.args;
const info = await eda.dmt_Project.getCurrentProjectInfo();
if (!info || info.uuid !== a.projectUuid) throw new Error('当前工程不是目标（先 open_project）');
for (const board of (info.data || [])) {
  if (board.pcb && board.pcb.uuid) {
    return { pcbUuid: board.pcb.uuid, pcbName: board.pcb.name, boardName: board.name, created: false };
  }
}
// 确实没有才创建（带 boardName 防游离）
const pcbUuid = await eda.dmt_Pcb.createPcb(a.boardName || 'Board1');
if (!pcbUuid) throw new Error('createPcb 返回空 uuid');
// 回读 parentBoardName 验证归属（remarks 强制要求）
let pcbInfo = null;
for (let i = 0; i < 8; i++) {
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-pcb-' + Math.random(), 800, r));
  pcbInfo = await eda.dmt_Pcb.getPcbInfo(pcbUuid);
  if (pcbInfo && pcbInfo.parentBoardName) break;
}
if (!pcbInfo || !pcbInfo.parentBoardName) {
  throw new Error('createPcb 后回读 parentBoardName 为空：游离 PCB，禁止继续（会多出一块 Board）');
}
return { pcbUuid, pcbName: pcbInfo.name || a.pcbName, boardName: pcbInfo.parentBoardName, created: true };
