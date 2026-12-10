"""按官方 easyeda-cli Skill 的方法论，用 lceda-pro CLI 做「锂电池供电 555 呼吸灯板（Type-C 充电）」。

本脚本**不 import wish2board 包**，直接调用 Skill 规定的 `lceda-pro invoke --code-file` 路径，
code-file 是独立编写的 JS（参考本机已实测的 Source API 用法），每个阶段检查 JSON envelope 的 ok。

阶段：setup(建工程) → place(实查+试放) → pins(读引脚) → wire(网名短桩+NC) → verify(DRC/网表/重叠)
用法：python run/skill-exercise-1210.py [setup|place|pins|wire|verify|all]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = Path("C:/w2b-run/skill-exercise")
JS = ROOT / "run" / "skill-exercise-1210-js"
CLI = "lceda-pro"
SESSION = "9392a733-6cc1-4689-aaba-1b3297142007"  # 本脚本自建的 headless 会话（origin:cli）

FRIENDLY = "W2B-Skill-LiIon555-1210-B"   # B 版：首轮模糊搜索选错 4 颗料，改用精确编号重建
PROJECT = "W2B-Skill-LiIon555-1210-B"
SCH_NAME = "Schematic1"
PAGE_NAME = "P1"

# 真实 BOM：每个位号给多个实查关键词（换料重试用），坐标为 A4 图框内宽松网格。
# 工程判断：标准 NE555 最低 4.5V，单节锂电 3.0~4.2V 带不动 → 用 CMOS 555(ICM7555IPA, 2~18V)
# 直接挂电池；Type-C 5V → TP4056 → 锂电池；555 定时电容上的三角波经 NPN 射随器驱动 LED 实现呼吸。
# 第一关键词一律用【实查过的精确立创编号】（lib_Device.search 支持按 C 编号精确命中单颗），
# 后续关键词为换料兜底。expectPins 是放件后的硬校验：模糊搜索曾把「1k」匹配成 4P 端子、
# 「10nF」匹配成 4 脚滤波器，靠脚数当场剔除。
PARTS = [
    # ① Type-C 输入
    dict(ref="J1", keywords=["C165948", "TYPE-C-31-M-12", "TYPE-C-31-M-16"], x=120, y=700, expectPins=16, desc="Type-C 16P 输入母座"),
    dict(ref="R1", keywords=["C269696", "C5123587", "5.1k 0603"], x=350, y=760, expectPins=2, desc="CC1 5.1k 下拉"),
    dict(ref="R2", keywords=["C269696", "C5123587", "5.1k 0603"], x=350, y=640, expectPins=2, desc="CC2 5.1k 下拉"),
    # ② 锂电充电（TP4056，9 脚含 EP 散热焊盘）
    dict(ref="U1", keywords=["C17702041", "C9900002169", "TP4056"], x=580, y=700, expectPins=9, desc="TP4056 单节锂电充电 IC"),
    dict(ref="R3", keywords=["C5123581", "10k 0603 1%", "10k 0603"], x=790, y=760, expectPins=2, desc="PROG 充电电流设定 10k"),
    dict(ref="C1", keywords=["C46867109", "10uF 0805", "10uF"], x=790, y=640, expectPins=2, desc="VCC 输入滤波 10uF"),
    dict(ref="C2", keywords=["C46867109", "10uF 0805", "10uF"], x=790, y=520, expectPins=2, desc="BAT 输出滤波 10uF"),
    dict(ref="D1", keywords=["C2889166", "0805 LED", "LED 0805"], x=920, y=760, expectPins=2, desc="CHRG 充电指示 LED"),
    dict(ref="R4", keywords=["C5123583", "C269704", "1k 0603 1%"], x=1040, y=760, expectPins=2, desc="CHRG LED 限流 1k"),
    dict(ref="D2", keywords=["C2889166", "0805 LED", "LED 0805"], x=920, y=640, expectPins=2, desc="STDBY 充满指示 LED"),
    dict(ref="R5", keywords=["C5123583", "C269704", "1k 0603 1%"], x=1040, y=640, expectPins=2, desc="STDBY LED 限流 1k"),
    dict(ref="J2", keywords=["C49009989", "PH2.0-2P", "KF301-2P"], x=920, y=520, expectPins=2, desc="锂电池接口 2P"),
    # ③ CMOS 555 呼吸灯（ICM7555IPA：2~18V，锂电 3.0~4.2V 直供）
    dict(ref="U2", keywords=["C3304074", "ICM7555IPA", "ICM7555"], x=120, y=430, expectPins=8, desc="ICM7555 CMOS 555（2~18V，锂电直供）"),
    dict(ref="R6", keywords=["C2912579", "100k 0603 1%", "100k 0805"], x=350, y=500, expectPins=2, desc="定时 R_A 100k"),
    dict(ref="R7", keywords=["C2912579", "100k 0603 1%", "100k 0805"], x=350, y=380, expectPins=2, desc="定时 R_B 100k"),
    dict(ref="C3", keywords=["C46867109", "10uF 0805", "10uF"], x=350, y=300, expectPins=2, desc="定时电容 10uF"),
    dict(ref="C4", keywords=["C56174830", "100nF 0603", "100nF 0805"], x=470, y=500, expectPins=2, desc="555 去耦 100nF"),
    dict(ref="C5", keywords=["C55554442", "C3865495", "10nF 0603"], x=470, y=380, expectPins=2, desc="CONT 旁路 10nF"),
    dict(ref="Q1", keywords=["C2931710", "MMBT3904", "S8050"], x=470, y=300, expectPins=3, desc="NPN 射随器缓冲三角波"),
    dict(ref="R8", keywords=["C5123583", "C269704", "1k 0603 1%"], x=590, y=500, expectPins=2, desc="呼吸 LED 限流 1k"),
    dict(ref="D3", keywords=["C2889166", "0805 LED", "LED 0805"], x=590, y=380, expectPins=2, desc="呼吸 LED"),
]


# ---- 网名映射（按引脚编号，来自 ex-pins.js 读到的真实引脚表）----
# 功能闭环：Type-C 5V(VBUS) → TP4056 → 锂电池(VBAT)；VBAT 直供 CMOS 555 与 NPN 射随器；
# 555 无稳态在 TIMING 节点产生 1/3~2/3 VBAT 的三角波，经 Q1 缓冲后驱动 LED 渐亮渐暗。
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
# 未用脚一律打 X：Type-C 的 6 个数据/SBU 脚（本板只取电）、TP4056 TEMP、555 OUT
NC_REFS = {"J1", "U1", "U2"}


def ensure_session():
    """Skill 会话管理：复用自己创建的 cli 会话；被 EDA 回收则新建 headless 会话。
    绝不碰 origin:user 的窗口。"""
    global SESSION
    r = subprocess.run([CLI, "session", "list"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    sessions = []
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("ok") and isinstance(d.get("value"), list):
            sessions = d["value"]
    mine = [s for s in sessions if s.get("origin") == "cli"]
    if mine:
        SESSION = mine[0]["sessionId"]
        print(f"  [session] 复用自建会话 {SESSION}")
        return
    r2 = subprocess.run([CLI, "open", "--headless", "true"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=120)
    sid = None
    for line in (r2.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("ok") and (d.get("value") or {}).get("sessionId"):
            sid = d["value"]["sessionId"]
    if not sid:
        raise RuntimeError("新建 headless 会话失败：" + (r2.stdout or "")[:300])
    SESSION = sid
    print(f"  [session] 新建 headless 会话 {SESSION}")


def invoke(code_file: str, args: dict, timeout_ms: int = 180000) -> dict:
    cf = Path(code_file) if Path(code_file).is_absolute() else (JS / code_file)
    cmd = [CLI, "invoke", "--session", SESSION,
           "--code-file", str(cf),
           "--args", json.dumps(args, ensure_ascii=False),
           "--timeout", str(timeout_ms)]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout_ms / 1000 + 60)
    env = None
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if "ok" in d:
                env = d
    if env is None:
        raise RuntimeError(f"invoke 无 JSON envelope；stdout={ (r.stdout or '')[:400] } stderr={(r.stderr or '')[:300]}")
    print(f"  [invoke {code_file}] ok={env.get('ok')} "
          f"dur={env.get('durationMs')}ms err={env.get('error')}")
    if env.get("ok") is not True:
        raise RuntimeError(f"invoke 失败：{env.get('error')}")
    return env.get("value") or {}


def save(name: str, data):
    p = WORK / name
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  -> {p}")


def stage_setup():
    p = WORK / "setup.json"
    if p.exists():
        # 会话重建后：只重新挂载已有工程，不重跑 workspace 遍历 / 不新建工程
        s = json.loads(p.read_text(encoding="utf-8"))
        v = invoke("ex-reopen.js", dict(projectUuid=s["projectUuid"]))
        print(f"  [setup] 重新挂载工程 {s['projectUuid']} ready={v.get('ready')}")
        return s
    v = invoke("ex-setup.js", dict(
        friendlyName=FRIENDLY, projectName=PROJECT,
        schematicName=SCH_NAME, pageName=PAGE_NAME,
        description="嘉立创EDA CLI Skill 练习：锂电池供电 555 呼吸灯板，Type-C 充电"))
    save("setup.json", v)
    return v


def stage_place(setup):
    v = invoke("ex-place.js", dict(
        projectUuid=setup["projectUuid"], schematicName=setup["schematicName"],
        pageName=setup["pageName"], parts=PARTS), timeout_ms=300000)
    save("placed.json", v)
    print(f"  放置成功 {len(v['placed'])}/{len(PARTS)}，失败 {len(v['failures'])}")
    for f in v["failures"]:
        print(f"    FAIL {f['ref']} {f['desc']} 候选{f['nCandidates']} tried={f['tried'][:2]}")
    return v


def stage_pins(setup, placed):
    v = invoke("ex-pins.js", dict(
        projectUuid=setup["projectUuid"], schematicName=setup["schematicName"],
        pageName=setup["pageName"],
        placed=[dict(ref=p["ref"], primitiveId=p["primitiveId"]) for p in placed["placed"]]),
        timeout_ms=180000)
    save("pins.json", v)
    for it in v["items"]:
        names = ",".join(f"{p['pinNumber']}:{p['pinName']}" for p in it["pins"])
        print(f"    {it['ref']:3s} ({len(it['pins'])} 脚) {names[:190]}")
    return v


def stage_wire(setup, placed, pins):
    from collections import Counter
    pid = {p["ref"]: p["primitiveId"] for p in placed["placed"]}
    wires, nc = [], []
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
            else:
                nc.append(dict(pid=p, pinId=pin["pinId"], ref=ref,
                               pinNumber=pin["pinNumber"], pinName=pin["pinName"]))
    cnt = Counter(w["net"] for w in wires)
    bad = {k: v for k, v in cnt.items() if v < 2}
    print(f"  网络 {len(cnt)} 个，端点 {len(wires)} 个；单端网络: {bad or '无'}")
    print(f"  未用脚打 X: {len(nc)} 个 -> " + ",".join(f"{n['ref']}.{n['pinNumber']}" for n in nc))
    v = invoke("ex-wire.js", dict(
        projectUuid=setup["projectUuid"], schematicName=setup["schematicName"],
        pageName=setup["pageName"], wires=wires, nc=nc), timeout_ms=300000)
    save("wire.json", dict(stat=v, netEndpoints=cnt, nc=nc))
    return v


def stage_verify(setup):
    v = invoke("ex-verify.js", dict(pageUuid=setup["pageUuid"]), timeout_ms=180000)
    save("verify.json", v)
    d = v.get("drc") or {}
    ov = v.get("overlaps") or {}
    print(f"  DRC passed={d.get('passed')} total={d.get('total')} fatal={d.get('fatal')} counts={d.get('counts')}")
    print(f"  器件重叠: checked={ov.get('checkedCount')} count={ov.get('count')}")
    print(f"  错误: {v.get('errors')}")
    nl = v.get("netlistProtel2") or ""
    (WORK / "netlist-protel2.txt").write_text(nl, encoding="utf-8")
    print(f"  网表 Protel2 长度 {len(nl)} 字符 -> netlist-protel2.txt")
    return v


def stage_pour(setup):
    """顶层/底层 GND 铺铜 + 重建覆铜区域 + 重跑 PCB DRC。"""
    pcb = json.loads((WORK / "pcb.json").read_text(encoding="utf-8"))
    rect = None
    for s in pcb["steps"]:
        if s["step"].startswith("3 ") and s.get("ok"):
            rect = (s["value"] or {}).get("rect")
    if not rect:
        raise SystemExit("缺少板框 rect，先跑 pcb 阶段")
    v = invoke("ex-pour.js", dict(rect=rect), timeout_ms=300000)
    save("pour.json", v)
    print(f"  铺铜: {v}")
    # 铺铜后重跑 DRC（考试：加泪滴/铺铜后必须重建，否则 DRC 报错）
    drc = invoke(str(ROOT / "wish2board" / "tools" / "js" / "run_drc.js"), dict(), timeout_ms=180000)
    save("drc-after-pour.json", drc)
    print(f"  铺铜后 PCB DRC: passed={drc.get('passed')} errors={len(drc.get('errors') or [])}")
    return v


def stage_pcb(setup):
    """按用户定义的 8 步流程尝试 PCB 后半段：转 PCB → 板框 → 布局 → 布线 → DRC。
    每一步单独 try/except，失败如实记录（Skill 规则 2：不把失败当成功继续）。"""
    pcb_js = ROOT / "wish2board" / "tools" / "js"
    out = {"steps": []}

    def step(name, code, args, timeout_ms=180000):
        try:
            v = invoke(str(pcb_js / code) if (pcb_js / code).exists() else code,
                       args, timeout_ms=timeout_ms)
            out["steps"].append(dict(step=name, ok=True, value=v))
            print(f"    {name}: OK {str(v)[:220]}")
        except Exception as e:
            out["steps"].append(dict(step=name, ok=False, error=str(e)[:400]))
            print(f"    {name}: FAIL {str(e)[:220]}")

    step("1 确保 PCB 存在", "ensure_pcb.js",
         dict(projectUuid=setup["projectUuid"], pcbName="PCB1", boardName="Board1"))
    pcb = None
    for s in out["steps"]:
        if s["step"].startswith("1 ") and s["ok"]:
            pcb = (s["value"] or {}).get("pcbUuid")
    if pcb:
        step("1b 激活 PCB 文档", "ex-open-pcb.js", dict(pcbUuid=pcb))
    step("2 导入原理图变更 + 自动布局", "auto_layout_route.js", dict(), timeout_ms=240000)
    step("3 画板框", "set_board_outline.js", dict(margin=50), timeout_ms=180000)
    step("4 自动布线", "auto_route.js", dict(timeoutMs=180000), timeout_ms=300000)
    step("5 PCB DRC", "run_drc.js", dict(), timeout_ms=180000)
    save("pcb.json", out)
    return out


def stage_image():
    img_js = ROOT / "wish2board" / "tools" / "js" / "export-sch-image.js"
    v = invoke(str(img_js), dict(
        fileName="LiIon555-Breathing", fileTypes=["PNG", "SVG"],
        outDir=str(WORK), theme="Black on White"), timeout_ms=240000)
    import base64
    meta = {}
    for ft in ("PNG", "SVG"):
        m = v.get(ft) or {}
        b64 = m.get("b64")
        if b64:
            out = WORK / f"LiIon555-Breathing.{ft.lower()}"
            out.write_bytes(base64.b64decode(b64))
            print(f"  导出 {ft}: {out} ({len(b64)} b64 字符)")
        meta[ft] = {k: val for k, val in m.items() if k != "b64"}
    save("image.json", meta)
    return v


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    WORK.mkdir(parents=True, exist_ok=True)
    ensure_session()
    # setup 幂等：复用同名工程 + openProject，保证当前会话指向目标工程（会话重建后必需）
    setup = stage_setup()
    if stage in ("place", "all"):
        stage_place(setup)
    if stage in ("pins", "all"):
        placed = json.loads((WORK / "placed.json").read_text(encoding="utf-8"))
        stage_pins(setup, placed)
    if stage in ("wire", "all"):
        placed = json.loads((WORK / "placed.json").read_text(encoding="utf-8"))
        pins = json.loads((WORK / "pins.json").read_text(encoding="utf-8"))
        stage_wire(setup, placed, pins)
    if stage in ("verify", "all"):
        stage_verify(setup)
    if stage in ("image", "all"):
        stage_image()
    if stage in ("pcb", "all"):
        stage_pcb(setup)
    if stage in ("pour", "all"):
        stage_pour(setup)


if __name__ == "__main__":
    main()
