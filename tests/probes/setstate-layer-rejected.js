// Round 7：层系统核实 + "铜层建线→modify改层" 绕过法 + Region 试参
const out = { layers: [], modifyTest: [], regionTest: [], readback: [] };

// ---------- 1. 全部层的真实定义（id / name / type） ----------
try {
  const ls = await eda.pcb_Layer.getAllLayers();
  const arr = Array.isArray(ls) ? ls : (ls && (ls.items || ls.layers)) || (ls ? [ls] : []);
  out.layers = arr.map(l => ({
    id: l.id ?? l.layerId ?? l.value,
    name: l.name,
    type: l.type ?? l.layerType,
    keys: Object.keys(l).slice(0, 12)
  }));
  out.layersRawSample = JSON.stringify(arr.slice(0, 3)).slice(0, 600);
} catch (e) { out.layersErr = String(e.message).slice(0, 200); }

// ---------- 2. 铜层建一条线，读回看它存的 layer 值到底是什么 ----------
let testPid = null;
try {
  const r = await eda.pcb_PrimitiveLine.create(1, 1, 0, 0, 500, 0, 10, false);
  testPid = r && (r.primitiveId || r.id || (r.result && r.result.primitiveId));
  out.modifyTest.push({ step: 'createCopper', ok: true, pid: testPid, raw: JSON.stringify(r).slice(0, 200) });
} catch (e) { out.modifyTest.push({ step: 'createCopper', ok: false, err: String(e.message).slice(0, 150) }); }

// 读回这条线，看 layer 字段真实值与字段名
if (testPid) {
  try {
    const g = await eda.pcb_PrimitiveLine.get(testPid);
    out.readback.push({ step: 'getCreated', raw: JSON.stringify(g).slice(0, 400) });
  } catch (e) { out.readback.push({ step: 'getCreated', err: String(e.message).slice(0, 150) }); }
}

// ---------- 3. modify 把这条线的 layer 改成 11（板框层） ----------
if (testPid) {
  // 先看 modify 签名
  try { out.modifyTest.push({ step: 'modifySig', sig: eda.pcb_PrimitiveLine.modify.toString().slice(0, 400) }); } catch (e) { }
  const layerCandidates = [11, 'BoardOutline', 'OUTLINE', 'outline'];
  for (const lc of layerCandidates) {
    try {
      let r;
      // modify 常见形态：modify(pid, {字段}) 或 modify(pid, layer, ...)
      r = await eda.pcb_PrimitiveLine.modify(testPid, { layer: lc, layerId: lc });
      out.modifyTest.push({ step: 'modify', layer: String(lc), ok: true, r: JSON.stringify(r).slice(0, 200) });
      // 读回验证
      const g = await eda.pcb_PrimitiveLine.get(testPid);
      out.modifyTest.push({ step: 'verify', layer: String(lc), now: JSON.stringify(g).slice(0, 250) });
      break; // 成功就停
    } catch (e) {
      out.modifyTest.push({ step: 'modify', layer: String(lc), ok: false, err: String(e.message).slice(0, 150) });
    }
  }
}

// ---------- 4. 检查板框是否已出现 ----------
try {
  const bl = await eda.pcb_Primitive.getPrimitiveBoardLine();
  out.boardLineAfterModify = bl ? JSON.stringify(bl).slice(0, 400) : null;
} catch (e) { out.boardLineErr = String(e.message).slice(0, 150); }

// ---------- 5. Region.create 试参（可能用于定义板区） ----------
try { out.regionTest.push({ sig: eda.pcb_PrimitiveRegion.create.toString().slice(0, 350) }); } catch (e) { }
try {
  // Region 常见：create(layer, points/net, ...) —— 用多边形点列试
  const rr = await eda.pcb_PrimitiveRegion.create(11, [[0,0],[2000,0],[2000,1500],[0,1500]]);
  out.regionTest.push({ step: 'create2arg', ok: true, r: JSON.stringify(rr).slice(0, 200) });
} catch (e) { out.regionTest.push({ step: 'create2arg', ok: false, err: String(e.message).slice(0, 150) }); }

// ---------- 6. 清理测试线 ----------
if (testPid) {
  try { await eda.pcb_PrimitiveLine.delete(testPid); out.cleanup = 'deleted ' + testPid; }
  catch (e) { out.cleanupErr = String(e.message).slice(0, 100); }
}

return out;
