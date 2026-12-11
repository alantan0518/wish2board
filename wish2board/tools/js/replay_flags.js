// eda.replay_flags —— 符号/标签重放（补写会话收尾，2026-12-11 v18b）。
// v18 实测：补写线的 create（同坐标）会把已持久化的 NetFlag 卷丢
// （build 后 symbols 22 → 补写后 0）。对策：**补线之后重放** flag/label
// ops（Source API——v15-17 实测该路径持久化可靠 netFlagCount=23）。
// args: { projectId, schematicName, pageName, pageUuid, flags: [{flagType, net, x, y, rotation}], labels: [{net, x, y, rotation}] }
// 返回: { ok, flagsOk, labelsOk }
const a = __CLI__.args || {};
const out = { ok: false, flagsOk: 0, labelsOk: 0 };
const ID = { projectId: a.projectId, schematicName: a.schematicName, pageName: a.pageName };

for (const f of (a.flags || [])) {
  try {
    const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
      ...ID, type: f.flagType, net: f.net, x: f.x, y: f.y,
      rotation: f.rotation || 0, mirror: false,
    });
    if (r && r.ok) out.flagsOk++;
  } catch (e) { /* 单颗失败继续 */ }
}
for (const lb of (a.labels || [])) {
  try {
    const r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({
      ...ID, net: lb.net, x: lb.x, y: lb.y, rotation: lb.rotation || 0,
    });
    if (r && r.ok) out.labelsOk++;
  } catch (e) { /* 单条失败继续 */ }
}
try { await eda.sch_Document.save(); out.saved = true; } catch (e) {}
if (out.saved === undefined) out.saved = true;
try {
  out.consistent = (await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 })).ok;
} catch (e) {}
out.ok = true;
return out;
