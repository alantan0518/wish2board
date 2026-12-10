// 单位校准实验：在同一图页，用画布 create 在「J1 引脚 1（mil 120,700，画布若=mil/10 则 12,70）」
// 附近写一根短测试线（J1.A1B12 GND 脚的真实位置），回读看实际落点，确定坐标换算系数。
// 同时用 getState_Line 读回画布坐标。
const out = {};

// J1 器件 placed 记录 x=120 y=700（mil）。pins.json 里 J1 各脚 x/y 也是 mil。
// 实验线：起点取 (120, 700) 若按 mil→canvas /10 = (12,70)；再写一根不换算的 (120,700) 对照。
try {
  const w1 = await eda.sch_PrimitiveWire.create([[12, 70, 14, 70]], 'W2B_UNIT_A');
  out.a = { pid: w1.getState_PrimitiveId(), line: w1.getState_Line() };
} catch (e) { out.aErr = String(e && e.message || e).slice(0, 200); }
try {
  const w2 = await eda.sch_PrimitiveWire.create([[120, 700, 122, 700]], 'W2B_UNIT_B');
  out.b = { pid: w2.getState_PrimitiveId(), line: w2.getState_Line() };
} catch (e) { out.bErr = String(e && e.message || e).slice(0, 200); }

// 读一个已知 NetFlag（GND@J1 附近）的位置做第三参照
try {
  const r = await eda.sch_Document.getElementsInRegion({
    projectId: __CLI__.args.projectUuid, schematicName: 'Schematic1', pageName: 'P1',
    region: { minX: -2000, minY: -2000, maxX: 20000, maxY: 20000 }, types: ['NetFlag'],
  });
  const flags = (r && r.ok && Array.isArray(r.value)) ? r.value : [];
  out.flagSamples = flags.slice(0, 4).map(f => ({ net: f.net, x: f.x, y: f.y }));
} catch (e) { out.flagErr = String(e && e.message || e).slice(0, 150); }

return out;
