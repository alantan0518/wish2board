// eda.wait_consistent —— 画布一致性等待（网表/DRC 读取前必须调用）。
// args: { timeoutMs? }
// 返回: { ok, timeout, elapsedMs }
// 铁律：timeout=true 时 throw —— 画布没收敛就读网表会拿到旧数据，误判后死循环。
const a = __CLI__.args || {};
const res = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: a.timeoutMs || 30000 });
if (!res) throw new Error('waitForAllDocsConsistent 返回空');
if (res.timeout) throw new Error('画布一致性等待超时（' + (a.timeoutMs || 30000) + 'ms）：文档未收敛，禁止读取网表/DRC');
return { ok: res.ok, timeout: res.timeout, elapsedMs: res.endTime - res.startTime };
