// eda.set_no_connect —— 给未使用引脚打 X（No-Connect 属性）
// args: { projectId, schematicName, pageName, primitiveId, pinIds: [], noConnect? }
// 官方 BETA（v4.1.116+）：No-Connect 是引脚属性，不是独立图元；写后需约 1s 异步生效
const a = __CLI__.args;
const out = { set: [], failed: [], total: (a.pinIds || []).length };
for (const pinId of (a.pinIds || [])) {
  try {
    const r = await eda.sch_SourcePin.setNoConnect({
      projectId: a.projectId,
      schematicName: a.schematicName,
      pageName: a.pageName,
      primitiveId: a.primitiveId,
      pinId: pinId,
      noConnect: a.noConnect !== false,
    });
    if (r && r.ok) out.set.push(pinId);
    else out.failed.push({ pinId, raw: JSON.stringify(r).slice(0, 220) });
  } catch (e) {
    out.failed.push({ pinId, err: String(e && e.message || e).slice(0, 180) });
  }
}
return out;
