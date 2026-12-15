// eda.move_pcb_components —— PCB 器件移动/自动散开重叠（ASM-001 修复路径）。
// 模式：
//   A. 指定移动：args.moves = [{designator, x?, y?, dx?, dy?}]
//   B. 自动散开（默认）：查全部器件 bbox → 重叠对依次推开（保持板框内）
// 机制：pcb_PrimitiveComponent.getAll() 拿图元 → modify(pid, {x,y}) 移动
//（doc 实证：modify 后须 get() 回读）→ 保存 → 复查重叠数。
// args: { pcbUuid, moves?: [...], autoSpread?: true, marginMil?: 100 }
// 返回: { ok, moved: n, overlapsBefore, overlapsAfter, detail: [...] }
const a = __CLI__.args || {};
const out = { ok: false, moved: 0, detail: [] };

// ---- 激活 ----
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
let ready = false;
for (let i = 0; i < 12 && !ready; i++) {
  ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000) === true;
  if (!ready) await new Promise(r => eda.sys_Timer.setTimeoutTimer('w2b-mv-' + i, 3000, r));
}
if (!ready) throw new Error('PCB 画布未 ready');

const arr = v => Array.isArray(v) ? v : (v && Array.isArray(v.items) ? v.items : []);
const overlap = (b1, b2) => !(b1.maxX <= b2.minX || b2.maxX <= b1.minX ||
                              b1.maxY <= b2.minY || b2.maxY <= b1.minY);

async function countOverlaps(comps) {
  const boxes = [];
  for (const c of comps) {
    try {
      const b = await eda.pcb_Primitive.getPrimitivesBBox([c.primitiveId]);
      if (b) boxes.push({ id: c.primitiveId, des: c.designator, box: b });
    } catch (e) { /* 单件失败跳过 */ }
  }
  let n = 0;
  const pairs = [];
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      if (overlap(boxes[i].box, boxes[j].box)) { n++; pairs.push(boxes[i].des + '~' + boxes[j].des); }
    }
  }
  return { n, pairs, boxes };
}

const comps0 = arr(await eda.pcb_PrimitiveComponent.getAll());
const before = await countOverlaps(comps0);
out.overlapsBefore = before.n;
out.overlapPairs = before.pairs.slice(0, 10);

// ---- A. 指定移动模式 ----
if (Array.isArray(a.moves) && a.moves.length) {
  for (const m of a.moves) {
    const c = comps0.find(x => x.designator === m.designator);
    if (!c) { out.detail.push({ des: m.designator, err: '未找到' }); continue; }
    const nx = Number.isFinite(m.x) ? m.x : (Number.isFinite(m.dx) ? c.x + m.dx : c.x);
    const ny = Number.isFinite(m.y) ? m.y : (Number.isFinite(m.dy) ? c.y + m.dy : c.y);
    const r = await eda.pcb_PrimitiveComponent.modify(c.primitiveId, { x: nx, y: ny });
    out.moved++;
    out.detail.push({ des: m.designator, to: [nx, ny] });
  }
}

// ---- B. 自动散开模式 ----
if (a.autoSpread !== false && (!a.moves || !a.moves.length)) {
  // 板框（从 layer 11 polyline 读，同 pour.js）
  let rect = null;
  const pls = arr(await eda.pcb_PrimitivePolyline.getAll()).filter(p => p.layer === 11);
  for (const p of pls) {
    const s = p.polygon && p.polygon.polygon;
    if (Array.isArray(s) && s[0] === 'R' && Number(s[3]) > 0) {
      rect = { minX: Number(s[1]), maxY: Number(s[2]), W: Number(s[3]), H: Number(s[4]) };
      break;
    }
  }
  const MARGIN = Number.isFinite(a.marginMil) ? a.marginMil : 100;
  // 重叠对：把后一个沿 X 推出重叠区（保持在板框内）
  let moved = 0;
  let boxes = before.boxes;
  for (let round = 0; round < 4; round++) {
    let dirty = false;
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        if (!overlap(boxes[i].box, boxes[j].box)) continue;
        const b1 = boxes[i].box, b2 = boxes[j].box;
        // 推 j 到 i 右侧 + MARGIN
        const shift = b1.maxX + MARGIN - b2.minX;
        const comp = comps0.find(c => c.primitiveId === boxes[j].id);
        if (!comp) continue;
        let nx = comp.x + shift;
        // 板框右界约束（框内放不下就往下换行）
        if (rect && nx + (b2.maxX - b2.minX) > rect.minX + rect.W) {
          nx = rect.minX + MARGIN;
          const ny = comp.y + (b1.maxY - b2.minY) + MARGIN;
          await eda.pcb_PrimitiveComponent.modify(boxes[j].id, { x: nx, y: ny });
          moved++;
        } else {
          await eda.pcb_PrimitiveComponent.modify(boxes[j].id, { x: nx, y: comp.y });
          moved++;
        }
        dirty = true;
        const nb = await eda.pcb_Primitive.getPrimitivesBBox([boxes[j].id]);
        if (nb) boxes[j].box = nb;
      }
    }
    if (!dirty) break;
  }
  out.moved += moved;
}

// ---- 复查 + 保存 ----
try { await eda.pcb_Document.save(); out.saved = true; } catch (e) { out.saveErr = String(e).slice(0, 100); }
const comps1 = arr(await eda.pcb_PrimitiveComponent.getAll());
const after = await countOverlaps(comps1);
out.overlapsAfter = after.n;
out.overlapPairsAfter = after.pairs.slice(0, 8);
out.ok = true;
return out;
