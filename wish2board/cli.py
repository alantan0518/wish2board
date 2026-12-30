"""Wish2Board 命令行入口。

设计决策（已确认）：入口形态 = CLI 中文交互式对话优先，Web UI 仅工期富余时做。

子命令：
    doctor    探测嘉立创EDA专业版客户端与 CLI 可用性（Phase 1 生死门前置检查）
    providers 列出已配置的模型厂商及可用状态（兼容性矩阵基础）
    check     对一份网表 JSON 跑规则引擎 + 收敛控制器 + 中文审查报告（确定性，不烧 token）
    run       一句话 → 完整板子（需已配置 Provider 与 EDA 客户端）
    version   版本信息

`check` 是本项目最重要的可离线验证入口：评审无需模型 Key、无需装 EDA，
就能复现规则引擎与收敛控制器的全部行为。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


def _ensure_utf8_stdio() -> None:
    """Windows GBK 控制台防崩（2026-12-19 评审反馈修复）。

    Windows 默认控制台编码是 GBK（cp936），print ✅/❌/⛔ 会抛
    UnicodeEncodeError → 进程退出码 1（评委第一步复现就翻车）。
    对策：stdout/stderr 尽量重配为 UTF-8（errors=replace 兜底），
    无法 reconfigure 的旧环境退回 ASCII 标记。
    """
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


_ensure_utf8_stdio()

# ANSI/Emoji 兼容层：_ensure_utf8_stdio 失败时（极端老环境）自动降 ASCII。
_IS_UTF8 = (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") \
    in ("utf8", "utf16", "utf32") or os.environ.get("PYTHONIOENCODING", "").lower() \
    .startswith("utf")
OK_MARK = "✅" if _IS_UTF8 else "[OK]"
BAD_MARK = "❌" if _IS_UTF8 else "[X]"
BLOCK_MARK = "⛔" if _IS_UTF8 else "[BLOCK]"
WARN_MARK = "⚠️" if _IS_UTF8 else "[WARN]"

from . import __version__
from .config import Config, rules_search_paths
from .converge import ConvergenceController, State
from .provider import LLMError, build_providers, select_provider
from .rules import RULES, load_netlist, scan, summary
from .rules.report import design_catalog_total, dump_json, load_catalog, render, write_report
from .tools import ComponentLibrary, EDAClient

BANNER = r"""
 __        ___ _     _ ____             ____                  _
 \ \      / (_) |__ | / ___|_      ____| __ )  ___   __ _ _ __| |
  \ \ /\ / /| | / _` |\___ \ \ /\ / / _ \  _ \ / _ \ / _` | '__| |
   \ V  V / | | | (_| | ___) \ V  V /  __/ |_) | (_) | (_| | |  |_|
    \_/\_/  |_|_|\__,_||____/ \_/\_/ \___|____/ \___/ \__,_|_|  (_)
   一句话，到一块能下单的板子
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wish2board",
        description="Wish2Board —— 面向 PCB 初学者的一句话硬件开发独立 Agent",
    )
    parser.add_argument("--config", help="配置文件路径（JSON）")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("doctor", help="探测嘉立创EDA专业版客户端与 CLI")
    sub.add_parser("providers", help="列出已配置的模型厂商及可用状态")

    p_check = sub.add_parser("check", help="对网表跑规则校验 + 收敛 + 出报告（离线可复现）")
    p_check.add_argument("netlist", help="归一化网表 JSON 路径")
    p_check.add_argument("-o", "--out", default="report", help="报告输出目录（默认 report）")
    p_check.add_argument("--rules", help="只跑指定规则，逗号分隔（如 NET-002,PWR-001）")
    p_check.add_argument("--max-rounds", type=int, default=8, help="收敛最大轮次（默认 8）")
    p_check.add_argument("--project", default="", help="工程名（写进报告标题）")

    p_run = sub.add_parser("run", help="一句话生成板子（需 Provider + EDA 客户端）")
    p_run.add_argument("wish", help="一句话诉求")
    p_run.add_argument("--provider", help="指定模型厂商（默认取配置里的 default_provider）")
    p_run.add_argument("-o", "--out", default=None, help="工程输出目录（须纯英文短路径）")
    p_run.add_argument("--no-confirm", action="store_true", help="跳过确认点（全自动，不推荐）")

    p_draw = sub.add_parser("draw", help="一句话画工程化原理图（真 Agent，只到原理图，不生成 PCB）")
    p_draw.add_argument("wish", help="一句话诉求，例如：画一个 USB 简易电流表")
    p_draw.add_argument("--provider", help="指定模型厂商（默认取配置里的 default_provider）")
    p_draw.add_argument("-o", "--out", default=None, help="工程输出目录（须纯英文短路径）")
    p_draw.add_argument("--no-confirm", action="store_true", help="跳过交互提问（全自动）")

    p_persist = sub.add_parser(
        "persist", help="导线持久化补写：对已 build 的工程新会话批量重写导线（build 后必跑）")
    p_persist.add_argument("evidence_dir", help="build 产物目录（含 engineer-result.json / session-state.json）")

    p_eco = sub.add_parser(
        "eco", help="ECO 增量改版审计：网表 diff + 锁定约束审计 + 报告 + 日志（离线可复现）")
    p_eco.add_argument("before", help="改版前网表 JSON 路径")
    p_eco.add_argument("after", help="改版后网表 JSON 路径")
    p_eco.add_argument("-o", "--out", default="report", help="报告输出目录（默认 report）")
    p_eco.add_argument("--lock-ref", default="", help="锁定位号列表（逗号分隔，如 U1,J1）")
    p_eco.add_argument("--lock-net", default="", help="锁定网络名列表（逗号分隔，如 GND,VBUS）")
    p_eco.add_argument("--change", default="", help="变更描述（写进 ECO 日志）")

    p_stats = sub.add_parser("stats", help="项目统计：规则/工具/测试/设计目录（实时探测单一数据源）")
    p_stats.add_argument("--json", action="store_true", help="输出 JSON（CI/badge 用）")

    sub.add_parser("version", help="版本信息")

    args = parser.parse_args(argv)
    cfg = Config.load(args.config)

    if args.command in (None, "version"):
        return _cmd_version(args.command)
    if args.command == "doctor":
        return _cmd_doctor(cfg)
    if args.command == "providers":
        return _cmd_providers(cfg)
    if args.command == "check":
        return _cmd_check(cfg, args)
    if args.command == "run":
        return _cmd_run(cfg, args)
    if args.command == "draw":
        return _cmd_draw(cfg, args)
    if args.command == "persist":
        return _cmd_persist(cfg, args)
    if args.command == "stats":
        return _cmd_stats(args)
    if args.command == "eco":
        return _cmd_eco(cfg, args)
    parser.print_help()
    return 1


# ---------------- version ----------------

def _cmd_version(command: str | None) -> int:
    print(BANNER)
    print(f"Wish2Board v{__version__}")
    print(f"已注册规则：{len(RULES)} 条（{', '.join(sorted(RULES))}）")
    if command is None:
        print("\n用 -h 查看子命令：doctor / providers / check / run / draw / persist / stats / eco")
    return 0


# ---------------- doctor ----------------

def _cmd_doctor(cfg: Config) -> int:
    print("== 嘉立创EDA 客户端探测 ==")
    eda = EDAClient(cfg)
    detect = eda.detect(force=True)
    print(json.dumps(detect.as_dict(), ensure_ascii=False, indent=2))
    if not detect.found:
        print("\n" + detect.note)
        return 2

    print("\n== 版本门槛核对 ==")
    ok, note = eda.version_ok(cfg.eda_min_version)
    print(f"  探测到版本：{detect.version}")
    print(f"  {OK_MARK if ok else BAD_MARK} {note}")
    print("  门槛：CLI v4.1.70+ / Source API v4.1.83+ / 落盘等待 v4.1.106+ / 画布一致性 v4.1.118+")

    print("\n== 端点连通性（doctor）==")
    try:
        result = eda.doctor()
        value = result.get("value") or {}
        print(json.dumps(result, ensure_ascii=False, indent=2)[:600])
        if isinstance(value, dict):
            print(f"\n  connected   : {value.get('connected')}")
            print(f"  bridgeVersion: {value.get('bridgeVersion')}")
            print(f"  versionMatch : {value.get('versionMatch')}")
            if not value.get("connected"):
                print(f"\n  {WARN_MARK} connected=false：请先打开嘉立创EDA专业版，或运行 lceda-pro open")
    except Exception as exc:  # noqa: BLE001
        print(f"  doctor 调用失败：{exc}")
        print("  （客户端未运行时属正常现象，先打开专业版再试）")

    print("\n== 运行模式与会话 ==")
    try:
        mode = eda.raw(["mode", "query"])
        print(f"  当前模式：{(mode.get('value') or {}).get('mode', '?')}"
              f"（online 模式不可切换；offline/half_offline 均可用 CLI）")
    except Exception as exc:  # noqa: BLE001
        print(f"  mode query 失败：{exc}")
    try:
        sessions = eda.session_list()
        items = sessions.get("value") or []
        print(f"  现有会话：{len(items)} 个")
        for s in items[:5]:
            print(f"    - {s.get('sessionId', '')[:8]}… origin={s.get('origin')} "
                  f"status={s.get('status')} title={s.get('title')}")
    except Exception as exc:  # noqa: BLE001
        print(f"  session list 失败：{exc}")

    print("\n== 运行时命令发现（不靠记忆，以本机 --help 为准）==")
    try:
        found = eda.discover_commands("format")
        print(str(found.get("value", ""))[:400])
    except Exception as exc:  # noqa: BLE001
        print(f"  命令发现失败：{exc}")

    print(f"\n{WARN_MARK} Windows 注意：PowerShell 无法捕获 lceda-pro 的 stdout")
    print("   （$x = & lceda-pro --help 会得到空值）。请用管道 | Out-String，")
    print("   或 Start-Process -Wait -RedirectStandardOutput；本项目内部走 subprocess 管道，不受影响。")
    return 0 if ok else 3


# ---------------- providers ----------------

def _cmd_providers(cfg: Config) -> int:
    print("== 模型厂商配置状态 ==")
    print(f"默认厂商：{cfg.default_provider}\n")
    specs = build_providers(cfg)
    rows = []
    for name, spec in specs.items():
        has_key = bool(spec.api_key)
        rows.append({
            "内部名": name,
            "厂商": spec.vendor,
            "模型": spec.model or "（未配置）",
            "API Key": f"{OK_MARK} 已配置" if has_key else f"{BAD_MARK} 缺失",
            "工具调用": "支持" if spec.supports_tools else "不支持",
            "base_url": spec.base_url,
        })
    print(f"{'内部名':<12}{'厂商':<22}{'模型':<22}{'API Key':<12}")
    print("-" * 78)
    for r in rows:
        print(f"{r['内部名']:<12}{r['厂商']:<22}{r['模型']:<22}{r['API Key']:<12}")

    ready = [r["厂商"] for r in rows if r["API Key"].startswith(OK_MARK)]
    print(f"\n可实测厂商：{len(ready)} 家" + (f"（{', '.join(ready)}）" if ready else ""))
    if len(ready) < 5:
        print("\n💡 官方规则：实测通过的厂商越多，兼容性加分越多（鼓励挑战十余家）。")
        print("   配置方式：设置环境变量 WISH2BOARD_<NAME>_API_KEY，")
        print("   或写入 ~/.wish2board/config.json 的 providers 字段。")
        print(f"   {WARN_MARK} Key 只放环境变量或凭据存储，绝不写进工程文件或提交到 git。")
    return 0


# ---------------- check ----------------

def _cmd_check(cfg: Config, args: argparse.Namespace) -> int:
    path = Path(args.netlist)
    if not path.is_file():
        print(f"{BAD_MARK} 网表文件不存在：{path}", file=sys.stderr)
        return 2
    try:
        netlist = load_netlist(path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"{BAD_MARK} 网表解析失败：{exc}", file=sys.stderr)
        return 2

    only = [r.strip() for r in args.rules.split(",")] if args.rules else None
    print(f"== 规则校验 ==\n输入：{path}\n规模：{json.dumps(netlist.stats(), ensure_ascii=False)}\n")

    controller = ConvergenceController(
        netlist,
        fixers=_default_fixers(),
        max_rounds=args.max_rounds,
        verbose=True,
    )
    result = controller.run(rules=only)

    print(f"\n== 收敛结果 ==\n状态：{result.state}\n可导出：{OK_MARK if result.can_export else BLOCK_MARK}")
    print(result.message_cn)

    catalog = load_catalog(rules_search_paths(cfg))
    content = render(
        netlist,
        result.final_violations,
        catalog_total=design_catalog_total(rules_search_paths(cfg))
                       or len(catalog) or len(RULES),
        converge=result.as_dict(),
        project_name=args.project,
    )
    md_path = write_report(content, args.out, stem=f"netlist-review-{args.project or 'project'}")
    json_path = dump_json(result.final_violations, args.out, stem=f"violations-{args.project or 'project'}")
    controller.export_trace(Path(args.out) / "converge-trace.json", result)

    print(f"\n== 交付物 ==")
    print(f"  审查报告：{md_path}")
    print(f"  结构化结果：{json_path}")
    print(f"  收敛轨迹：{Path(args.out) / 'converge-trace.json'}")

    s = summary(result.final_violations)
    return 0 if s["blocking"] == 0 else 1


def _default_fixers() -> dict[str, Any]:
    """默认修复器表。

    Phase 2 会在这里接入真实的 eda.* 回写动作（放器件、连线）。
    当前阶段返回占位实现，用于验证收敛控制器的状态机行为——
    占位修复器一律返回 ok=False，因此控制器会如实进入 BLOCKED/EXHAUSTED，
    不会假装修复成功（对应官方"不得虚构使用效果"）。
    """
    def not_yet(netlist, violation):  # noqa: ANN001
        return {
            "ok": False,
            "rule_id": violation.rule_id,
            "reason": "自动修复器尚未接入 eda.* 回写（Phase 2）；本项如实标记为需人工处理",
        }

    return {rid: not_yet for rid in RULES}


# ---------------- stats ----------------

def _cmd_stats(args: argparse.Namespace) -> int:
    """项目统计（README/文档的单一数据源）。--json 输出机读格式。"""
    from . import stats as stats_mod
    if getattr(args, "json", False):
        print(json.dumps(stats_mod.collect(), ensure_ascii=False, indent=2))
        return 0
    print(stats_mod.render())
    return 0


# ---------------- persist ----------------

def _cmd_persist(cfg: Config, args: argparse.Namespace) -> int:
    """导线持久化补写（12-11 架构定案的独立命令）。

    build 会话内 create 是假成功（返回 pid 但重开全丢）且 build 高频操作后
    客户端进入 create 崩坏——补写必须在**客户端冷启动状态**下以新会话执行。
    本命令：读 build 产物（stubs 折线 + 工程/图页 uuid）→ 三会话补写
    （删线→补写→验证）→ 跨会话 wireCount 验证。
    退出码：0 = 全部落盘；1 = 有失败（报告 created/failed 明细）。
    """
    from .tools import EDAClient
    from .tools.engineer import SchematicEngineer
    ev = Path(args.evidence_dir)
    result_f = ev / "engineer-result.json"
    state_f = ev / "session-state.json"
    if not result_f.exists():
        print(f"{BAD_MARK} 找不到 {result_f}", file=sys.stderr)
        return 1
    try:
        d = json.loads(result_f.read_text(encoding="utf-8"))
        state = json.loads(state_f.read_text(encoding="utf-8")) if state_f.exists() else {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"{BAD_MARK} 产物读取失败：{exc}", file=sys.stderr)
        return 1
    stubs = d.get("stubs") or []
    if not stubs:
        print(f"{BAD_MARK} engineer-result.json 无 stubs 数据（工程未画线？）", file=sys.stderr)
        return 1
    pu = (d.get("projectUuid") or state.get("project", {}).get("uuid") or "").strip()
    if not pu:
        print(f"{BAD_MARK} 无工程 uuid（查 engineer-result.json / session-state.json）", file=sys.stderr)
        return 1
    eda = EDAClient(cfg)
    from .tools.session import BoardSession
    from .tools.lib import ComponentLibrary
    session = BoardSession(eda, ev)
    session.project_uuid = pu
    sch = state.get("schematic") or {}
    session.schematic_name = sch.get("name") or "Schematic1"
    session.page_name = sch.get("page") or "P1"
    session.placed = [{"designator": p.get("designator"), "primitiveId": p.get("primitiveId")}
                      for p in state.get("placed_components") or []]
    session.wires = len(stubs)
    eng = SchematicEngineer.__new__(SchematicEngineer)
    eng.log = {}
    eng.s = session
    eng.eda = eda
    # 图页 uuid（先挂载工程拿）
    w = session.ensure_session()
    w.reopen_project(pu)
    v0 = eda.run_js(session.session_id,
                    Path(__file__).parent / "tools" / "js" / "ensure_schematic.js",
                    {"projectUuid": pu, "schematicName": session.schematic_name,
                     "pageName": session.page_name}, 180000)
    session.page_uuid = (v0.get("value") or {}).get("pageUuid")
    print(f"工程 {pu} / 图页 {session.page_uuid} / 待补 {len(stubs)} 根")
    r = eng._persist_backfill(stubs)
    print(json.dumps(r, ensure_ascii=False, indent=2)[:800])
    if r.get("persist_ok"):
        print(f"\n{OK_MARK} 持久化补写完成：跨会话 wireCount="
              f"{r.get('cross_session_wireCount')}/{r.get('expected')}")
        return 0
    print(f"\n{BLOCK_MARK} 补写未完成（created={r.get('created')} "
          f"failed={r.get('failed')}）——建议重启嘉立创EDA客户端后重试本命令")
    return 1


# ---------------- eco ----------------

def _cmd_eco(cfg: Config, args: argparse.Namespace) -> int:
    """ECO 增量改版审计（选题 #1 第 3 段：精准增量 + 锁定约束保留 + 闭环复验）。

    离线可复现：只需两份网表 JSON（改版前/后）+ 锁定清单。
    产物：report/eco-diff-<时间戳>.md + report/eco-log.md（追加）。
    退出码：0 = 锁定区零 diff（精准增量）；1 = 越界变更或文件错误。
    """
    from .eco import run_eco_audit
    before = Path(args.before)
    after = Path(args.after)
    for p in (before, after):
        if not p.exists():
            print(f"{BAD_MARK} 网表文件不存在：{p}", file=sys.stderr)
            return 1
    locked_refs = {x.strip() for x in args.lock_ref.split(",") if x.strip()}
    locked_nets = {x.strip() for x in args.lock_net.split(",") if x.strip()}
    try:
        result = run_eco_audit(before, after, args.out,
                               locked_refs=locked_refs, locked_nets=locked_nets,
                               change_desc=args.change)
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        print(f"{BAD_MARK} ECO 审计失败：{exc}", file=sys.stderr)
        return 1
    print("== ECO 增量改版审计 ==")
    print(f"新增器件：{', '.join(result['parts_added']) or '无'}")
    print(f"删除器件：{', '.join(result['parts_removed']) or '无'}")
    print(f"属性变更：{len(result['parts_changed'])} 器件")
    print(f"网络增删：+{len(result['nets_added'])} / -{len(result['nets_removed'])}")
    if result["locked_violations"]:
        print(f"\n{BLOCK_MARK} 锁定区违规 {len(result['locked_violations'])} 处：")
        for v in result["locked_violations"]:
            print(f"  - {v}")
    else:
        print(f"\n{OK_MARK} 锁定区零 diff（已锁定设计约束完整保留）"
              + ("" if not (locked_refs or locked_nets)
                 else f"（锁定 {len(locked_refs)} 器件 / {len(locked_nets)} 网络）"))
    print(f"\n审计报告：{result['report']}")
    print(f"ECO 日志：{Path(args.out) / 'eco-log.md'}")
    return 0 if result["ok"] else 1


# ---------------- run ----------------

def _cmd_run(cfg: Config, args: argparse.Namespace) -> int:
    print(BANNER)
    print(f"一句话诉求：{args.wish}\n")

    # 前置检查 1：EDA 客户端
    eda = EDAClient(cfg)
    detect = eda.detect()
    if not detect.found:
        print(f"{BAD_MARK} 未找到嘉立创EDA专业版 CLI，无法生成工程。", file=sys.stderr)
        print(f"   {detect.note}", file=sys.stderr)
        print("   提示：可先用 `wish2board check <netlist.json>` 离线验证规则引擎。", file=sys.stderr)
        return 2

    # 前置检查 2：路径合规（官方 FAQ：路径含中文/空格会写入失败）
    out_dir = Path(args.out) if args.out else cfg.workspace_dir / "run"
    try:
        eda.check_path_safety(out_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"{BAD_MARK} {exc}", file=sys.stderr)
        return 2

    # 前置检查 3：Provider
    try:
        provider = select_provider(cfg, args.provider)
    except LLMError as exc:
        print(f"{BAD_MARK} {exc}", file=sys.stderr)
        return 2

    print(f"EDA 客户端：{detect.edition} {detect.version}")
    print(f"模型厂商  ：{provider.label()}")
    print(f"输出目录  ：{out_dir.resolve()}")
    print()

    try:
        from .pipeline import run_wish  # 延迟导入：Phase 1 之后才有完整流水线
    except ImportError:
        print(f"{WARN_MARK} 端到端流水线（pipeline）尚未实装。")
        print("  当前进度：Phase 1 —— 已完成 Provider 抽象、Agent loop、eda/lib 工具层、")
        print("            规则引擎与收敛控制器；`wish2board check` 可离线验证校验链路。")
        print("  下一步：接入 stages 定义与 fixers 回写，打通 555 呼吸灯基准。")
        return 3

    confirm = None if args.no_confirm else _cli_confirm
    ask = None if args.no_confirm else _cli_ask
    trace = run_wish(cfg, eda, provider, args.wish, out_dir,
                     on_confirm=confirm, on_ask=ask)
    trace_path = out_dir / "trace.json"
    trace.dump(trace_path)
    print(f"\n运行轨迹：{trace_path}")
    state_path = out_dir / "session-state.json"
    if state_path.is_file():
        print(f"工程快照：{state_path}")
    return 0


def _cmd_draw(cfg: Config, args: argparse.Namespace) -> int:
    """一句话 → 工程化原理图：走同一个真 AgentLoop，阶段链换成 STAGES_DRAW。"""
    print(BANNER)
    print(f"一句话诉求：{args.wish}\n")

    eda = EDAClient(cfg)
    detect = eda.detect()
    if not detect.found:
        print(f"{BAD_MARK} 未找到嘉立创EDA专业版 CLI，无法画图。", file=sys.stderr)
        return 2

    out_dir = Path(args.out) if args.out else cfg.workspace_dir / "draw"
    try:
        eda.check_path_safety(out_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"{BAD_MARK} {exc}", file=sys.stderr)
        return 2

    try:
        provider = select_provider(cfg, args.provider)
    except LLMError as exc:
        print(f"{BAD_MARK} {exc}", file=sys.stderr)
        return 2

    print(f"EDA 客户端：{detect.edition} {detect.version}")
    print(f"模型厂商  ：{provider.label()}")
    print(f"输出目录  ：{out_dir.resolve()}\n")

    from .pipeline import run_draw  # 延迟导入，与 run 一致
    ask = None if args.no_confirm else _cli_ask
    trace = run_draw(cfg, eda, provider, args.wish, out_dir, on_ask=ask)
    trace_path = out_dir / "trace.json"
    trace.dump(trace_path)

    verdict_file = out_dir / "draw-verdict.json"
    print(f"\n运行轨迹：{trace_path}")
    print(f"工具调用：{len(trace.tool_calls)} 次 / 阶段：{len(trace.stages)} 个 "
          f"/ 收敛：{trace.converged} / 致命错误：{trace.drc_errors_final}")
    if verdict_file.is_file():
        v = json.loads(verdict_file.read_text(encoding="utf-8"))
        print(f"工程：{v.get('project')} / 器件 {v.get('components')} / 短桩 {v.get('stubs')} "
              f"/ NC X {v.get('nc_x')} / DRC 警告 {v.get('sch_drc', {}).get('warnings')}")
        print(f"功能闭环：{'成立' if v.get('closure_ok') else '不成立'} / "
              f"网名 {len(v.get('net_endpoints') or {})} 个 / "
              f"逐脚空网络 {len(v.get('pins_without_net') or [])} 个")
        for bad in v.get("closure_violations") or []:
            print(f"  [闭环缺陷] {bad}")
        print("图片：")
        for f in v.get("files") or []:
            print(f"  - {f}")
    return 0


def _cli_ask(question: str, options: list[str]) -> str:
    """ask_user 工具的 CLI 交互实现（非交互模式下 pipeline 自动降级）。"""
    print(f"\n{'-' * 60}")
    print(f"【Agent 提问】{question}")
    for i, opt in enumerate(options or [], 1):
        print(f"  {i}. {opt}")
    print("-" * 60)
    try:
        answer = input("你的回答：").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""
    # 纯数字且在选项范围内 → 展开为选项原文
    if answer.isdigit() and options and 1 <= int(answer) <= len(options):
        answer = options[int(answer) - 1]
    return answer


def _cli_confirm(interrupt: Any) -> bool:
    """确认点交互（决策②：B 方案，两个确认点）。"""
    print(f"\n{'=' * 60}")
    print(f"【确认点：{interrupt.stage}】")
    print("=" * 60)
    print(interrupt.payload or "（无内容）")
    print("=" * 60)
    try:
        answer = input("确认继续？[Y/n] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer in ("", "y", "yes")


if __name__ == "__main__":
    raise SystemExit(main())
