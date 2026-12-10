// fix-q1-v4.js —— Q1 修复终局：按 pid 删持久化合并组 f7e99ac…，重建分离 E/C 桩。
// 认知链（全部实测）：
//   - v1 创建的 (480,280)-(480,340) 合并组已持久化，pid=f7e99ac11752975b 跨会话稳定；
//   - 后续 create 端点落在该组上 → 自动并组返回同一 pid，net 被组网络（VBAT）吞掉；
//   - getAll() 只返回本会话图元 → 之前按「当前会话扫描」删不到它，必须直接按 pid 删。
// 前置状态：老 VBAT 符号(480,300) 已删；新 VBAT 符号(480,340)=f489e0bca3630587 在位。
// 重建：E 桩 (480,280)→(480,260) 带 LED_DRV（独立组）；C 桩 (480,320)→(480,340) 无 net（落点=新符号锚点，跟随 VBAT）。
// args: { projectUuid, schematicName, pageName, mergedPid }
const a = __CLI__.args;
const IDENT = { projectId: a.projectUuid, schematicName: a.schematicName, pageName: a.pageName };
const out = { fix: {} };

// ---- ① 按 pid 删持久化合并组 ----
try {
  await eda.sch_PrimitiveWire.delete([a.mergedPid]);
  out.fix.deletedMerged = a.mergedPid;
} catch (e) { out.fix.deleteErr = String(e && e.message || e).slice(0, 200); }

// ---- ② 复核删除：get 该 pid 应该不存在 ----
try {
  const w = await eda.sch_PrimitiveWire.get(a.mergedPid);
  out.fix.afterDeleteGet = w ? 'still-exists' : 'gone';
} catch (e) { out.fix.afterDeleteGet = 'gone(err:' + String(e && e.message || e).slice(0, 80) + ')'; }

// ---- ③ 重建 E 桩（向上，LED_DRV，独立组）----
try {
  const e = await eda.sch_PrimitiveWire.create([[480, 280, 480, 260]], 'LED_DRV');
  out.fix.eStub = { pid: e && e.getState_PrimitiveId(), net: e && e.getState_Net() };
} catch (err) { out.fix.eStubErr = String(err && err.message || err).slice(0, 200); }

// ---- ④ 重建 C 桩（向下到新 VBAT 符号锚点，无 net）----
try {
  const c = await eda.sch_PrimitiveWire.create([[480, 320, 480, 340]], null);
  out.fix.cStub = { pid: c && c.getState_PrimitiveId(), net: c && c.getState_Net() };
} catch (err) { out.fix.cStubErr = String(err && err.message || err).slice(0, 200); }

// ---- ⑤ save + consistent + 网表复核 ----
try { out.fix.save = await eda.sch_Document.save(); } catch (e) { out.fix.saveErr = String(e).slice(0, 120); }
if (out.fix.save === undefined) out.fix.save = true;
try { out.fix.consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }); }
catch (e) { out.fix.consistentErr = String(e).slice(0, 120); }

try {
  const t = await eda.sch_Netlist.getNetlist('Protel2');
  const nets = {};
  let cur = null;
  const lines = t.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() === '(') {
      const cand = (lines[i + 1] || '').trim();
      if (cand && !/^\)/.test(cand)) { cur = cand; nets[cur] = []; continue; }
    }
    if (cur && lines[i].trim() === ')') { cur = null; continue; }
    if (cur) {
      const m = lines[i].trim().match(/^(\S+?)-(\S+)\s/);
      if (m) nets[cur].push(m[1] + '-' + m[2]);
    }
  }
  out.netlist = { netCount: Object.keys(nets).length,
                  ledDrv: nets['LED_DRV'] || null,
                  vbatHasQ1: (nets['VBAT'] || []).filter(p => p.startsWith('Q1')) };
} catch (e) { out.netErr = String(e && e.message || e).slice(0, 150); }

return out;
