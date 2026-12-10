"""修复练习工程丢失的 62 根导线（2026-12-10）。

流程：
  1. 从 pins.json + NETMAP 重算 62 根导线（与原练习完全同源）；
  2. 自建会话写入（repair-wires-1210.js：save + waitForPersistReady + consistent）；
  3. 关闭会话（丢弃渲染层缓存）；
  4. 【关键】重新打开工程（新会话）→ 只读回读：导线数 ≥ 62、网表网络数 ≥ 15、
     netlistComparison 差异=0；
  5. 导出修复后的原理图 SVG/PNG 给用户看图验收；
  6. 结果落 run/repair-wires-1210.json（含跨会话验证证据）。

铁律：跨会话回读不过 = 修复失败，绝不谎报成功。
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "run"
OUT = RUN / "repair-wires-1210.json"
EVID = ROOT / "docs" / "evidence" / "repair-wires-1210"
CLI = "lceda-pro"

PROJECT_UUID = "66a4ea5d22f84ba4a77598826bac7f7b"
SCH_NAME = "Schematic1"
PAGE_NAME = "P1"
PAGE_UUID = "5f5ecd5112d1feae"
SCH_UUID = "5c14a21be3f593af"
PCB_UUID = "841b15f0733f41d2"

# 与原练习同源的 NETMAP（run/skill-exercise-1210.py:64-89）
NETMAP = {
    "J1": {"A1B12": "GND", "A4B9": "VBUS", "B4A9": "VBUS", "B1A12": "GND",
           "A5": "CC1", "B5": "CC2", "1": "GND", "2": "GND", "3": "GND", "4": "GND"},
    "R1": {"1": "CC1", "2": "GND"},
    "R2": {"1": "CC2", "2": "GND"},
    "U1": {"2": "PROG", "3": "GND", "4": "VBUS", "5": "VBAT",
           "6": "STDBY", "7": "CHRG", "8": "VBUS", "9": "GND"},
    "R3": {"1": "PROG", "2": "GND"},
    "C1": {"1": "VBUS", "2": "GND"},
    "C2": {"1": "VBAT", "2": "GND"},
    "D1": {"1": "CHRG", "2": "LED_CHRG_A"},
    "R4": {"1": "VBUS", "2": "LED_CHRG_A"},
    "D2": {"1": "STDBY", "2": "LED_STDBY_A"},
    "R5": {"1": "VBUS", "2": "LED_STDBY_A"},
    "J2": {"1": "VBAT", "2": "GND"},
    "U2": {"1": "GND", "2": "TIMING", "4": "VBAT", "5": "CV",
           "6": "TIMING", "7": "DISCH", "8": "VBAT"},
    "R6": {"1": "VBAT", "2": "DISCH"},
    "R7": {"1": "DISCH", "2": "TIMING"},
    "C3": {"1": "TIMING", "2": "GND"},
    "C4": {"1": "VBAT", "2": "GND"},
    "C5": {"1": "CV", "2": "GND"},
    "Q1": {"1": "TIMING", "2": "LED_DRV", "3": "VBAT"},
    "R8": {"1": "LED_DRV", "2": "LED_A"},
    "D3": {"1": "GND", "2": "LED_A"},
}


def cli(args, timeout=300):
    r = subprocess.run([CLI, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    env = None
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "ok" in d:
            env = d
    if env is None:
        raise RuntimeError(f"无 JSON envelope: {(r.stdout or '')[:300]}")
    return env


def invoke_value(sid, code_file, args, timeout_ms=300000):
    env = cli(["invoke", "--session", sid, "--code-file", str(code_file),
               "--args", json.dumps(args, ensure_ascii=False),
               "--timeout", str(timeout_ms)], timeout=timeout_ms // 1000 + 90)
    if env.get("ok") is not True:
        raise RuntimeError(f"invoke 失败: {env.get('error') or str(env)[:300]}")
    return env.get("value") or {}


def new_session() -> str:
    for s in (cli(["session", "list"]).get("value") or []):
        if s.get("origin") == "cli" and s.get("status") == "alive":
            try:
                cli(["session", "close", "--session", s["sessionId"], "--destroy", "true"])
            except Exception:
                pass
    d = cli(["open", "--headless", "true"])
    sid = (d.get("value") or {}).get("sessionId")
    if not sid:
        raise RuntimeError("新建 headless 会话失败")
    return sid


def close_session(sid: str) -> None:
    try:
        cli(["session", "close", "--session", sid, "--destroy", "true"])
    except Exception as exc:
        print(f"[close] 失败需手动清理: {exc}")


def main() -> int:
    EVID.mkdir(parents=True, exist_ok=True)
    result: dict = {"ts": __import__("time").strftime("%Y-%m-%d %H:%M:%S"), "steps": []}

    # ---- 1. 重算 62 根导线 ----
    pins = json.loads((ROOT / "docs/evidence/skill-exercise-1210/pins.json").read_text(encoding="utf-8"))
    placed = json.loads((ROOT / "docs/evidence/skill-exercise-1210/placed.json").read_text(encoding="utf-8"))
    pid = {p["ref"]: p["primitiveId"] for p in placed["placed"]}
    wires = []
    for it in pins["items"]:
        ref, p = it["ref"], pid[it["ref"]]
        mp = NETMAP.get(ref, {})
        for pin in it["pins"]:
            net = mp.get(str(pin["pinNumber"]))
            if net:
                kind = ("Power" if net in ("VBUS", "VBAT") else
                        "Ground" if net == "GND" else None)
                wires.append(dict(pid=p, pinId=pin["pinId"], x=pin["x"], y=pin["y"],
                                  side=pin["side"] or "right", net=net, kind=kind))
    cnt = Counter(w["net"] for w in wires)
    assert len(wires) == 62 and len(cnt) == 15, f"重算导线数 {len(wires)} / 网络 {len(cnt)}"
    print(f"[calc] 62 根导线、{len(cnt)} 网络重算完成")
    result["calc"] = {"wires": len(wires), "nets": len(cnt)}

    # ---- 2. 会话 A：写入（画布级 API，已定案的持久化路径）----
    sid_a = new_session()
    print(f"[session A] {sid_a} 写入导线（画布级 create）", flush=True)
    try:
        v = invoke_value(sid_a, RUN / "verify-pcb-pipeline-js/reopen.js",
                         {"projectUuid": PROJECT_UUID})
        assert v.get("ok") is True, "会话 A reopen 失败"
        # 激活原理图页（画布 create 依赖图页激活）
        v = invoke_value(sid_a, RUN / "skill-exercise-1210-js/ex-open-pcb.js",
                         {"pcbUuid": PAGE_UUID})
        assert v.get("ready") is True, "原理图页激活失败"
        print(f"[session A] page ready=True", flush=True)
        v = invoke_value(sid_a, RUN / "repair-wires-canvas-1210.js", {
            "projectUuid": PROJECT_UUID, "wires": wires,
        }, timeout_ms=300000)
        result["write"] = v
        print(f"[write] removed={v.get('removed')} added={v.get('added')} "
              f"failed={v.get('addFailed')} save={v.get('save')}", flush=True)
    finally:
        close_session(sid_a)
        print("[session A] 已关闭（丢弃渲染层缓存）", flush=True)

    # ---- 3. 会话 B：重开工程跨会话回读 ----
    import time
    time.sleep(5)
    sid_b = new_session()
    print(f"[session B] {sid_b} 跨会话回读验证", flush=True)
    try:
        v = invoke_value(sid_b, RUN / "verify-pcb-pipeline-js/reopen.js",
                         {"projectUuid": PROJECT_UUID})
        assert v.get("ok") is True, "会话 B reopen 失败"
        v = invoke_value(sid_b, RUN / "verify-persist-1210.js", {
            "projectUuid": PROJECT_UUID, "schematicName": SCH_NAME, "pageName": PAGE_NAME,
            "pageUuid": PAGE_UUID, "schUuid": SCH_UUID, "pcbUuid": PCB_UUID,
            "minWires": 62, "minNets": 15,
        }, timeout_ms=300000)
        result["persist_check"] = v
        print(f"[persist] wireCount={v.get('wireCount')} netCount={v.get('netCount')} "
              f"comparison={v.get('comparisonCount')}", flush=True)
        ok = v.get("wireCountOk") and v.get("netCountOk") and v.get("comparisonCount") == 0
        result["persisted"] = bool(ok)
        if not ok:
            print("[persist] 跨会话验证未通过——导线仍可能未持久化，如实报告", flush=True)
    finally:
        # ---- 4. 导出图（同会话 B 顺便导出，省一次重开）----
        try:
            v = invoke_value(sid_b, ROOT / "wish2board/tools/js/export-sch-image.js", {
                "fileName": "LiIon555-Repaired", "fileTypes": ["PNG", "SVG"],
                "outDir": str(EVID),
            }, timeout_ms=180000)
            result["export"] = {"PNG": bool(v.get("PNG", {}).get("saved")),
                                "SVG": bool(v.get("SVG", {}).get("saved"))}
            print(f"[export] PNG={v.get('PNG', {}).get('saved')} SVG={v.get('SVG', {}).get('saved')}",
                  flush=True)
        except Exception as exc:
            result["export"] = {"error": str(exc)[:300]}
            print(f"[export] 失败: {exc}", flush=True)
        close_session(sid_b)
        print("[session B] 已关闭", flush=True)

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"[done] 结果已写入 {OUT}")
    return 0 if result.get("persisted") else 1


if __name__ == "__main__":
    sys.exit(main())
