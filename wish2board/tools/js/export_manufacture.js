// eda.export_manufacture —— 导出 Gerber / BOM / 坐标（制造三件套）。
// args: { kind: 'gerber'|'bom'|'pickplace', withContent?: bool }
// 返回: { kind, name, size, b64? }
// 实测 2026-12-08：
//   1. 制造导出要求 PCB 文档激活（原理图激活时 getXxxFile 返回 null）
//   2. 沙箱无 require('fs')，File 内容只能 arrayBuffer → 分段 btoa → stdout 回传
//   3. 分段 8192 字节防 String.fromCharCode 参数爆栈
const a = __CLI__.args;
let file = null;
if (a.kind === 'gerber') file = await eda.pcb_ManufactureData.getGerberFile();
else if (a.kind === 'bom') file = await eda.pcb_ManufactureData.getBomFile();
else if (a.kind === 'pickplace') file = await eda.pcb_ManufactureData.getPickAndPlaceFile();
else throw new Error('未知 kind: ' + a.kind);
if (!file) throw new Error('导出 ' + a.kind + ' 返回 null：PCB 文档可能未激活或工程未完成');
const out = { kind: a.kind, name: file.name, size: file.size };
if (a.withContent !== false) {
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let binary = '';
  const chunk = 8192;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  out.b64 = btoa(binary);
}
return out;
