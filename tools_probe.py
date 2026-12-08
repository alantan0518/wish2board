"""Phase 2 CLI 能力盘点：系统化采集 lceda-pro 4.1.126 的 API 面。

只读探测，不写任何工程。输出到 docs/cli-capability-probe.md（入库当评审证据）。
"""
import json
import subprocess
import sys
from pathlib import Path

CLI = "lceda-pro"
OUT = Path(__file__).parent / "docs" / "cli-capability-probe.md"

# 关键词 → 我们关心的能力
KEYWORDS = [
    "project", "create", "schematic", "place", "component", "wire", "net",
    "pcb", "layout", "route", "drc", "erc", "export", "bom", "gerber",
    "library", "search", "symbol", "footprint", "save", "document",
    "board", "outline", "via", "text", "attribute",
]


def run(args, timeout=90):
    p = subprocess.run([CLI] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    raw = p.stdout.strip()
    if not raw:
        return None, (p.stderr or "empty stdout")[:300]
    # 过滤 NODE_OPTIONs 噪声行
    lines = [l for l in raw.splitlines() if "ERROR:electron" not in l]
    blob = "\n".join(lines).strip()
    if not blob:
        return None, "only noise lines"
    try:
        return json.loads(blob), None
    except json.JSONDecodeError as e:
        return None, f"json err: {e}: {blob[:200]}"


def search_api(kw):
    d, err = run(["doc", "api", "--search", kw])
    if err:
        return None, err
    return d.get("value", {}), None


def class_methods(cls):
    d, err = run(["doc", "api", "--class-name", cls])
    if err:
        return None, err
    return d.get("value", {}), None


def main():
    lines = ["# lceda-pro CLI 能力盘点（实测）", "",
             f"采集时间：2026-12-08；版本：JLCEDA Pro 4.1.126.e878aa07；"
             f"模式：ONLINE；方式：`doc api --search` / `doc api --class-name` 只读探测", ""]

    summary = {}
    for kw in KEYWORDS:
        v, err = search_api(kw)
        if err:
            lines.append(f"## {kw}\n\n搜索失败：{err}\n")
            continue
        matches = v.get("matches", [])
        total = v.get("total", len(matches))
        summary[kw] = total
        lines.append(f"## search: {kw}（{total} 命中）\n")
        for m in matches:
            mm = m.get("matchedMethods") or []
            lines.append(f"- **{m['name']}** — {m.get('comment','')}")
            if mm:
                lines.append(f"  - methods: {', '.join(mm)}")
        lines.append("")

    # 重点类的方法细查
    KEY_CLASSES = ["DMT_Project", "DMT_Board"]
    lines.append("---\n\n# 重点类方法细查\n")
    for cls in KEY_CLASSES:
        v, err = class_methods(cls)
        lines.append(f"## {cls}\n")
        if err:
            lines.append(f"查询失败：{err}\n")
            continue
        lines.append("```json")
        lines.append(json.dumps(v, ensure_ascii=False, indent=2)[:6000])
        lines.append("```\n")

    lines.append("---\n\n# 汇总\n")
    lines.append("| 关键词 | 命中数 |")
    lines.append("|---|---|")
    for kw, n in summary.items():
        lines.append(f"| {kw} | {n} |")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"written: {OUT}  ({OUT.stat().st_size} bytes)")
    print("summary:", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
