"""Wish2Board 主链路 PCB 工具端到端实机验证（可复现，2026-12-10）。

验证对象不是另写的探测 JS，而是主链路真正注册的工具实现：
  EdaWriter.pour()  ->  wish2board/tools/js/pour.js
  EdaWriter.collect_pcb_snapshot()  ->  wish2board/tools/js/collect_pcb_snapshot.js
  EdaWriter.run_drc()  ->  现有 PCB DRC 工具
  normalize_pcb_raw -> parse_pcb -> scan_pcb  ->  PCB-001 / ASM-001 真执行

用法：
  python run/verify-pcb-pipeline.py                 # 新建可见 CLI 窗口（默认，不碰 origin:user）
  python run/verify-pcb-pipeline.py --headless      # 新建隐藏 render
  python run/verify-pcb-pipeline.py --session <id> # 复用指定会话（含用户窗口，需用户明确授权）
  python run/verify-pcb-pipeline.py --project-uuid <u> --pcb-uuid <u>

前置：嘉立创EDA专业版客户端已运行；目标工程存在且 PCB 已布线/铺铜。
结果：run/verify-pcb-pipeline.json（失败也完整落盘，绝不伪造成功）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "run"
JS = RUN / "verify-pcb-pipeline-js"
OUT = RUN / "verify-pcb-pipeline.json"
CLI = "lceda-pro"

DEFAULT_PROJECT_UUID = "66a4ea5d22f84ba4a77598826bac7f7b"  # W2B-Skill-LiIon555-1210-B
DEFAULT_PCB_UUID = "841b15f0733f41d2"

from wish2board.config import Config
from wish2board.rules import normalize_pcb_raw, parse_pcb, scan_pcb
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


def make_session(mode: str, explicit: str | None) -> tuple[str, bool]:
    """返回 (sessionId, 是否由本脚本创建、结束时需关闭)。"""
    if explicit:
        return explicit, False
    # 清掉本脚本之前可能残留的 alive cli 会话（绝不碰 origin:user）
    for s in (cli(["session", "list"]).get("value") or []):
        if s.get("origin") == "cli" and s.get("status") == "alive":
            try:
                cli(["session", "close", "--session", s["sessionId"], "--destroy", "true"])
            except Exception:
                pass
    args = ["open"] + (["--headless", "true"] if mode == "headless" else [])
    d = cli(args)
    sid = (d.get("value") or {}).get("sessionId")
    if not sid:
        raise RuntimeError(f"新建会话失败: {json.dumps(d, ensure_ascii=False)[:300]}")
    return sid, True


def invoke_value(sid: str, code_file: Path, args: dict,
                 timeout_ms: int = 180000) -> dict:
    env = cli(["invoke", "--session", sid, "--code-file", str(code_file),
               "--args", json.dumps(args, ensure_ascii=False),
               "--timeout", str(timeout_ms)], timeout=timeout_ms // 1000 + 60)
    if env.get("ok") is not True:
        raise RuntimeError(f"invoke 失败: {env.get('error') or env.get('value')}")
    return env.get("value") or {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--visible", action="store_true", help="新建可见 CLI 窗口（默认）")
    ap.add_argument("--headless", action="store_true", help="新建隐藏 render")
    ap.add_argument("--session", default=None, help="复用指定会话（含用户窗口需自行授权）")
    ap.add_argument("--project-uuid", default=DEFAULT_PROJECT_UUID)
    ap.add_argument("--pcb-uuid", default=DEFAULT_PCB_UUID)
    a = ap.parse_args()

    mode = "headless" if a.headless else "visible"
    sid, owned = make_session(mode, a.session)
    result: dict = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sessionId": sid, "sessionMode": ("reused" if not owned else mode),
        "projectUuid": a.project_uuid, "pcbUuid": a.pcb_uuid,
        "steps": [], "ok": False,
    }
    print(f"[session] {sid} ({result['sessionMode']})", flush=True)
    try:
        # 1) 重挂载工程
        v = invoke_value(sid, JS / "reopen.js", {"projectUuid": a.project_uuid})
        result["reopen"] = v
        result["steps"].append({"step": "重新挂载工程", "ok": bool(v.get("ok"))})
        print(f"[reopen] ok={v.get('ok')} attempts={len(v.get('attempts') or [])}", flush=True)
        if not v.get("ok"):
            raise RuntimeError("openProject 重试后仍失败")

        # 2) 激活 PCB 文档 + 只读画布判据
        v = invoke_value(sid, JS / "activate-pcb.js", {"pcbUuid": a.pcb_uuid},
                         timeout_ms=180000)
        result["activate"] = v
        result["steps"].append({"step": "激活 PCB 文档", "ready": v.get("ready"),
                                 "canvasOk": v.get("canvasOk"), "nets": v.get("nets")})
        print(f"[activate] ready={v.get('ready')} canvasOk={v.get('canvasOk')} "
              f"nets={v.get('nets')} err={v.get('canvasErr') or ''}", flush=True)
        if not v.get("canvasOk"):
            raise RuntimeError(
                "画布 API 不可用（ready=%s / nets=%s）。常见原因：目标工程正被另一个窗口占用，"
                "请用 `lceda-pro session list` 查看 origin:user 窗口，关闭该工程后再跑，"
                "或用 --session <id> 显式复用已打开窗口。" % (v.get("ready"), v.get("nets"))
            )

        client = EDAClient(Config())
        w = EdaWriter(client, sid)

        # 3) 主链路铺铜工具（幂等：已覆盖则复用，不删不重建）
        try:
            pour = w.pour(net="GND", layers=[1, 2])
            result["pour"] = pour
            result["steps"].append({"step": "EdaWriter.pour()", "ok": bool(pour.get("ok")),
                                    "reused": pour.get("reused")})
            print(f"[pour] ok={pour.get('ok')} reused={pour.get('reused')}", flush=True)
        except Exception as exc:
            result["pour"] = {"ok": False, "error": str(exc)[:600]}
            result["steps"].append({"step": "EdaWriter.pour()", "ok": False,
                                    "error": str(exc)[:300]})
            print(f"[pour] FAILED {str(exc)[:300]}", flush=True)

        # 4) 主链路快照采集
        raw = w.collect_pcb_snapshot()
        result["snapshot_raw"] = {
            "counts": raw.get("counts"), "warnings": raw.get("warnings"),
            "rule_config_name": raw.get("rule_config_name"),
            "design_rules_mm": raw.get("design_rules"),
            "net_classes": raw.get("net_classes"), "pours": raw.get("pours"),
        }
        result["steps"].append({"step": "EdaWriter.collect_pcb_snapshot()",
                                "ok": True, "counts": raw.get("counts")})
        print(f"[snapshot] counts={raw.get('counts')}", flush=True)

        # 5) 归一化 + 真正执行 PCB 侧规则
        power_nets = [n for n in (raw.get("all_nets") or [])
                      if str(n).upper() in {"VBUS", "VBAT", "VCC", "3V3", "5V", "+5V"}]
        norm = normalize_pcb_raw(raw, power_nets=power_nets)
        snap = parse_pcb(norm)
        hits = scan_pcb(snap)
        result["pcb_scan"] = {
            "power_nets": power_nets,
            "design_rules_mil": norm["design_rules"],
            "outline": norm["outline"],
            "parts": len(norm["parts"]), "tracks": len(norm["tracks"]),
            "rule_ids": [h.rule_id for h in hits],
            "severity": [h.severity for h in hits],
            "problem_samples": [
                {"rule": h.rule_id, "problems": (h.evidence.get("problems") or [])[:4]}
                for h in hits
            ],
        }
        result["steps"].append({"step": "scan_pcb(真实快照)", "ok": True,
                                "rule_ids": [h.rule_id for h in hits]})
        print(f"[scan_pcb] hits={[h.rule_id for h in hits]}", flush=True)

        # 6) 铺铜后 DRC
        try:
            drc = w.run_drc()
            result["drc_after_pour"] = {"passed": bool(drc.get("passed")),
                                        "error_count": len(drc.get("errors") or [])}
            result["steps"].append({"step": "pcb_Drc.check", "ok": bool(drc.get("passed")),
                                    "error_count": len(drc.get("errors") or [])})
            print(f"[drc] passed={drc.get('passed')} errors={len(drc.get('errors') or [])}",
                  flush=True)
        except Exception as exc:
            result["drc_after_pour"] = {"ok": False, "error": str(exc)[:400]}
            result["steps"].append({"step": "pcb_Drc.check", "ok": False,
                                    "error": str(exc)[:200]})
            print(f"[drc] FAILED {str(exc)[:200]}", flush=True)

        result["ok"] = bool(result.get("pour", {}).get("ok")) and \
            any(s.get("step") == "scan_pcb(真实快照)" and s.get("ok") for s in result["steps"])
    except Exception as exc:
        result["fatal"] = str(exc)[:800]
        print(f"[fatal] {exc}", flush=True)
    finally:
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str),
                       encoding="utf-8")
        if owned:
            try:
                cli(["session", "close", "--session", sid, "--destroy", "true"])
                print("[session] 自建会话已关闭", flush=True)
            except Exception as exc:
                print(f"[close] 失败需手动清理: {exc}", flush=True)
        print(f"[verify] 已写入 {OUT}", flush=True)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str)[:9000])
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
