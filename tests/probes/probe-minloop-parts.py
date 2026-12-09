"""探查：USB 简易电流表「最小可用闭环」所需器件能否实查 + 放置 + 读引脚表。

按 1.pdf 真实 BOM：Type-C 输入 / F1+TVS / TLV75733PDBVR LDO(+5V→3V3) /
10mΩ 采样 / INA199 / LMV321 参考 / 电压分压 / STM32F103C8T6 MCU 最小系统 /
USB-A 母座输出(IN-) / 晶振 / SWD / OLED 接口 + 上拉 / 按键。
只做能力探查，不改产品代码。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from wish2board.config import Config                        # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient   # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-MinLoopProbe-{STAMP}"
OUT = Path(f"C:/w2b-run/minloop-probe-{STAMP}")
OUT.mkdir(parents=True, exist_ok=True)

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
info = s.ensure_project(PROJ)
lib.session_id = s.session_id
print("工程:", PROJ, info.get("projectUuid"), flush=True)

# (关键词组, 是否需要读引脚表)
TARGETS: list[tuple[list[str], bool]] = [
    (["TLV75733PDBVR", "TLV75733", "3.3V LDO SOT-23-5", "AMS1117-3.3"], True),
    (["STM32F103C8T6", "STM32F103C8"], True),
    (["TYPE-C 16PIN 2MD", "Type-C 16P 母座", "USB-C 16P", "TYPE-C-31-M-12"], True),
    (["AF 90 WJDG", "USB Type-A 母座 90", "USB-A 母座 4P", "USB2.0 母座"], True),
    (["8MHz 晶振 3225", "8MHz 无源晶振", "Crystal 8MHz"], True),
    (["12pF 0603", "1uF 0603", "100nF 0603"], False),
    (["5.1k 0603", "100k 0603 1%", "4.7k 0603", "10k 0603 1%"], False),
    (["TS24CA", "轻触开关 4脚", "6x6 轻触开关", "按键开关 SMD"], True),
    (["HDR-M-2.54_1x4", "2.54 1x4 排针", "2.54-1*4P 排母"], True),
    (["BSMD1206-200-6V", "1206 自恢复保险丝", "SMF5.0CA"], False),
    (["LMV321", "INA199A2DCKR", "10mΩ 2512"], True),
]

report: dict = {"project": PROJ, "search": {}, "placements": []}

for kws, need_pins in TARGETS:
    for kw in kws:
        try:
            r = lib.search(kw, limit=6)
            cands = r.get("candidates") or []
            report["search"].setdefault(kw, [])
            report["search"][kw] = [
                {"lcsc": c.get("lcsc_id"), "name": c.get("name"),
                 "package": c.get("package")}
                for c in cands
            ]
            print(f"\n[SEARCH] {kw}: {len(cands)} 候选", flush=True)
            for c in cands[:5]:
                print(f"    {c.get('lcsc_id')} | {str(c.get('name'))[:58]} | {c.get('package')}",
                      flush=True)
            cand = next((c for c in cands
                         if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")), None)
            if not cand or not need_pins:
                continue
            try:
                p = s.place_component(lib, cand["lcsc_id"])
                ref = p.get("designator")
                tbl = s.pin_table(ref)["pins"]
                brief = [{"pinNumber": x.get("pinNumber"), "pinName": x.get("pinName"),
                          "side": x.get("side")} for x in tbl]
                report["placements"].append({"kw": kw, "lcsc": cand["lcsc_id"],
                                             "ref": ref, "ok": True, "pin_count": len(tbl),
                                             "pins": brief})
                print(f"    [PLACE OK] {ref} <- {cand['lcsc_id']}，{len(tbl)} 脚", flush=True)
                print("      引脚:", ", ".join(f"{x['pinNumber']}:{x['pinName']}"
                                          for x in brief[:24]), flush=True)
                if len(brief) > 24:
                    print("      ... 其余:", ", ".join(f"{x['pinNumber']}:{x['pinName']}"
                                                   for x in brief[24:48]), flush=True)
            except Exception as exc:  # noqa: BLE001
                report["placements"].append({"kw": kw, "lcsc": cand["lcsc_id"],
                                             "ok": False, "error": str(exc)[:260]})
                print(f"    [PLACE FAIL] {str(exc)[:220]}", flush=True)
            break   # 该组关键词命中即停，避免重复放置
        except Exception as exc:  # noqa: BLE001
            report["search"][kw] = [{"error": str(exc)[:200]}]
            print(f"[SEARCH FAIL] {kw}: {exc}", flush=True)

path = ROOT / "docs" / "evidence" / f"minloop-parts-probe-{STAMP}.json"
path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")
print("\n==== 探查写入:", path, "====", flush=True)
ok = [p for p in report["placements"] if p["ok"]]
print("可放置器件:", len(ok), "/", len(report["placements"]), flush=True)
for p in ok:
    print(f"  {p['kw']:<24} {p['lcsc']:<12} {p['ref']:<6} {p['pin_count']} 脚", flush=True)
