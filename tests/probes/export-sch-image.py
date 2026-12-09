"""把 W2B-CurrentSense-1209-112438 原理图导出成图片（PNG + SVG）。

用法：python -u run/export-sch-image.py
在当前打开的 GUI 窗口会话上调用 eda.sch_ManufactureData.getExportDocumentFile，
优先 b64 回传落盘；同时尝试 EDA 端直接落盘作为备份。
"""
from __future__ import annotations

import base64
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from wish2board.config import Config  # noqa: E402
from wish2board.tools import EDAClient  # noqa: E402

PROJ_NAME = "W2B-CurrentSense-1209-112438"
EVID = ROOT / "docs" / "evidence" / "current-sense-112438"
EDA_OUT = Path("C:/w2b-out")


def main() -> None:
    cfg = Config.load()
    eda = EDAClient(cfg)
    sessions = eda.session_list().get("value") or []
    hit = next(
        (s for s in sessions if PROJ_NAME in str(s.get("title")) and s.get("status") == "alive"),
        None,
    )
    if not hit:
        raise SystemExit(f"未找到打开中的工程窗口：{PROJ_NAME}；当前会话：{sessions}")
    sid = hit["sessionId"]
    print(f"目标会话: {sid} | {hit.get('title')}", flush=True)

    EDA_OUT.mkdir(parents=True, exist_ok=True)
    EVID.mkdir(parents=True, exist_ok=True)

    args = {
        "fileName": PROJ_NAME,
        "fileTypes": ["PNG", "SVG"],
        "object": "Current Schematic Page",
        "outDir": str(EDA_OUT),
        "theme": "Black on White",
        "maxBytes": 900000,
    }
    res = eda.run_js(sid, HERE / "export-sch-image.js", args, 180000)
    v = res.get("value") if isinstance(res, dict) else None
    if v is None:
        v = res
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            pass
    print("== EDA 返回 ==")
    print(json.dumps(v, ensure_ascii=False, indent=2, default=str)[:3000], flush=True)

    if not isinstance(v, dict):
        raise SystemExit("返回结构异常，无法解析")

    made: list[Path] = []
    for ft in ("PNG", "SVG"):
        meta = v.get(ft)
        if not isinstance(meta, dict):
            continue
        if meta.get("error"):
            print(f"[WARN] {ft} 导出报错: {meta['error']}", flush=True)
            continue
        if meta.get("file") is None and not meta.get("b64"):
            print(f"[WARN] {ft} 未取得文件: {meta.get('hint')}", flush=True)
            continue
        name = meta.get("name") or f"{PROJ_NAME}.{ft.lower()}"
        # 保证扩展名
        ext = ".png" if ft == "PNG" else ".svg"
        if not name.lower().endswith(ext):
            name = Path(name).stem + ext
        dest = EVID / name
        if meta.get("b64"):
            dest.write_bytes(base64.b64decode(meta["b64"]))
            print(f"[OK] b64 落盘 {dest} ({dest.stat().st_size} bytes)", flush=True)
            made.append(dest)
        elif meta.get("saved"):
            src = Path(meta["uri"])
            if src.is_file():
                shutil.copy2(src, dest)
                print(f"[OK] EDA 直接落盘后复制 {dest} ({dest.stat().st_size} bytes)", flush=True)
                made.append(dest)
        else:
            print(f"[WARN] {ft} 既无 b64 也未能落盘: {json.dumps(meta, ensure_ascii=False)[:400]}", flush=True)

    (EVID / "export-image-result.json").write_text(
        json.dumps({"session": sid, "title": hit.get("title"), "eda_response": v,
                    "files": [str(p) for p in made]}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n产出 {len(made)} 个文件：", [str(p) for p in made], flush=True)


if __name__ == "__main__":
    main()
