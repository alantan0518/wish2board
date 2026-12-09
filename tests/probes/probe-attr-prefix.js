// 第三轮：验证 ATTRMATCHCODE 是否由「位号前缀与库默认不匹配」引起
const a = __CLI__.args;
const P = a.projectUuid, S = 'Schematic1', PG = 'P1';
const targets = a.targets || [];   // [{id, designator}]
const out = { rounds: {}, errors: [] };
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-am3-' + Math.random(), ms, r));
const drc = async () => { try { return JSON.stringify(await eda.sch_Drc.check(true, false, true)).slice(0, 900); } catch (e) { return 'ERR ' + String(e && e.message || e).slice(0, 160); } };

const variants = [
  ['prefix_H', (d) => d.replace(/^J/, 'H')],
  ['prefix_P', (d) => d.replace(/^J/, 'P')],
  ['prefix_CN', (d) => d.replace(/^J/, 'CN')],
  ['prefix_J_restore', (d) => d.replace(/^(H|P|CN)/, 'J')],
];
for (const [label, fn] of variants) {
  const rec = { updates: [], drc: null };
  for (const t of targets) {
    try {
      const newRef = fn(t.designator);
      const r = await eda.sch_SourcePrimitiveComponent.update({
        projectId: P, schematicName: S, pageName: PG, primitiveId: t.id, designator: newRef,
      });
      rec.updates.push(t.designator + '->' + newRef + ':' + JSON.stringify(r).slice(0, 70));
    } catch (e) { rec.updates.push(t.designator + ':ERR ' + String(e && e.message || e).slice(0, 120)); }
  }
  await sleep(1600);
  rec.drc = await drc();
  out.rounds[label] = rec;
  if (rec.drc === '[]' || rec.drc === 'true') { out.winner = label; break; }
}
return out;
