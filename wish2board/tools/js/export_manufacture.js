// eda.export_manufacture —— 导出 Gerber / BOM / 坐标（制造文件三件套）。
// args: { kind: 'gerber' | 'bom' | 'pickplace' }
// 返回: { name, size }（文件对象元信息；内容按需另取）
const a = __CLI__.args;
let file = null;
if (a.kind === 'gerber') file = await eda.pcb_ManufactureData.getGerberFile();
else if (a.kind === 'bom') file = await eda.pcb_ManufactureData.getBomFile();
else if (a.kind === 'pickplace') file = await eda.pcb_ManufactureData.getPickAndPlaceFile();
else throw new Error('未知 kind: ' + a.kind);
if (!file) throw new Error('导出 ' + a.kind + ' 返回 undefined：工程未完成或无 PCB');
return { kind: a.kind, name: file.name, size: file.size };
