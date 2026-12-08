// eda.get_netlist —— 画布级网表读取（规则引擎输入源）。
// args: { type? }（'JLCEDA' 默认 JSON / 'Protel2' 按网络分组文本）
// 返回: { type, text }
// 官方 remarks：JLCEDA 返回 JSON（连接在 components[].pins，无顶层 nets）；
// Protel2 是按网络分组的文本；两者字段集合不同，不能互当同一份数据解析。
const a = __CLI__.args || {};
const type = a.type || 'JLCEDA';
const text = await eda.sch_Netlist.getNetlist(type);
if (typeof text !== 'string') throw new Error('getNetlist 返回非字符串: ' + typeof text);
if (!text) throw new Error('getNetlist 返回空串：工程内取不到网表（先 save + 画布一致性等待）');
return { type, text };
