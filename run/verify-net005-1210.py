"""NET-005 网表一致性硬闸门 · 实机验证（2026-12-10）。

用生产代码路径（EdaWriter.compare_netlist -> netlist_compare.js）在真实练习工程
W2B-Skill-LiIon555-1210-B 上跑闸门。用户 GUI 在该工程上实拍到 1 条
「网表错误 / 导入更新：PCB与原理图网表不一致」——若闸门抓到同样差异，
即证明「单测通过」升级为「实机拦截生效」。

自建 headless 会话（不碰任何用户窗口），结束关闭。结果落 run/verify-net005-1210.json。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "run"
JS = RUN / "verify-pcb-pipeline-js"
OUT = RUN / "verify-net005-1210.json"
CLI = "lceda-pro"

PROJECT_UUID = "66a4ea5d22f84ba4a77598826bac7f7b"   # W2B-Skill-LiIon555-1210-B
SCH_UUID = "5c14a21be3f593af"                        # Schematic1
PCB_UUID = "841b15f0733f41d2"                        # PCB1

from wish2board.config import Config
from wish2board.tools.eda import EDAClient
from wish2board.tools.write import EdaWriter


def cli(args: list[str], timeout: int = 180) -> dict:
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


def make_session() -> str:
    for s in (cli(["session", "list"]).get("value") or []):
        if s.get("origin") == "cli" and s.get("status") == "alive":
            try:
                cli(["session", "close", "--session", s["sessionId"], "--destroy", "true"])
            except Exception:
                pass
    d = cli(["open", "--headless", "true"])
    sid = (d.get("value") or {}).get("sessionId")
    if not sid:
        raise RuntimeError(f"新建 headless 会话失败: {json.dumps(d, ensure_ascii=False)[:300]}")
    print(f"[session] 全新 headless 会话 {sid}", flush=True)
    return sid


def invoke_value(sid: str, code_file: Path, args: dict,
                 timeout_ms: int = 180000) -> dict:
    env = cli(["invoke", "--session", sid, "--code-file", str(code_file),
               "--args", json.dumps(args, ensure_ascii=False),
               "--timeout", str(timeout_ms)], timeout=timeout_ms // 1000 + 60)
    if env.get("ok") is not True:
        raise RuntimeError(f"invoke 失败: {env.get('error') or env.get('value')}")
    return env.get("value") or {}


def main() -> int:
    sid = make_session()
    result: dict = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "sessionId": sid,
                    "projectUuid": PROJECT_UUID, "schUuid": SCH_UUID, "pcbUuid": PCB_UUID,
                    "steps": [], "ok": False}
    try:
        # 1) 重挂载工程（带重试：bare editor 冷启动首调可能 false）
        v = invoke_value(sid, JS / "reopen.js", {"projectUuid": PROJECT_UUID})
        result["reopen"] = v
        print(f"[reopen] ok={v.get('ok')}", flush=True)
        if not v.get("ok"):
            raise RuntimeError("openProject 重试后仍失败")

        # 2) 激活 PCB 文档 + 只读画布判据
        v = invoke_value(sid, JS / "activate-pcb.js", {"pcbUuid": PCB_UUID})
        result["activate"] = v
        print(f"[activate] ready={v.get('ready')} canvasOk={v.get('canvasOk')} "
              f"nets={v.get('nets')}", flush=True)
        if not v.get("canvasOk"):
            raise RuntimeError(f"画布 API 不可用: {json.dumps(v, ensure_ascii=False)[:200]}")

        # 3) 生产代码路径：EdaWriter.compare_netlist（NET-005 闸门数据源）
        client = EDAClient(Config())
        w = EdaWriter(client, sid)
        t0 = time.time()
        cmp = w.compare_netlist(SCH_UUID, PCB_UUID)
        result["compare"] = cmp
        result["compare_seconds"] = round(time.time() - t0, 1)
        net_diff = cmp.get("netDiff") or []
        comp_diff = cmp.get("componentDiff") or []
        print(f"[compare] method={cmp.get('method')} ok={cmp.get('ok')} "
              f"netDiff={len(net_diff)} componentDiff={len(comp_diff)} "
              f"({result['compare_seconds']}s)", flush=True)
        for d in net_diff[:10]:
            print(f"  NET  {d.get('object')}: sch={d.get('sch')} pcb={d.get('pcb')}", flush=True)
        for d in comp_diff[:10]:
            print(f"  COMP {d.get('object')}: sch={d.get('sch')} pcb={d.get('pcb')}", flush=True)
        for warn in (cmp.get("warnings") or [])[:5]:
            print(f"  warn: {warn}", flush=True)

        # 闸门判定（与 pipeline._eda_import_changes 同一逻辑）
        gate_blocks = bool(cmp.get("ok")) and (bool(net_diff) or bool(comp_diff))
        result["gate"] = {
            "gate_blocks": gate_blocks,
            "expected": "该工程 GUI 实拍 1 条网表不一致 → 闸门应拦截 (gate_blocks=true)",
        }
        result["ok"] = True
    except Exception as exc:
        result["fatal"] = str(exc)[:800]
        print(f"[fatal] {exc}", flush=True)
    finally:
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str),
                       encoding="utf-8")
        try:
            cli(["session", "close", "--session", sid, "--destroy", "true"])
            print("[session] 自建会话已关闭", flush=True)
        except Exception as exc:
            print(f"[close] 失败需手动清理: {exc}", flush=True)
    print(f"[verify] 已写入 {OUT}")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
