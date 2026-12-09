"""补探：最小闭环器件的精确引脚表 + 1uF 0603 陶瓷电容候选。"""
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
OUT = Path(f"C:/w2b-run/minloop-pins2-{STAMP}")
OUT.mkdir(parents=True, exist_ok=True)
cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
info = s.ensure_project(f"W2B-Pins2-{STAMP}")
lib.session_id = s.session_id
print("工程:", info.get("projectUuid"), flush=True)

# guard() 只认「本会话 search 过的候选」，所以每个编号都要先实查再放置
PARTS: list[tuple[str, str]] = [
    ("C485517", "TLV75733PDBVR"),      # LDO +5V -> 3V3
    ("C131913", "INA199A2DCKR"),       # 电流检测放大器
    ("C7436384", "10mΩ 2512"),         # 采样电阻
    ("C883134", "BSMD1206-200-6V"),    # 保险丝
    ("C2985633", "SMF5.0CA"),          # TVS
    ("C466771", "1uF 0603 X5R"),       # LDO 输入输出 1uF
    ("C5123587", "5.1k 0603"),         # CC 下拉
    ("C2912579", "100k 0603 1%"),      # 电压分压上臂
    ("C2904521", "4.7k 0603"),         # I2C 上拉
    ("C1853149", "12pF 0603"),         # 晶振负载电容
    ("C56174830", "100nF 0603"),       # 去耦
    ("C5123581", "10k 0603 1%"),       # 通用 10k
    ("C165948", "TYPE-C-31-M-12"),     # Type-C 输入 16P
    ("C456018", "AF 90 WJDG"),         # USB-A 母座输出
    ("C8734", "STM32F103C8T6"),        # MCU
    ("C42448903", "8MHz 无源晶振"),
    ("C393942", "TS24CA"),
    ("C492403", "HDR-M-2.54_1x4"),
]

report: dict = {"parts": {}, "cap_search": {}}
for kw in ["1uF 0603 X5R", "1uF 0603 陶瓷", "105 0603", "1uF 10V 0603", "1uF 0603"]:
    try:
        cands = lib.search(kw, limit=6).get("candidates") or []
        report["cap_search"][kw] = [{"lcsc": c.get("lcsc_id"), "name": c.get("name"),
                                     "package": c.get("package")} for c in cands]
        print(f"[CAP] {kw}: {len(cands)} 候选", flush=True)
        for c in cands[:4]:
            print(f"    {c.get('lcsc_id')} | {str(c.get('name'))[:54]} | {c.get('package')}",
                  flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[CAP FAIL] {kw}: {exc}", flush=True)

for lcsc, kw in PARTS:
    try:
        lib.search(kw, limit=8)          # 闸 1：实查 → 候选进白名单
        p = s.place_component(lib, lcsc) # 闸 3：guard 通过才能放置
        ref = p.get("designator")
        pins = s.pin_table(ref)["pins"]
        brief = [{"pinNumber": x.get("pinNumber"), "pinName": x.get("pinName"),
                  "side": x.get("side")} for x in pins]
        report["parts"][lcsc] = {"ref": ref, "pins": brief}
        print(f"[PIN] {lcsc:<12} {ref:<8} {len(brief):>2} 脚: " +
              ", ".join(f"{x['pinNumber']}:{x['pinName']}" for x in brief[:30]), flush=True)
    except Exception as exc:  # noqa: BLE001
        report["parts"][lcsc] = {"error": str(exc)[:300]}
        print(f"[PIN FAIL] {lcsc}: {str(exc)[:200]}", flush=True)

path = ROOT / "docs" / "evidence" / f"minloop-pins2-{STAMP}.json"
path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print("写入:", path, flush=True)
