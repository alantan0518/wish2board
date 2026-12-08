"""端到端流水线：一句话 → 可打样的板子。

当前进度（Phase 1）：阶段定义 + 确认点 + 轨迹记录已就绪；
`eda.*` 回写动作（放器件/连线/布线）待 Phase 2 接入。

设计原则：
    1. 每阶段只暴露该阶段允许的工具（收窄 LLM 行动空间 = 降低幻觉与跑偏）
    2. 决策②（已确认）：两个确认点 —— 框图后、网表报告后
       理由：a) 差异化价值需要演示空间（"让小白看懂设计"）
             b) 官方评审要求演示"条件变化或出现异常时如何处理"
             c) 在错误扩散前拦住，比 PCB 布完再返工便宜得多
    3. 每个阶段产出落盘（规格书/框图/审查报告），既是交付物也是评审证据
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .agent import AgentLoop, ConfirmInterrupt, Stage, ToolDef, Trace
from .config import Config
from .provider import Provider
from .rules import RULES
from .rules.report import load_catalog, render, write_report
from .tools import ComponentLibrary, EDAClient
from .config import rules_search_paths

# ---------- 阶段定义（决策②：两个确认点）----------

STAGES: list[Stage] = [
    Stage(
        name="clarify",
        instruction=(
            "第 1 步·引导式许愿：用户只给了一句话，你需要反问补齐关键参数，"
            "最多问 5 轮。必须问清：供电方式、主控偏好、对外接口、板子尺寸限制、"
            "预算档位、手焊还是贴片。不要替用户臆测，缺失参数一律问。"
        ),
        allowed_tools=["ask_user", "write_spec"],
    ),
    Stage(
        name="arch",
        instruction=(
            "第 2 步·架构可视化：把规格拆成功能块（电源/主控/接口/传感器/执行），"
            "推导块间连线（协议、电平、方向），给出版型分区建议。"
            "必须用中文说明每个块是干嘛的、对应用户哪句话 —— 用户是 PCB 初学者，"
            "看不懂原理图，你的输出要让他看懂。"
        ),
        allowed_tools=["arch_decompose", "arch_derive_links", "arch_plan_layout", "render_arch"],
        confirm_after=True,          # ← 确认点 1：框图 + 连接关系表
    ),
    Stage(
        name="select",
        instruction=(
            "第 3 步·器件选型：只能调用 search_components 实查立创商城，"
            "从返回的 candidates 里选 lcsc_id。严禁自行编造型号或立创编号 —— "
            "place_component 会拒绝任何未经实查的编号。优先选有货、封装 ≥0603（手焊友好）的料。"
        ),
        allowed_tools=["search_components", "component_stock", "component_alternatives"],
    ),
    Stage(
        name="schematic",
        instruction=(
            "第 4 步·原理图生成：按架构框图放置器件并连线。"
            "每次写入后必须等屏障再读（Source API 是异步的），不要把旧快照当成写入失败。"
        ),
        allowed_tools=["eda_new_project", "eda_place_component", "eda_wire", "eda_export_netlist"],
    ),
    Stage(
        name="verify",
        instruction=(
            "第 5 步·网表校验：跑规则引擎（确定性代码，不要自己判断对错），"
            "读它的结构化输出，对可自动修复项执行修复，对需人工项如实报告。"
            "禁止跳过校验直接进入 PCB。"
        ),
        allowed_tools=["run_rule_scan", "apply_fix", "write_review_report"],
        confirm_after=True,          # ← 确认点 2：网表审查报告
    ),
    Stage(
        name="pcb",
        instruction=(
            "第 6 步·PCB：创建 PCB、导入变更、布局布线。布局遵循 arch_plan_layout 的分区建议"
            "（电源靠输入、晶振靠主控、接口靠板边、去耦靠近对应电源脚）。"
        ),
        allowed_tools=["eda_create_pcb", "eda_import_changes", "eda_autoroute", "eda_run_drc"],
    ),
    Stage(
        name="converge",
        instruction=(
            "第 7 步·收敛：DRC 有错就按根因聚类修复后重跑，最多 8 轮。"
            "同一根因重复尝试仍不收敛时，停止自动修复并如实升级给用户 —— "
            "严禁谎报 DRC 已清零。"
        ),
        allowed_tools=["eda_run_drc", "apply_fix", "escalate_to_user"],
    ),
    Stage(
        name="export",
        instruction=(
            "第 8 步·导出交付：导出 Gerber、BOM、坐标文件，校验非空；"
            "生成验收报告与小白设计讲解（说明为什么这么设计）。"
            "若仍有 E 级未解决问题，拒绝导出并说明原因。"
        ),
        allowed_tools=["eda_export_gerber", "eda_export_bom", "eda_export_pickplace",
                       "verify_outputs", "write_acceptance"],
    ),
]

SYSTEM_PROMPT = """你是 Wish2Board，一个面向 PCB 初学者的硬件开发 Agent。

你的用户是【没有系统硬件训练的新手】。他可能抄得动原理图，但看不懂各功能块的作用、
不知道块之间怎么连、不知道怎么摆到板框里。所以你必须：

1. 说人话：报错和解释都要讲【后果】，不要堆术语。
   好例子："少了这两颗 5.1k 电阻，用 C-to-C 线连接时充电器根本不给电，板子看起来完全没反应。"
   坏例子："CC 引脚缺少 Rd 下拉，不符合 USB PD 规范。"

2. 不许编造：器件型号、立创编号、封装、库存，一律来自 search_components 的实查结果。
   查不到就说查不到，绝不猜。编错一个编号，用户下单就是废板。

3. 不许假装成功：规则引擎说没过就是没过，DRC 说没清零就是没清零。
   做不到时如实报告"哪一步卡住、为什么、需要用户决定什么"。这是硬性要求。

4. 每阶段只干该阶段的事：不跳步、不提前布局、不在原理图没校验通过时进 PCB。

5. 遇到需要设计意图判断的问题（比如某根悬空线该接谁），停下来问用户，不要自作主张。
"""


def build_tools(eda: EDAClient, lib: ComponentLibrary, out_dir: Path) -> dict[str, ToolDef]:
    """构造工具表。

    Phase 1：已实装 = 确定性工具（规则校验、报告、实查框架、架构渲染）
    Phase 2：待实装 = eda.* 回写动作（放器件、连线、布线、导出）
    """
    tools: dict[str, ToolDef] = {}

    # ---- 确定性工具（已实装，可离线复现）----
    def _run_rule_scan(netlist_json: str) -> dict[str, Any]:
        from .rules import parse_normalized, scan, summary
        netlist = parse_normalized(json.loads(netlist_json))
        violations = scan(netlist)
        return {"ok": True, "summary": summary(violations),
                "violations": [v.as_dict() for v in violations]}

    tools["run_rule_scan"] = ToolDef(
        name="run_rule_scan",
        description="对归一化网表 JSON 跑规则引擎（确定性代码，不走 LLM），返回结构化命中列表。",
        parameters={
            "type": "object",
            "properties": {"netlist_json": {"type": "string", "description": "归一化网表 JSON 字符串"}},
            "required": ["netlist_json"],
        },
        handler=_run_rule_scan,
    )

    def _write_review_report(netlist_json: str, project: str = "") -> dict[str, Any]:
        from .rules import parse_normalized, scan
        netlist = parse_normalized(json.loads(netlist_json))
        catalog = load_catalog(rules_search_paths(Config.load()))
        content = render(netlist, scan(netlist), catalog_total=len(catalog) or len(RULES),
                         project_name=project)
        path = write_report(content, out_dir / "report", stem=f"netlist-review-{project or 'project'}")
        return {"ok": True, "path": str(path)}

    tools["write_review_report"] = ToolDef(
        name="write_review_report",
        description="生成中文网表审查报告（Markdown），含结论、工程体检、问题明细与修法。",
        parameters={
            "type": "object",
            "properties": {
                "netlist_json": {"type": "string"},
                "project": {"type": "string", "description": "工程名"},
            },
            "required": ["netlist_json"],
        },
        handler=_write_review_report,
    )

    def _search_components(keyword: str, limit: int = 10) -> dict[str, Any]:
        return lib.search(keyword, limit=limit)

    tools["search_components"] = ToolDef(
        name="search_components",
        description=(
            "实查立创商城器件。返回真实立创编号/型号/封装/库存/价格。"
            "只能从返回的 candidates 里选 lcsc_id，禁止自行编造。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "如 '0603 100nF 电容' 或 'ESP32-C3'"},
                "limit": {"type": "integer", "description": "返回候选数上限，默认 10"},
            },
            "required": ["keyword"],
        },
        handler=_search_components,
    )

    tools["component_stock"] = ToolDef(
        name="component_stock",
        description="查询已实查器件的库存状态。",
        parameters={
            "type": "object",
            "properties": {"lcsc_id": {"type": "string"}},
            "required": ["lcsc_id"],
        },
        handler=lambda lcsc_id: lib.stock(lcsc_id),
    )

    tools["component_alternatives"] = ToolDef(
        name="component_alternatives",
        description="缺货或停产时查找同参数有货替代料。",
        parameters={
            "type": "object",
            "properties": {
                "lcsc_id": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["lcsc_id"],
        },
        handler=lambda lcsc_id, limit=5: lib.alternatives(lcsc_id, limit=limit),
    )

    def _escalate_to_user(question: str, options: list[str] | None = None) -> dict[str, Any]:
        return {"ok": True, "escalated": True, "question": question, "options": options or []}

    tools["escalate_to_user"] = ToolDef(
        name="escalate_to_user",
        description=(
            "遇到需要设计意图判断、或同一根因反复修不好时，如实升级给用户。"
            "严禁用猜测代替提问。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "用人话描述卡在哪、需要用户决定什么"},
                "options": {"type": "array", "items": {"type": "string"}, "description": "可选方案"},
            },
            "required": ["question"],
        },
        handler=_escalate_to_user,
    )

    # ---- Phase 2 待实装：eda.* 回写动作 ----
    def _not_implemented(action: str):
        def handler(**kwargs):
            return {
                "ok": False,
                "error": f"{action} 尚未实装（Phase 2）",
                "note": "当前 Phase 1 已完成：Provider 抽象 / Agent loop / 规则引擎 / 收敛控制器 / "
                        "器件实查框架 / CLI 封装与探测。eda.* 回写动作待接入。",
                "received": kwargs,
            }
        return handler

    pending = [
        ("ask_user", "向用户提问以补齐缺失参数"),
        ("write_spec", "写出结构化规格书"),
        ("arch_decompose", "把许愿拆成功能块"),
        ("arch_derive_links", "推导功能块之间的连线关系"),
        ("arch_plan_layout", "给出版型分区布局建议"),
        ("render_arch", "渲染功能块框图（中文标注）"),
        ("eda_new_project", "新建 .eprj3 工程"),
        ("eda_place_component", "按实查到的 lcsc_id 放置器件（白名单强制校验）"),
        ("eda_wire", "原理图连线"),
        ("eda_export_netlist", "导出网表（供规则引擎校验）"),
        ("apply_fix", "执行规则的自动修复动作并回写工程"),
        ("eda_create_pcb", "创建 PCB 并设置板框/叠层"),
        ("eda_import_changes", "原理图变更导入 PCB"),
        ("eda_autoroute", "自动布线"),
        ("eda_run_drc", "运行 DRC 并返回违规清单"),
        ("eda_export_gerber", "导出 Gerber"),
        ("eda_export_bom", "导出 BOM"),
        ("eda_export_pickplace", "导出贴片坐标文件"),
        ("verify_outputs", "校验导出产物存在且非空"),
        ("write_acceptance", "生成验收报告与小白设计讲解"),
    ]
    for name, desc in pending:
        tools[name] = ToolDef(
            name=name,
            description=f"{desc}【Phase 2 待实装】",
            parameters={"type": "object", "properties": {}},
            handler=_not_implemented(name),
        )

    return tools


def run_wish(
    cfg: Config,
    eda: EDAClient,
    provider: Provider,
    wish: str,
    out_dir: Path,
    on_confirm: Callable[[ConfirmInterrupt], bool] | None = None,
    verbose: bool = True,
) -> Trace:
    """从一句话跑完整链路（决策②：两个确认点）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    eda.check_path_safety(out_dir)

    lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
    tools = build_tools(eda, lib, out_dir)

    loop = AgentLoop(
        cfg=cfg,
        tools=tools,
        stages=STAGES,
        system_prompt=SYSTEM_PROMPT,
        provider_name=provider.spec.name,
        on_confirm=on_confirm,
        verbose=verbose,
    )
    trace = loop.run(wish)

    # BOM 合规审计（官方验收硬指标：全立创编号且有货）
    audit = lib.audit()
    (out_dir / "bom-audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return trace
