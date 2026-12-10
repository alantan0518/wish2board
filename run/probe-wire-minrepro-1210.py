"""最小复现驱动：Source add vs 画布 create 各写 1 根测试导线，跨会话回读看谁活下来（2026-12-10）。
运行产物，不入库。坐标体系注意：A4 图页实际可用范围按 1170x825（10mil 栅格，即画布坐标 117x82.5 之类），
实验前先读真实页面 bbox 以免坐标出界（出界可能是被静默丢弃的原因之一）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "run"
CLI = "lceda-pro"
PROJECT_UUID = "66a4ea5d22f84ba4a77598826bac7f7b"
PAGE_UUID = "5f5ecd5112d1feae"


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
        raise RuntimeError(f"无 JSON envelope: {(r.stdout or '')[:200]}")
    return env


def iv(sid, code, args, timeout_ms=180000):
    v = cli(["invoke", "--session", sid, "--code-file", str(code),
             "--args", json.dumps(args, ensure_ascii=False),
             "--timeout", str(timeout_ms)], timeout=timeout_ms // 1000 + 60)
    if v.get("ok") is not True:
        raise RuntimeError(f"invoke 失败: {v.get('error')}")
    return v.get("value") or {}


def new_session():
    for s in (cli(["session", "list"]).get("value") or []):
        if s.get("origin") == "cli" and s.get("status") == "alive":
            try:
                cli(["session", "close", "--session", s["sessionId"], "--destroy", "true"])
            except Exception:
                pass
    d = cli(["open", "--headless", "true"])
    return (d.get("value") or {}).get("sessionId")


def main():
    # 会话 A：写
    sid = new_session()
    print(f"[A] {sid}")
    try:
        assert iv(sid, RUN / "verify-pcb-pipeline-js/reopen.js",
                  {"projectUuid": PROJECT_UUID}).get("ok") is True
        # 激活原理图页（画布 create 需要）
        tabv = iv(sid, RUN / "skill-exercise-1210-js/ex-open-pcb.js", {"pcbUuid": PAGE_UUID})
        print(f"[A] page ready={tabv.get('ready')}")
        v = iv(sid, RUN / "probe-wire-minrepro-1210.js", {
            "projectUuid": PROJECT_UUID, "schematicName": "Schematic1", "pageName": "P1",
        }, timeout_ms=240000)
        print("[A] write:", json.dumps(v, ensure_ascii=False)[:900])
    finally:
        cli(["session", "close", "--session", sid, "--destroy", "true"])
    time.sleep(5)

    # 会话 B：跨会话回读
    sid = new_session()
    print(f"[B] {sid}")
    try:
        assert iv(sid, RUN / "verify-pcb-pipeline-js/reopen.js",
                  {"projectUuid": PROJECT_UUID}).get("ok") is True
        v = iv(sid, RUN / "probe-element-counts-1210.js", {
            "projectUuid": PROJECT_UUID, "schematicName": "Schematic1",
            "pageName": "P1", "pageUuid": PAGE_UUID,
        })
        print("[B] cross-session:", json.dumps(v, ensure_ascii=False)[:900])
    finally:
        cli(["session", "close", "--session", sid, "--destroy", "true"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
