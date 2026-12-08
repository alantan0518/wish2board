// eda.export_netlist —— 导出网表文件（规则引擎的输入源）。
// args: { fileName?, netlistType? }
// 返回: { name, size, text? }（File 对象；文本内容尽量回传供规则引擎解析）
const a = __CLI__.args;
// 可选参数条件传参（可选字段传 null 可能 PARAM_INVALID）
const file = (a.fileName || a.netlistType)
  ? await eda.pcb_ManufactureData.getNetlistFile(a.fileName, a.netlistType)
  : await eda.pcb_ManufactureData.getNetlistFile();
if (!file) throw new Error('getNetlistFile 返回 undefined：当前工程无 PCB 或网表为空');
let text = null;
try {
  if (typeof file.text === 'function') text = await file.text();
  else if (typeof file.text === 'string') text = file.text;
  else if (file.content) text = String(file.content);
} catch (e) { text = null; }
return { name: file.name, size: file.size, text };
