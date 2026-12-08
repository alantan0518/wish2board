"""诊断 PCB 自动布线 0/N 失败的根因（2026-12-08）。

背景：首跑 555 呼吸灯，autoLayout success:true（4/4 器件布局成功），
但 autoRouting success:false、successNetsCount 0/8。冒烟测试同样 0/2。
需要拿真实失败原因，不猜。

探测项：
  1. getAutoJobLog / getAutoJobStatus —— 布线任务日志
  2. getRatlines —— 飞线（未布通的连接）
  3. getAutoRoutingUserConfig —— 布线器配置（层/规则）
  4. 板框状态：zoomToBoardOutline 能否工作、BoardOutline 图元是否存在
  5. 已布图元统计：走线/过孔/器件数量
运行：python tests/diag_autoroute.py <projectUuid> [pcbUuid]
     不带参数则新建最小工程复现。
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wish2board.config import Config      # noqa: E402
from wish2board.tools import EDAClient    # noqa: E402
from wish2board.tools.write import EdaWriter  # noqa: E402

DIAG_JS = """
const a = __CLI__.args || {};
const out = {};

// 1 布线任务日志与状态
for (const m of ['getAutoJobStatus', 'getAutoJobLog']) {
  try { out[m] = await eda.pcb_Document[m](); }
  catch (e) { out[m] = 'ERR: ' + e.message; }
}

// 2 飞线（未布通连接）
try {
  const r = await eda.pcb_Document.getRatlines();
  out.ratlines = Array.isArray(r) ? { count: r.length, sample: r.slice(0, 4) } : r;
} catch (e) { out.ratlines = 'ERR: ' + e.message; }

// 3 布线器配置
try { out.autoRoutingConfig = await eda.pcb_Document.getAutoRoutingUserConfig(); }
catch (e) { out.autoRoutingConfig = 'ERR: ' + e.message; }

// 4 板框：zoomToBoardOutline 试探 + 图元统计
try { out.zoomToBoardOutline = await eda.pcb_Document.zoomToBoardOutline(); }
catch (e) { out.zoomToBoardOutline = 'ERR: ' + e.message; }

// 5 探测 PCB 源数据级 API 是否存在（板框图元读取）
out.pcb_classes = {};
for (const cls of Object.keys(eda).filter(k => k.startsWith('pcb_'))) {
  out.pcb_classes[cls] = true;
}

// 6 板框/走线/过孔图元数量（Source API 的 get 系列）
const counts = {};
for (const cls of ['pcb_SourcePrimitiveTrack', 'pcb_SourcePrimitiveVia',
                   'pcb_SourcePrimitiveComponent', 'pcb_SourcePrimitiveBoardOutline',
                   'pcb_SourcePrimitiveSolidRegion']) {
  if (!eda[cls] || typeof eda[cls].get !== 'function') { counts[cls] = 'no get()'; continue; }
  try {
    const g = await eda[cls].get(a.primitiveQuery || {});
    counts[cls] = Array.isArray(g) ? g.length : JSON.stringify(g).slice(0, 120);
  } catch (e) { counts[cls] = 'ERR: ' + e.message.slice(0, 100); }
}
out.primitive_counts = counts;

return out;
"""


def main() -> int:
    cfg = Config.load()
    eda = EDAClient(cfg)
    sessions = [s for s in (eda.session_list().get("value") or [])
                if s.get("headless") and s.get("status") == "alive"]
    if sessions:
        sid = sessions[0]["sessionId"]
    else:
        sid = (eda.raw(["open", "--headless", "true"]).get("value") or {})["sessionId"]
        eda.barrier(2.0)
    w = EdaWriter(eda, sid)

    if len(sys.argv) > 1:
        proj_uuid = sys.argv[1]
        print(f"== 诊断既有工程 {proj_uuid} ==")
        w.open_project(proj_uuid)
    else:
        # 最小复现：两个电阻串成一条线 → 导入 PCB → 布线 → 看日志
        stamp = time.strftime("%H%M%S")
        print("== 新建最小复现工程 ==")
        proj = w.ensure_project(f"W2B-DiagRoute-{stamp}")
        proj_uuid = proj["projectUuid"]
        w.open_project(proj_uuid)
        sch = w.ensure_schematic(proj_uuid, "Schematic1")
        w.open_project(proj_uuid, document_uuid=sch["pageUuid"])
        dev = w.search_device("NE555", page_size=3)
        real = [d for d in dev if str(d.get("supplierId", "")).startswith("C")
                and not str(d["supplierId"]).startswith("C99")]
        assert real, "无真编号 NE555"
        c1 = w.place_component(proj_uuid, "Schematic1", sch["pageName"],
                               real[0]["libraryUuid"], real[0]["name"], 200, 150)
        c2 = w.place_component(proj_uuid, "Schematic1", sch["pageName"],
                               real[0]["libraryUuid"], real[0]["name"], 500, 150)
        print(f"  放置 {c1.get('designator')} / {c2.get('designator')}")
        p1 = w.get_pin_geometry(proj_uuid, "Schematic1", sch["pageName"], c1["primitiveId"])
        p2 = w.get_pin_geometry(proj_uuid, "Schematic1", sch["pageName"], c2["primitiveId"])
        a, b = p1[0], p2[0]
        mid = (a["x"] + b["x"]) / 2
        w.add_wire(proj_uuid, "Schematic1", sch["pageName"],
                   [[a["x"], a["y"]], [mid, a["y"]], [mid, b["y"]], [b["x"], b["y"]]],
                   net="DIAG_NET")
        w.save_schematic()
        pcb = w.ensure_pcb(proj_uuid)
        w.open_project(proj_uuid, document_uuid=pcb["pcbUuid"])
        print("  导入变更 + 布局 + 布线…")
        res = w.pcb_sync_route(sch["schematicUuid"])
        print("  importChanges/layout/routing =", json.dumps(res, ensure_ascii=False)[:400])

    # 激活 PCB 文档后诊断
    print("\n== PCB 侧诊断 ==")
    f = Path(tempfile.gettempdir()) / "w2b_diag_autoroute.js"
    f.write_text(DIAG_JS, encoding="utf-8")
    r = eda.run_js(sid, f, {}, 120000)
    v = r.get("value") or {}
    out_path = Path(__file__).resolve().parents[1] / "run" / "diag-autoroute.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(v, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8")
    print(f"完整诊断已落盘：{out_path}")
    # 摘要打印（飞线只打数量）
    brief = dict(v)
    if isinstance(brief.get("ratlines"), dict):
        items = brief["ratlines"].get("items") or []
        brief["ratlines"] = {"count": len(items),
                             "nets": sorted({i.get("net") for i in items})}
    print(json.dumps(brief, ensure_ascii=False, indent=2, default=str)[:3500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
