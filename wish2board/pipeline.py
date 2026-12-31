"""端到端流水线：一句话 → 可打样的板子。

Phase 2（2026-12-08）：20 个占位工具全部绑定真实实现。
    - eda_* 回写动作 → BoardSession（会话/工程/坐标全由代码保管）
    - arch_* 架构工具 → 确定性渲染落盘（框图/连线表/分区建议）
    - ask_user → 非阻塞队列（on_ask 回调，CLI 注入 input）
    - apply_fix → 确定性修复计划（deterministic 类），tool/manual 类如实报告
    - verify_outputs / write_acceptance → 产物校验 + 验收报告落盘

设计原则：
    1. 每阶段只暴露该阶段允许的工具（收窄 LLM 行动空间 = 降低幻觉与跑偏）
    2. 决策②（已确认）：两个确认点 —— 框图后、网表报告后
    3. 每个阶段产出落盘（规格书/框图/审查报告），既是交付物也是评审证据
    4. LLM 只传"意图参数"（谁连谁、放什么料），坐标/uuid 等易错信息
       一律由 BoardSession 代码保管 —— 这是对"AI 幻觉出废板"的结构性防御
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from .agent import AgentLoop, ConfirmInterrupt, Stage, ToolDef, Trace
from .cases import CASE_USB_AMMETER, expand_modules, get_case
from .config import Config, rules_search_paths
from .provider import Provider
from .rules import (PCB_RULES, RULES, export_gate, normalize_pcb_raw,
                    parse_netlist, parse_pcb, registered_total, scan_all)
from .rules.report import design_catalog_total, load_catalog, render, write_report
from .tools import ComponentLibrary, EDAClient
from .tools.engineer import SchematicEngineer
from .tools.session import BoardSession

# ---------- 阶段定义（决策②：两个确认点）----------

STAGES: list[Stage] = [
    Stage(
        name="clarify",
        instruction=(
            "第 1 步·引导式许愿：用户只给了一句话，你需要反问补齐关键参数，"
            "最多问 5 轮。必须问清：供电方式、主控偏好、对外接口、板子尺寸限制、"
            "预算档位、手焊还是贴片。不要替用户臆测，缺失参数一律问。"
            "参数齐了（或用户明确说'你定'）就调用 write_spec 落盘规格书。"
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
            "调用顺序：arch_decompose → arch_derive_links → arch_plan_layout → render_arch，"
            "render_arch 会生成框图文件，把文件路径展示给用户确认。"
        ),
        allowed_tools=["arch_decompose", "arch_derive_links", "arch_plan_layout",
                       "render_arch", "ask_user"],
        confirm_after=True,          # ← 确认点 1：框图 + 连接关系表
    ),
    Stage(
        name="select",
        instruction=(
            "第 3 步·器件选型：只能调用 search_components 实查立创商城，"
            "从返回的 candidates 里选 lcsc_id。严禁自行编造型号或立创编号 —— "
            "eda_place_component 会拒绝任何未经实查的编号。优先选有货、封装 ≥0603（手焊友好）的料。"
            "注意商城实查 ≠ EDA 来源库可放置：MF 系列直插电阻等部分器件实测 DEVICE_NOT_FOUND，"
            "电阻类优先选 R0603/R0805 贴片封装（来源库覆盖率高）。"
            "本阶段只选型不落图，把选好的料（位号用途 + lcsc_id）整理成清单输出。"
        ),
        allowed_tools=["search_components", "component_stock", "component_alternatives", "ask_user"],
    ),
    Stage(
        name="schematic",
        instruction=(
            "第 4 步·原理图生成：先 eda_new_project 建工程，再逐个 eda_place_component 放器件"
            "（只传实查到的 lcsc_id，坐标由系统自动排布，每行 5 颗收在 A4 图框内），"
            "然后 eda_get_pin_table 查引脚名，"
            "用 eda_wire 按【位号+引脚名】连线（同名 net 自动并入同一网络；"
            "导线两端都必须落在引脚端点，不要留悬挂线头）。"
            "**网名一致性铁律**：同一电气网络自始至终只用一个 net 名——"
            "电源网叫 VBUS 就全板都叫 VBUS，禁止中途换名（VCC_SW/LED_DRV 这类"
            "别名混用会让 DRC 报「网络标识与导线名不一致」并造成网冲突）。"
            "**单脚单网铁律（禁止拿同一脚当万能锚点）**：一个引脚只能属于【一个】net。"
            "禁止反复用同一个引脚（典型错误：拿 U2 的 GND 脚当'万能接地锚点'去连所有接地脚）"
            "——同名 net 自动并网，这样会把本该独立的网（VBUS/VCC_SW/信号网…）"
            "全并进那一个网，网表塌缩、上电即烧。正确做法：每条 eda_wire 的 from/to 两端"
            "都用【该网络自己的引脚】；要连的网若还没引脚可连，先从该网的真实器件引脚起头。"
            "若一个引脚已被接错网，先用 eda_disconnect_pin 退网，再用 eda_wire 连新网。"
            "**连线彻底性铁律**：放完全部器件后必须一口气把所有网连完再收尾——"
            "每一颗 IC 的电源脚（VCC/VDD）和 GND 脚都必须连（漏一个芯片就不工作）、"
            "每个信号网两端都要接、全部电阻电容都要接入电路。禁止只连了部分就调用"
            " finalize——半成品连线比断线更难修。数量自检：连线数应 ≥ 器件数 × 1.5。"
            "全部连完后依次调用 eda_save_schematic → eda_finalize_schematic "
            "（自动给未用引脚打 X、跑原理图 DRC、**跨会话持久化验证**）→ eda_export_netlist 导出网表。"
            "**空网表硬闸门**：finalize 返回的 netlist 若 components 为空或引脚大面积无网络，"
            "说明器件/连线未真正落图——此时必须重放器件重连（工程上下文在 session 里没丢），"
            "严禁导出空网表进入下一阶段。"
            "原理图 DRC 未清零（sch_drc.passed=false）或持久化验证未通过（persisted.ok=false）时"
            "不得进入 PCB 阶段，须在遗留问题里如实标注（可用 eda_verify_persist 复检）。"
            "若中途报 PROJECT_NOT_FOUND（会话掉工程）：系统会自动重挂载原工程并重试，"
            "你**不要**调 eda_new_project 新建（那会丢掉已放的器件）——继续下一步即可。"
            "若某颗料报 DEVICE_NOT_FOUND，按返回的 action 换关键词重新 search_components 实查"
            "并选其它候选（贴片优先），不要把同一系列反复试 8 次。"
        ),
        allowed_tools=["eda_new_project", "eda_place_component", "eda_get_pin_table",
                       "eda_wire", "eda_disconnect_pin", "eda_save_schematic",
                       "eda_finalize_schematic", "eda_verify_persist",
                       "eda_export_netlist", "ask_user"],
    ),
    Stage(
        name="verify",
        instruction=(
            "第 5 步·网表校验：把 eda_export_netlist 返回的网表 JSON 原文传给 run_rule_scan"
            "（确定性代码，不要自己判断对错），读它的结构化输出；"
            "对 fix_kind=deterministic 的命中调用 apply_fix 拿修复计划并如实执行/报告，"
            "tool/manual 类如实写进报告。最后 write_review_report 生成中文审查报告。"
            "**原理图 DRC 必须补跑**：若 schematic 阶段没能调用 eda_finalize_schematic"
            "（如连线用满轮次），本阶段【必须】调用它补做原理图收尾——"
            "未用引脚打 X、原理图 DRC（sch_drc.passed）、跨会话持久化验证（persisted.ok）。"
            "读取 sch_drc.passed 与 persisted.ok；任一未通过如实记入遗留问题，"
            "原理图 DRC 未清零不得进入 PCB。本阶段已含该工具与 eda_export_netlist。"
            "禁止跳过校验直接进入 PCB。"
        ),
        allowed_tools=["run_rule_scan", "apply_fix", "write_review_report", "ask_user",
                       # v24：原理图 DRC 补跑（schematic 轮次用满时 finalize 没跑成）
                       "eda_finalize_schematic", "eda_export_netlist"],
        confirm_after=True,          # ← 确认点 2：网表审查报告
    ),
    Stage(
        name="pcb",
        instruction=(
            "第 6 步·PCB：eda_create_pcb 确保 PCB 存在（幂等），"
            "eda_import_changes 把原理图变更导入 PCB 并自动布局，"
            "且【强制】在导入后做 NET-005 网表一致性复核：差异非 0 会返回失败、"
            "严禁继续画板框或布线，必须先回原理图修网名/接线/NC 并重新导入。"
            "然后【必须】eda_set_board_outline 画板框（新建的 PCB 没有板框，"
            "缺板框时布线引擎会拒绝工作、所有引脚都布不通），"
            "再 eda_autoroute 自动布线，接着【必须】eda_pour 铺顶/底层 GND 铜并重建覆铜区域，"
            "然后 eda_run_drc 跑设计规则检查，最后 eda_collect_pcb_snapshot 采集 PCB 真实数据快照。"
            "调用顺序：导入布局 → **eda_set_design_rules（改规则）** → 板框 → "
            "布线 → 铺铜 → DRC → 采集快照 → 发现 ASM-001 重叠时调 "
            "eda_move_pcb_components 散开。"
            "**布线后严禁重导入铁律（指不带 sync 的直接重导）**：eda_import_changes 会触发自动布局——把"
            "已摆好的器件重排，而布好的走线留在原位 → 走线/焊盘全部错位"
            "（187 错实测）。布线后发现问题只允许：move_pcb_components 挪器件"
            "→ set_design_rules 改规则 → 重跑 autoroute（全拆重布）。"
            "**例外——原理图改了要同步**：若你在原理图侧改了连线（网表变了），"
            "PCB 网表就会与原理图不一致（DRC 报 Netlist Error）。此时必须走同步路径："
            "`eda_import_changes(sync_schematic=true)`（工具会先清掉旧走线再重导入，"
            "不会出现旧走线错位）→ 重跑 eda_set_board_outline → eda_autoroute → "
            "eda_pour → eda_run_drc。只有带 sync_schematic=true 才允许在布线后调用。"
            "铺铜返回 ok=false 时如实记录、不得谎报；采集快照是让 PCB-001 / ASM-001 "
            "两条规则能真正执行的唯一数据来源。"
        ),
        allowed_tools=["eda_create_pcb", "eda_import_changes", "eda_set_design_rules",
                       "eda_move_pcb_components", "eda_set_board_outline", "eda_clear_pcb_routes",
                       "eda_autoroute", "eda_pour", "eda_run_drc",
                       "eda_collect_pcb_snapshot", "ask_user"],
    ),
    Stage(
        name="converge",
        instruction=(
            "第 7 步·收敛：DRC 有错就按根因聚类修复后重跑，最多 8 轮。"
            "可用手段：apply_fix（规则级修复计划）+ 重跑 eda_run_drc。"
            "**布线后严禁【不带 sync 的】重导入**：直接 eda_import_changes 会触发"
            "重布局 → 走线焊盘错位 → DRC 爆炸；要重布线直接重跑 eda_autoroute"
            "（它会替换全部走线）。"
            "**原理图改了必须同步**：本阶段若发现 DRC 报 Netlist Error（原理图与 PCB "
            "网表不一致），说明原理图被修改过——不要试图本阶段直接 eda_wire（改原理图"
            "不在本阶段白名单里，会被拒），正确做法是调 "
            "`eda_import_changes(sync_schematic=true)` 清旧走线并重新导入，"
            "然后重跑 eda_set_board_outline → eda_autoroute → eda_pour → eda_run_drc。"
            "DRC 清零后【必须】调用 run_rule_scan 复跑一次完整规则扫描："
            "此时已有 PCB 数据快照，会执行全部 34 条校验器（32 条网表侧 + PCB-001 / ASM-001）。"
            "读返回的 rules_executed / pcb_rules_executed / summary；"
            "若 rules_executed 仍是 32 条说明快照没采集成功，先 eda_collect_pcb_snapshot 再复跑。"
            "**PCB 规则阻断的修复工具在本阶段白名单内**：PCB-001（缺 PWR 导线规则/"
            "PWR_Class 网络类）→ 调 eda_set_design_rules(power_nets=[...电源网...])；"
            "ASM-001（器件轮廓重叠）→ 调 eda_move_pcb_components（自动散开，或传 "
            "moves=[{designator,x,y}] 指定挪动），然后重新 eda_collect_pcb_snapshot "
            "+ run_rule_scan 复核。修完任一 PCB 侧 E 级后必须重跑 eda_run_drc 确认几何无回归。"
            "**自动布线不收敛（routabitity<1 / 飞线残留）**：先 eda_set_board_outline(margin_mil=150) "
            "放大板框给绕线留空间，再 eda_clear_pcb_routes 清线（旧走线会占死通道让漏网网永远布不通），"
            "然后重跑 eda_autoroute → eda_pour → eda_run_drc。重试 2 次仍不收敛就 escalate_to_user。"
            "E 级未解决的阻断项要如实写进验收报告，不得假装通过。"
            "同一根因重复尝试仍不收敛时，停止自动修复并 escalate_to_user 如实升级 —— "
            "严禁谎报 DRC 已清零。DRC 清零或用户拍板后才能进入导出。"
        ),
        allowed_tools=["eda_run_drc", "eda_collect_pcb_snapshot", "run_rule_scan",
                       "apply_fix", "escalate_to_user", "ask_user",
                       # v24 同步路径：原理图改了要 sync 重导入 + 重布线
                       "eda_import_changes", "eda_set_board_outline",
                       "eda_autoroute", "eda_pour",
                       # v26（12-31 第 15 跑）：PCB-001 / ASM-001 的修复工具
                       # 之前不在白名单 → Agent 报「挪不动器件/建不了 PWR 规则」
                       "eda_set_design_rules", "eda_move_pcb_components",
                       # v26：autoroute 不收敛时清线重布
                       "eda_clear_pcb_routes", "eda_autoroute"],
    ),
    Stage(
        name="export",
        instruction=(
            "第 8 步·导出交付：依次 eda_export_gerber / eda_export_bom / eda_export_pickplace，"
            "再 verify_outputs 校验产物非空。"
            "**EXPORT-001 导出红线（代码级闸门，不靠自觉）**：三个导出工具在 DRC 未真实通过、"
            "PCB 快照未采集、全量扫描未跑满或 E 级>0、快照后未重扫时【直接拒绝执行】"
            "（返回 ok=false + gate=EXPORT-001 + failures 清单）。收到拒绝时严禁绕过——"
            "按 failures 补前置条件：eda_run_drc 清零 → eda_collect_pcb_snapshot → "
            "run_rule_scan 跑满全量且 E 级=0，然后重新导出。"
            "（补前置条件的工具已在本阶段白名单内，可直接调用；补不齐就如实写进验收报告。）"
            "最后 write_acceptance 生成验收报告，并在回复里给 PCB 初学者讲明白这块板子"
            "（每个功能块为什么存在、对应他哪句诉求）。"
        ),
        allowed_tools=["eda_export_gerber", "eda_export_bom", "eda_export_pickplace",
                       "verify_outputs", "write_acceptance", "ask_user",
                       # v24：EXPORT-001 被拒时按 action 补前置条件的工具
                       # （之前白名单不含它们 → 指引调不到 → 死锁）
                       "eda_run_drc", "eda_collect_pcb_snapshot", "run_rule_scan"],
    ),
]

# ---------- 只画原理图的阶段链（draw 命令用，同样是真 AgentLoop） ----------

STAGES_DRAW: list[Stage] = [
    Stage(
        name="clarify",
        instruction=(
            "第 1 步·确认范围：本次任务只画【原理图】，不生成 PCB、不布线、不导出 Gerber。"
            "用户要求的范围是「最小可用闭环」：LDO 实体供电（+5V→3V3）、MCU 实体读 ADC、"
            "USB 输入→输出直通，不是只摆几个器件的示意框图。"
            "若关键参数缺失，最多用 ask_user 问 1 轮；非交互模式下 ask_user 返回 answered=false，"
            "此时按参考设计库默认范围继续，并在最终说明里如实标注未经确认。"
            "不要臆造器件型号或立创编号。"
        ),
        allowed_tools=["ask_user"],
        max_turns=12,
    ),
    Stage(
        name="design",
        instruction=(
            "第 2 步·设计拆解：必须调用 case_library 读取参考设计库，"
            "理解「USB 简易电流表」的 6 个功能分区、每个分区的作用、对外网名端口、"
            "以及哪些立创编号已实机验证可放置。特别要讲清楚功能链路："
            "VBUS→F1→+5V→TLV75733PDBVR→3V3（LDO 是电源网的有源器件）；"
            "10mΩ 采样电阻串在 IN+/IN- 之间、IN- 直连 USB-A 输出 VCC、D+/D- 直通；"
            "INA199→ADC_CURRENT→MCU PA1、分压→ADC_VOLTAGE→MCU PA2。"
            "用户已明确否决「用 2P 端子占位代替实体芯片」和「菱形装饰图形」，"
            "参考库里这两类都已移除，禁止重新引入。"
            "然后决定采纳哪些模块：建议全选 6 个（闭环最强），裁剪会破坏闭环时不要裁。"
            "参考设计库里的器件编号已实查验证，禁止自行编造新编号。"
        ),
        allowed_tools=["case_library", "ask_user"],
        max_turns=14,
    ),
    Stage(
        name="schematic",
        instruction=(
            "第 3 步·落图：调用 eda_engineer_schematic，传入选定的 module_ids、"
            "project_name（纯英文，不要空格/中文）、title。"
            "该工具自动完成：6 个矩形分区框+标题、对端网名文字说明、电源/地符号就近放置、"
            "每个引脚 40mil 网名短桩（零跨模块长线）、未用脚打 X、"
            "原理图 DRC 自验、网表逐脚审计、**功能闭环硬闸门**、同会话导出 PNG + SVG。"
            "闭环闸门逐条校验：每个网名≥2 端点、3V3 由 LDO U1.5 产生、"
            "ADC_CURRENT/ADC_VOLTAGE 落到 MCU U4.11/U4.12、USB D±/IN- 同时连输入与输出连接器。"
            "你必须读工具返回的 closure_ok / closure_violations / sch_drc / pins_without_net，"
            "如实报告闭环是否成立、还有哪些警告、图片文件路径是什么。"
            "严禁谎报闭环成立或 DRC 清零，严禁说「画完了」却不给文件路径。"
        ),
        allowed_tools=["eda_engineer_schematic", "ask_user"],
        max_turns=14,
    ),
]

DRAW_SYSTEM_PROMPT = """你是 Wish2Board，一个面向 PCB 初学者的硬件开发 Agent。

本次任务是【只画一张工程化原理图】，不是生成可打样的 PCB。画法标准来自用户提供的
真实工程图 1.pdf：矩形功能分区框 + 标题、电源/地符号就近放置、每个引脚只画短桩
并标网名、模块之间靠同名网络对接、未使用引脚一律打 X、去耦电容紧贴电源脚。

用户已否决两件事，绝不能再犯：
  A. 「摆件式 / 接口定义图」——用 2P 端子占位代替 LDO、MCU、Type-C 实体芯片，
     导致 3V3 无源、ADC 无人读、USB 没有输出直通，功能根本不成立；
  B. 菱形装饰图形——它是 Source 多边形，不进网表、不承载电气，看着像端口其实没用。
     对端/本端语义改用文字说明表达。

优先级：**功能闭环 > 画法规范 > DRC 清零**。DRC 只检查电气规则，一张没有 MCU、
没有电源芯片的图照样能「致命 0」，所以最终验收以 closure_ok 为准。

硬性纪律：
1. 不许编造立创编号、器件型号、库存。参考设计库 case_library 里的编号均已实机验证。
2. 不许假装成功。闭环不成立就说不成立，DRC 有致命/错误/警告都要如实说明。
3. LLM 只负责「设计意图」：选哪些模块、工程叫什么、网名要不要改。
   坐标 / uuid / 引脚端点 / 栅格对齐一律由工具代码算，你不要自己算坐标。
4. 说人话：用户是硬件新手，解释每个模块的作用与后果，不要堆术语。
5. 最终回复必须给出图片文件路径、闭环审计结论与逐脚网络审计结论。
"""


SYSTEM_PROMPT = """你是 Wish2Board，一个面向 PCB 初学者的硬件开发 Agent。

你的用户是【没有系统硬件训练的新手】。他可能抄得动原理图，但看不懂各功能块的作用、
不知道块之间怎么连、不知道怎么摆到板框里。所以你必须：

1. 说人话：报错和解释都要讲【后果】，不要堆术语。
   好例子："少了这两颗 5.1k 电阻，用 C-to-C 线连接时充电器根本不给电，板子看起来完全没反应。"
   坏例子："CC 引脚缺少 Rd 下拉，不符合 USB PD 规范。"

2. 不许编造：器件型号、立创编号、封装、库存，一律来自 search_components 的实查结果。
   查不到就说查不到，绝不猜。编错一个编号，用户下单就是废板。
   eda_place_component 有白名单硬拦截：没实查过的编号会被直接拒绝。

3. 不许假装成功：规则引擎说没过就是没过，DRC 说没清零就是没清零。
   做不到时如实报告"哪一步卡住、为什么、需要用户决定什么"。这是硬性要求。

4. 每阶段只干该阶段的事：不跳步、不提前布局、不在原理图没校验通过时进 PCB。

5. 遇到需要设计意图判断的问题（比如某根悬空线该接谁），用 ask_user 停下来问，不要自作主张。

6. 连线用 eda_wire（位号+引脚名，如 U1 的 3 脚连 R1 的 1 脚，net 名自己起但要一致：
   同一根电气网络的所有连线传同一个 net 名）。不知道引脚名就先 eda_get_pin_table 查。
"""


def _is_netlist_error(err: Any) -> bool:
    """判断 DRC 错误项是否是客户端的 Netlist Error（Import Changes 检查）。"""
    if not isinstance(err, dict):
        return False
    name = str(err.get("name") or "")
    if name == "Netlist Error":
        return True
    inner = err.get("list")
    if isinstance(inner, list):
        return any(_is_netlist_error(x) for x in inner)
    et = str(err.get("errorType") or err.get("errorObjType") or "")
    return et == "Netlist Error"


def _filter_netlist_false_positives(
        errors: list[Any], netlist_consistent: bool) -> tuple[list[Any], list[Any]]:
    """剔除客户端 DRC 的 Netlist Error 误报（方案 1，2026-12-30）。

    背景（555 第 10 跑实测）：客户端 pcb_Drc.check 的 Netlist Error 对应
    sys_Tool.netlistComparison 的 "Import Changes" 检查——该 API 在本版本
    PCB 侧返回空网表（net2:[]），恒报 "PCB and schematic netlist does not
    match"，与本地 Protel2 双侧比对（差异 0）矛盾。当本地 NET-005 比对
    三项差异为 0（netlist_consistent=True）时，这个 Netlist Error 是已知
    误报，把它剔除；其他类型错误原样保留。

    返回 (保留的 errors, 被剔除的 errors)。netlist_consistent=False 时
    不剔除（真不一致要留着）。
    """
    if not netlist_consistent:
        return list(errors), []
    kept: list[Any] = []
    dropped: list[Any] = []
    for e in errors:
        (dropped if _is_netlist_error(e) else kept).append(e)
    return kept, dropped


def build_tools(
    cfg: Config,
    eda: EDAClient,
    lib: ComponentLibrary,
    session: BoardSession,
    out_dir: Path,
    on_ask: Callable[[str, list[str]], str] | None = None,
) -> tuple[dict[str, ToolDef], dict[str, Any]]:
    """构造全部 35 个工具（Phase 2 无占位；+board_outline / +pour / +collect_pcb_snapshot / +verify_persist）。

    状态持有：`session` 保管会话/工程/坐标；`lib` 保管实查白名单；
    闭包变量保管架构中间产物（blocks/links/layout）与网表缓存。
    LLM 只见"意图参数"，不见 uuid/坐标 —— 结构性防幻觉。

    返回 (tools, gates)：gates 是跨工具硬闸门状态（last_drc/last_route/last_scan），
    run_wish 用它把 Trace.converged / drc_errors_final 写为代码实测值（非 LLM 上报）。
    """
    tools: dict[str, ToolDef] = {}
    arch_dir = out_dir / "arch"
    arch_dir.mkdir(parents=True, exist_ok=True)

    # 跨工具共享状态（代码保管，不靠 LLM 记忆）
    arch_state: dict[str, Any] = {"blocks": [], "links": [], "layout": {}}
    last_netlist: dict[str, Any] = {}       # {"text": str, "data": dict, "ts": float}
    last_scan: dict[str, Any] = {}          # {"summary": dict, "violations": list}
    fix_plan: dict[str, Any] = {}           # apply_fix 产出的确定性修复计划
    last_drc: dict[str, Any] = {}           # 最后一次 eda_run_drc 真实结果（硬闸门数据源）
    last_route: dict[str, Any] = {}         # 最后一次 eda_autoroute 真实结果（布线率）
    last_pour: dict[str, Any] = {}          # 最后一次 eda_pour 真实结果（铺铜回读）
    # NET-005 网表一致性复核：eda_import_changes 导入后立即写入（差异清单 / 方法）。
    last_netlist_compare: dict[str, Any] = {}  # {"method", "net_diff", "component_diff", "ts"}
    # 跨会话持久化验证：eda_finalize_schematic 内置执行，结果写这里（run 收敛判据）。
    last_persist: dict[str, Any] = {}
    # PCB 数据快照：只有 eda_collect_pcb_snapshot 实读后才有值。
    # run_rule_scan 用它决定要不要跑 PCB-001 / ASM-001 —— 没数据就不执行、也不虚报。
    last_pcb_snapshot: dict[str, Any] = {}  # {"data": dict, "raw": dict, "path": str, "ts": float}
    # 翻车 #11：实查通过但 EDA 来源库缺失的编号（DEVICE_NOT_FOUND），后续选型自动剔除
    unplaceable: set[str] = set()

    def _cache_netlist(text: str) -> None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {}
        last_netlist.clear()
        last_netlist.update({"text": text, "data": data, "ts": time.time()})

    def _netlist_data(arg_text: str | None) -> dict[str, Any]:
        """优先用 LLM 传入的网表原文，否则用最近一次 eda_export_netlist 的缓存。"""
        if arg_text:
            try:
                return json.loads(arg_text)
            except json.JSONDecodeError:
                pass
        return last_netlist.get("data") or {}

    # ================= 交互与规格 =================

    def _ask_user(question: str, options: list[str] | None = None) -> dict[str, Any]:
        opts = options or []
        if on_ask is not None:
            answer = on_ask(question, opts)
            return {"ok": True, "answered": True, "question": question, "answer": answer}
        return {"ok": True, "answered": False, "question": question, "options": opts,
                "note": "当前为非交互模式，未注入 on_ask 回调。问题已记录，"
                        "请按最保守的常规做法继续，并在最终报告中如实标注此处未经用户确认。"}

    tools["ask_user"] = ToolDef(
        name="ask_user",
        description=(
            "向用户提问补齐缺失参数或请求设计决策。返回用户的回答。"
            "非交互模式下 answered=false，此时按保守常规继续并如实标注。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "用人话问，说清为什么问"},
                "options": {"type": "array", "items": {"type": "string"},
                            "description": "给用户的可选项（可选）"},
            },
            "required": ["question"],
        },
        handler=_ask_user,
    )

    def _write_spec(title: str, summary: str, requirements: dict[str, Any]) -> dict[str, Any]:
        spec = {"title": title, "summary": summary, "requirements": requirements,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        path = out_dir / "spec.json"
        path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "path": str(path), "spec": spec}

    tools["write_spec"] = ToolDef(
        name="write_spec",
        description="把澄清后的需求写成结构化规格书并落盘（spec.json）。",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "板子名称"},
                "summary": {"type": "string", "description": "一句话说明这块板子干嘛"},
                "requirements": {"type": "object", "description": (
                    "结构化需求：power(供电)/mcu(主控)/interfaces(接口)/"
                    "size(尺寸限制)/budget(预算档)/assembly(手焊或贴片) 等")},
            },
            "required": ["title", "summary", "requirements"],
        },
        handler=_write_spec,
    )

    # ================= 架构可视化 =================

    def _arch_decompose(blocks: list[dict[str, Any]]) -> dict[str, Any]:
        arch_state["blocks"] = blocks
        return {"ok": True, "count": len(blocks), "blocks": blocks}

    tools["arch_decompose"] = ToolDef(
        name="arch_decompose",
        description="把规格拆成功能块（电源/主控/接口/传感器/执行等），每块用中文说明作用。",
        parameters={
            "type": "object",
            "properties": {
                "blocks": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "块编号，如 B1"},
                        "name_cn": {"type": "string", "description": "中文名，如 电源输入"},
                        "role": {"type": "string", "description": "power|mcu|interface|sensor|actuator|other"},
                        "maps_to_wish": {"type": "string", "description": "对应用户哪句诉求"},
                        "note": {"type": "string", "description": "给小白看的解释"},
                    },
                    "required": ["id", "name_cn", "role"],
                }},
            },
            "required": ["blocks"],
        },
        handler=_arch_decompose,
    )

    def _arch_derive_links(links: list[dict[str, Any]]) -> dict[str, Any]:
        arch_state["links"] = links
        return {"ok": True, "count": len(links), "links": links}

    tools["arch_derive_links"] = ToolDef(
        name="arch_derive_links",
        description="推导功能块之间的连线关系（信号名、协议、方向）。",
        parameters={
            "type": "object",
            "properties": {
                "links": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "from": {"type": "string", "description": "起点块 id"},
                        "to": {"type": "string", "description": "终点块 id"},
                        "signal": {"type": "string", "description": "信号/网络名，如 3V3、SDA"},
                        "protocol": {"type": "string", "description": "协议或电平，如 I2C/3.3V"},
                        "note_cn": {"type": "string", "description": "给小白看的中文说明"},
                    },
                    "required": ["from", "to", "signal"],
                }},
            },
            "required": ["links"],
        },
        handler=_arch_derive_links,
    )

    def _arch_plan_layout(zones: list[dict[str, Any]], notes: str = "") -> dict[str, Any]:
        arch_state["layout"] = {"zones": zones, "notes": notes}
        return {"ok": True, "zones": zones}

    tools["arch_plan_layout"] = ToolDef(
        name="arch_plan_layout",
        description="给出版型分区建议（哪个块放板上哪个区域、为什么）。",
        parameters={
            "type": "object",
            "properties": {
                "zones": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "area": {"type": "string", "description": "区域，如 左上/板边/中心"},
                        "block_ids": {"type": "array", "items": {"type": "string"}},
                        "reason_cn": {"type": "string", "description": "为什么这么摆（说人话）"},
                    },
                    "required": ["area", "block_ids"],
                }},
                "notes": {"type": "string"},
            },
            "required": ["zones"],
        },
        handler=_arch_plan_layout,
    )

    def _render_arch(title: str = "") -> dict[str, Any]:
        """确定性渲染：LLM 给结构，代码画图（SVG）+ 写连接表（MD）。"""
        blocks = arch_state["blocks"]
        links = arch_state["links"]
        layout = arch_state["layout"]
        if not blocks:
            return {"ok": False, "error": "还没有功能块：先调用 arch_decompose"}
        title = title or "Wish2Board 架构框图"

        # ---- SVG 框图（网格排块 + 连线按 id 索引中心点）----
        cols = 4
        bw, bh, gx, gy = 190, 92, 60, 70
        ox, oy = 40, 70
        rows = (len(blocks) + cols - 1) // cols
        width = ox * 2 + cols * bw + (cols - 1) * gx
        height = oy + rows * bh + (rows - 1) * gy + 60
        centers: dict[str, tuple[float, float]] = {}
        role_colors = {
            "power": ("#fde8e8", "#c0392b"), "mcu": ("#e8f0fd", "#2c5cc5"),
            "interface": ("#e6f7ee", "#1e8e5a"), "sensor": ("#fdf3e0", "#b26a00"),
            "actuator": ("#f3e8fd", "#7d3cc0"), "other": ("#eef1f4", "#5d6d7e"),
        }
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
            f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="Microsoft YaHei,PingFang SC,sans-serif">',
            f'<rect width="{width:.0f}" height="{height:.0f}" fill="#ffffff"/>',
            f'<text x="{width / 2:.0f}" y="36" text-anchor="middle" font-size="20" '
            f'font-weight="bold" fill="#222">{_esc(title)}</text>',
            '<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="3" '
            'orient="auto"><path d="M0,0 L7,3 L0,6 z" fill="#666"/></marker></defs>',
        ]
        for i, b in enumerate(blocks):
            row, col = divmod(i, cols)
            x = ox + col * (bw + gx)
            y = oy + row * (bh + gy)
            bid = str(b.get("id") or f"B{i + 1}")
            centers[bid] = (x + bw / 2, y + bh / 2)
            fill, stroke = role_colors.get(str(b.get("role", "other")), role_colors["other"])
            name = str(b.get("name_cn") or bid)
            note = str(b.get("note") or b.get("maps_to_wish") or "")
            parts.append(
                f'<rect x="{x:.0f}" y="{y:.0f}" width="{bw}" height="{bh}" rx="10" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
            parts.append(
                f'<text x="{x + bw / 2:.0f}" y="{y + 26:.0f}" text-anchor="middle" '
                f'font-size="14" font-weight="bold" fill="{stroke}">{_esc(bid)}·{_esc(name)}</text>')
            for li, seg in enumerate(_wrap(note, 16)[:2]):
                parts.append(
                    f'<text x="{x + bw / 2:.0f}" y="{y + 50 + li * 18:.0f}" text-anchor="middle" '
                    f'font-size="11" fill="#444">{_esc(seg)}</text>')
        for lk in links:
            a, b = centers.get(str(lk.get("from"))), centers.get(str(lk.get("to")))
            if not a or not b:
                continue
            parts.append(
                f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{b[0]:.0f}" y2="{b[1]:.0f}" '
                f'stroke="#666" stroke-width="1.6" marker-end="url(#arr)"/>')
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            sig = str(lk.get("signal") or "")
            parts.append(
                f'<text x="{mx:.0f}" y="{my - 6:.0f}" text-anchor="middle" font-size="10" '
                f'fill="#333" stroke="#fff" stroke-width="3" paint-order="stroke">{_esc(sig)}</text>')
        parts.append("</svg>")
        svg_path = arch_dir / "arch.svg"
        svg_path.write_text("\n".join(parts), encoding="utf-8")

        # ---- 连接关系表 + 分区建议（Markdown，确认点 1 的材料）----
        md = [f"# {title}", ""]
        md.append("## 功能块（每块对应你的哪句诉求）")
        md.append("")
        md.append("| 块 | 名称 | 角色 | 对应诉求 | 说明 |")
        md.append("|---|---|---|---|---|")
        for b in blocks:
            md.append("| {id} | {name} | {role} | {wish} | {note} |".format(
                id=b.get("id", ""), name=_md(b.get("name_cn", "")),
                role=b.get("role", ""), wish=_md(b.get("maps_to_wish", "")),
                note=_md(b.get("note", ""))))
        md.append("")
        md.append("## 块间连线")
        md.append("")
        md.append("| 从 | 到 | 信号 | 协议/电平 | 说明 |")
        md.append("|---|---|---|---|---|")
        for lk in links:
            md.append("| {f} | {t} | {s} | {p} | {n} |".format(
                f=lk.get("from", ""), t=lk.get("to", ""), s=_md(lk.get("signal", "")),
                p=_md(lk.get("protocol", "")), n=_md(lk.get("note_cn", ""))))
        if layout.get("zones"):
            md.append("")
            md.append("## 版型分区建议")
            md.append("")
            for z in layout["zones"]:
                md.append(f"- **{z.get('area', '?')}**：{', '.join(z.get('block_ids', []))}"
                          f" —— {z.get('reason_cn', '')}")
            if layout.get("notes"):
                md.append("")
                md.append(str(layout["notes"]))
        md_path = arch_dir / "arch.md"
        md_path.write_text("\n".join(md), encoding="utf-8")
        return {"ok": True, "svg": str(svg_path), "markdown": str(md_path),
                "blocks": len(blocks), "links": len(links)}

    tools["render_arch"] = ToolDef(
        name="render_arch",
        description=(
            "渲染功能块框图（SVG，中文标注）+ 连接关系表（Markdown）并落盘。"
            "须先完成 arch_decompose / arch_derive_links（/arch_plan_layout）。"
            "返回文件路径，把路径展示给用户。"
        ),
        parameters={
            "type": "object",
            "properties": {"title": {"type": "string", "description": "框图标题（可选）"}},
        },
        handler=_render_arch,
    )

    # ================= 规则校验（确定性，不走 LLM）=================

    def _run_rule_scan(netlist_json: str = "") -> dict[str, Any]:
        """网表侧全部注册规则 +（有真实 PCB 快照时）PCB 侧 2 条，一次跑完。

        诚实性硬约束：PCB 快照只能来自 eda_collect_pcb_snapshot 的实读结果。
        没有快照就只跑网表侧，并明确返回 pcb_rules_executed=false ——
        绝不把 PCB-001 / ASM-001 算作「已执行」，也不给它们记通过。
        """
        from .rules import summary
        # LLM 直接传原文时也回填缓存，供后续 write_review_report / apply_fix 复用
        if netlist_json:
            _cache_netlist(netlist_json)
        data = _netlist_data(netlist_json)
        if not data:
            return {"ok": False, "error": "没有网表：先调用 eda_export_netlist，"
                                          "或把网表 JSON 原文作为 netlist_json 传入"}
        netlist = parse_netlist(data)

        snapshot = None
        if last_pcb_snapshot.get("data"):
            snapshot = parse_pcb(last_pcb_snapshot["data"])
        violations = scan_all(netlist, snapshot)

        pcb_executed = snapshot is not None
        s = summary(violations)
        s["registered_rules"] = len(RULES)                 # 网表侧注册表条数（v2 后 32）
        s["registered_rules_total"] = registered_total()   # 16 = 14 网表侧 + 2 PCB 侧
        s["rules_executed"] = len(RULES) + (len(PCB_RULES) if pcb_executed else 0)
        s["pcb_rules_executed"] = pcb_executed
        s["pcb_rule_ids"] = list(PCB_RULES) if pcb_executed else []
        s["pcb_snapshot_path"] = last_pcb_snapshot.get("path") if pcb_executed else None
        s["pcb_snapshot_counts"] = (
            (last_pcb_snapshot.get("data") or {}).get("meta", {}).get("counts") or {}
        ) if pcb_executed else {}
        last_scan.clear()
        last_scan.update({"summary": s, "violations": [v.as_dict() for v in violations],
                          "ts": time.time()})

        note = (
            f"已执行 {s['rules_executed']} 条校验器：{len(RULES)} 条网表侧 + PCB-001 / ASM-001（PCB 数据来自真实画布采集）"
            if pcb_executed else
            f"仅执行 {len(RULES)} 条网表侧校验器：尚未采集 PCB 数据快照，PCB-001 / ASM-001 未执行、"
            "也不计入通过。PCB 完成后先调 eda_collect_pcb_snapshot，再跑一次本工具。"
        )
        return {"ok": True, **last_scan,
                "rules_executed": s["rules_executed"],
                "pcb_rules_executed": pcb_executed,
                "pcb_snapshot_path": s["pcb_snapshot_path"],
                "note": note}

    tools["run_rule_scan"] = ToolDef(
        name="run_rule_scan",
        description=(
            "对网表跑规则引擎（确定性代码，不走 LLM），返回结构化命中列表。"
            "netlist_json 传 eda_export_netlist 返回的 JSON 原文；不传则用最近一次导出的缓存。"
            "若已调用 eda_collect_pcb_snapshot 采集到【真实 PCB 数据】，会额外执行 "
            "PCB-001 / ASM-001 两条（网表侧之外再 +2），返回 rules_executed / pcb_rules_executed / "
            "pcb_snapshot_path；没有快照时只跑网表侧并如实标注 PCB 侧未执行，严禁虚报。"
        ),
        parameters={
            "type": "object",
            "properties": {"netlist_json": {"type": "string",
                                            "description": "网表 JSON 字符串（可省略，默认用缓存）"}},
        },
        handler=_run_rule_scan,
    )

    def _write_review_report(netlist_json: str = "", project: str = "") -> dict[str, Any]:
        data = _netlist_data(netlist_json)
        if not data:
            return {"ok": False, "error": "没有网表：先调用 eda_export_netlist"}
        netlist = parse_netlist(data)
        snapshot = (parse_pcb(last_pcb_snapshot["data"])
                    if last_pcb_snapshot.get("data") else None)
        violations = scan_all(netlist, snapshot)
        executed = len(RULES) + (len(PCB_RULES) if snapshot is not None else 0)
        catalog = load_catalog(rules_search_paths(cfg))
        content = render(netlist, violations,
                         catalog_total=design_catalog_total(rules_search_paths(cfg))
                                       or len(catalog) or len(RULES),
                         project_name=project or session.project_name or "project",
                         executed_rules=executed)
        path = write_report(content, out_dir / "report",
                            stem=f"netlist-review-{project or session.project_name or 'project'}")
        return {"ok": True, "path": str(path), "rules_executed": executed,
                "pcb_rules_executed": snapshot is not None}

    tools["write_review_report"] = ToolDef(
        name="write_review_report",
        description="生成中文网表审查报告（Markdown），含结论、工程体检、问题明细与修法。",
        parameters={
            "type": "object",
            "properties": {
                "netlist_json": {"type": "string", "description": "可省略，默认用最近导出的网表"},
                "project": {"type": "string", "description": "工程名（可省略）"},
            },
        },
        handler=_write_review_report,
    )

    def _apply_fix(rule_id: str = "") -> dict[str, Any]:
        """按最近一次扫描结果生成确定性修复计划（FixKind 三分类）。

        deterministic → 给出具体补料/连线计划（LLM 照计划调用工具执行）
        tool          → 如实标注"需实查换料/回写"，给出建议动作
        manual        → 拒绝自动修复，要求升级用户（严禁自作主张）
        """
        violations = last_scan.get("violations") or []
        if not violations:
            return {"ok": False, "error": "没有最近的扫描结果：先调用 run_rule_scan"}
        selected = [v for v in violations if not rule_id or v["rule_id"] == rule_id]
        plan: list[dict[str, Any]] = []
        for v in selected:
            kind = v.get("fix_kind", "manual")
            item: dict[str, Any] = {"rule_id": v["rule_id"], "severity": v["severity"],
                                    "fix_kind": kind, "message_cn": v["message_cn"]}
            if kind == "deterministic":
                item["action"] = f"按建议自动修复：{v.get('suggested_fix', '')}"
                item["auto"] = True
            elif kind == "tool":
                item["action"] = f"需工具级修复（实查换料/回写）：{v.get('suggested_fix', '')}"
                item["auto"] = False
            else:
                item["action"] = "需人工设计判断，禁止自动修复，请 escalate_to_user 或 ask_user"
                item["auto"] = False
            plan.append(item)
        fix_plan.clear()
        fix_plan.update({"rule_id": rule_id or "*", "items": plan,
                         "ts": time.time()})
        auto_count = sum(1 for p in plan if p["auto"])
        return {"ok": True, "total": len(plan), "auto_fixable": auto_count,
                "plan": plan,
                "note": "deterministic 类请照 action 执行（补料用 eda_place_component、"
                        "连线用 eda_wire），执行后重新 eda_export_netlist + run_rule_scan 复验"}

    tools["apply_fix"] = ToolDef(
        name="apply_fix",
        description=(
            "对最近一次 run_rule_scan 的命中生成修复计划（三分类：可自动/需工具/需人工）。"
            "只出计划并如实分类，不假装已修复。传 rule_id 只处理某条规则，缺省处理全部。"
        ),
        parameters={
            "type": "object",
            "properties": {"rule_id": {"type": "string", "description": "如 PWR-001（可选）"}},
        },
        handler=_apply_fix,
    )

    # ================= 器件实查（白名单数据源）=================

    def _search_components(keyword: str, limit: int = 10) -> dict[str, Any]:
        res = lib.search(keyword, limit=limit)
        # 翻车 #11：已被实测判定为 DEVICE_NOT_FOUND 的编号不再作为候选返回，
        # 避免 LLM 反复选中同一批放不上的器件（代码层过滤，不靠提示词求）。
        if unplaceable:
            before = res.get("candidates") or []
            kept = [c for c in before if c.get("lcsc_id") not in unplaceable]
            if len(kept) != len(before):
                res["candidates"] = kept
                res["count"] = len(kept)
                res["excluded_unplaceable"] = sorted(unplaceable)
                res["notice"] = (res.get("notice") or "") + (
                    f" 已自动剔除 {len(before) - len(kept)} 个此前实测在 EDA 来源库缺失的编号"
                    f"（{', '.join(sorted(unplaceable))}），请勿再选用。"
                )
        return res

    tools["search_components"] = ToolDef(
        name="search_components",
        description=(
            "实查立创商城器件。返回真实立创编号/型号/封装/库存/价格。"
            "只能从返回的 candidates 里选 lcsc_id，禁止自行编造。"
            "查到的编号自动进白名单，eda_place_component 只认白名单内的料。"
            "注意：商城实查通过的编号不一定都能放置（部分器件在 EDA 来源库缺失原理图符号），"
            "遇到 DEVICE_NOT_FOUND 时该编号会被自动剔除，换关键词重新实查选其它候选即可。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "如 '0603 100nF 电容' 或 'NE555'"},
                "limit": {"type": "integer", "description": "返回候选数上限，默认 10"},
            },
            "required": ["keyword"],
        },
        handler=_search_components,
    )

    tools["component_stock"] = ToolDef(
        name="component_stock",
        description="查询已实查器件的库存状态（stock=null 表示接口未返回，诚实标注未知）。",
        parameters={
            "type": "object",
            "properties": {"lcsc_id": {"type": "string"}},
            "required": ["lcsc_id"],
        },
        handler=lambda lcsc_id: lib.stock(lcsc_id),
    )

    tools["component_alternatives"] = ToolDef(
        name="component_alternatives",
        description="缺货或停产时查找同类别有货替代料。",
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

    # ================= eda.* 回写动作（经 BoardSession）=================

    def _eda_new_project(name: str) -> dict[str, Any]:
        # 12-15 幂等修复：会话中途丢工程（PROJECT_NOT_FOUND）后 LLM 重调本工具
        # 会建**新空工程**（33 器件丢失实测）。已有工程 → 直接重挂载原工程。
        if session.project_uuid:
            try:
                w = session.ensure_session()
                w.reopen_project(session.project_uuid)
                lib.session_id = session.session_id
                return {"ok": True, "projectUuid": session.project_uuid,
                        "projectName": session.project_name,
                        "recovered": True,
                        "note": "工程已存在，已重挂载原工程（未新建——防止器件丢失）"}
            except Exception:  # noqa: BLE001 —— 重挂载失败才走新建
                pass
        result = session.ensure_project(name)
        # lib 与 session 共用同一 headless 会话，避免重复 open
        lib.session_id = session.session_id
        return result

    def _eda_clear_page() -> dict[str, Any]:
        """清空当前工程原理图页（自救工具）。"""
        return session.clear_page()

    tools["eda_clear_page"] = ToolDef(
        name="eda_clear_page",
        description=(
            "清空当前工程原理图页：删除全部器件/导线/符号并保存（内部状态同步"
            "归零）。适用场景：工程被污染（如 new_project 超时重试导致器件"
            "重复叠加、回读数量与预期不符）时，清空后从头重画比逐个修复污染"
            "数据可靠。清空后需要重新 eda_place_component 放器件。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_clear_page,
    )

    tools["eda_new_project"] = ToolDef(
        name="eda_new_project",
        description=(
            "新建（或幂等复用同名）嘉立创EDA工程，自动完成：建工程→打开→"
            "初始化原理图页→激活画布→确保 PCB。返回工程上下文。"
            "注意：同一流程内重复调用不会重复建工程（幂等）；若调用超时，"
            "工程可能已在后台建好——重试前先 eda_get_pin_table 或查返回的"
            "工程名，不要盲目重放整个流程。"
        ),
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string",
                                    "description": "工程名（中文可，系统自动转安全文件名）"}},
            "required": ["name"],
        },
        handler=_eda_new_project,
    )

    def _eda_place_component(lcsc_id: str, designator: str = "", rotation: float | None = None) -> dict[str, Any]:
        try:
            result = session.place_component(lib, lcsc_id,
                                             designator=designator or None, rotation=rotation)
        except Exception as exc:  # noqa: BLE001 —— 只针对性处理 DEVICE_NOT_FOUND，其余原样抛
            msg = str(exc)
            if "DEVICE_NOT_FOUND" not in msg:
                raise
            # 翻车 #11：实查通过 ≠ 能放置。把该编号从白名单与后续候选中代码级剔除，
            # 并给 LLM 可操作的换料指引（而不是让它误判为「整个电阻库坏了」反复重试）。
            unplaceable.add(lcsc_id)
            lib.whitelist.pop(lcsc_id, None)
            return {
                "ok": False,
                "error": "DEVICE_NOT_FOUND（该编号在 EDA 来源库中没有对应原理图器件）",
                "lcsc_id": lcsc_id,
                "action": (
                    "此编号已从白名单及后续 search_components 候选中永久剔除。"
                    "请换关键词重新 search_components 实查，从新的 candidates 里选编号；"
                    "优先 R0603/R0805 贴片封装（来源库覆盖率高），"
                    "不要反复试同一系列或同一编号。"
                ),
                "raw_error": msg[:500],
            }
        return result

    tools["eda_place_component"] = ToolDef(
        name="eda_place_component",
        description=(
            "在原理图放置一颗器件。只传实查到的立创编号（lcsc_id）——"
            "白名单硬拦截，未实查的编号直接拒绝。坐标由系统网格自动排布，位号缺省自动分配。"
            "返回 primitiveId/designator/x/y。"
            "若返回 DEVICE_NOT_FOUND，说明该编号虽实查通过但 EDA 来源库缺对应原理图器件"
            "（不是整个库坏了），按返回的 action 换其它候选即可，切勿反复试同系列。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "lcsc_id": {"type": "string", "description": "立创编号，如 C504549（必须来自 search_components）"},
                "designator": {"type": "string", "description": "位号（可选，缺省自动分配）"},
                "rotation": {"type": "number", "description": "旋转角度（可选）"},
            },
            "required": ["lcsc_id"],
        },
        handler=_eda_place_component,
    )

    def _eda_get_pin_table(designator: str) -> dict[str, Any]:
        return session.pin_table(designator)

    tools["eda_get_pin_table"] = ToolDef(
        name="eda_get_pin_table",
        description="查某位号器件的引脚表（引脚号/引脚名/绝对坐标），连线前先查引脚名。",
        parameters={
            "type": "object",
            "properties": {"designator": {"type": "string", "description": "位号，如 U1/R1"}},
            "required": ["designator"],
        },
        handler=_eda_get_pin_table,
    )

    def _eda_wire(from_ref: str, from_pin: str, to_ref: str, to_pin: str, net: str) -> dict[str, Any]:
        return session.connect_pins(from_ref, from_pin, to_ref, to_pin, net)

    tools["eda_wire"] = ToolDef(
        name="eda_wire",
        description=(
            "把两个引脚接入同一网络（位号+引脚名指定，网名必传）。系统对每个引脚"
            "画 20mil 向外短桩并自动并网：电源/地网（net 名含 VBUS/VBAT/3V3/GND 等）"
            "短桩末端放电源符号，信号网短桩带 net 名——**同名 net 的引脚自动并入"
            "同一电气网络，不需要物理相连**。同一网络的所有连线必须传同一个 net 名。"
            "调用一次 = 两个引脚都进网（例如 J1 的 VBUS 和 U1 的 VCC 都传"
            " net='VBUS' 即成同网）。"
            "**单脚单网：一个引脚只能属于一个 net** —— 禁止拿同一引脚（如某个 GND 脚）"
            "当万能锚点反复连接不同 net，那会把多个网并成一个（网表塌缩、上电烧板）。"
            "每根线两端都要用该网络自己的真实引脚；接错了先 eda_disconnect_pin 退网。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "from_ref": {"type": "string", "description": "起点位号，如 U1"},
                "from_pin": {"type": "string", "description": "起点引脚名或引脚号，如 3 或 OUT"},
                "to_ref": {"type": "string", "description": "终点位号，如 R1"},
                "to_pin": {"type": "string", "description": "终点引脚名或引脚号，如 1"},
                "net": {"type": "string", "description": "网络名（同名自动并网），如 OUT"},
            },
            "required": ["from_ref", "from_pin", "to_ref", "to_pin", "net"],
        },
        handler=_eda_wire,
    )

    def _eda_disconnect_pin(ref: str, pin: str) -> dict[str, Any]:
        return session.disconnect_pin(ref, pin)

    tools["eda_disconnect_pin"] = ToolDef(
        name="eda_disconnect_pin",
        description=(
            "把某引脚从当前网络断开（删它的短桩和网络符号）。用途：发现连错"
            "（如射随器集电极误连 GND）要改接别的网时，先调本工具退网，"
            "再 eda_wire 连正确的网。net 冲突报错里会提示这个流程。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "位号，如 Q1"},
                "pin": {"type": "string", "description": "引脚名或引脚号，如 C"},
            },
            "required": ["ref", "pin"],
        },
        handler=_eda_disconnect_pin,
    )

    def _eda_save_schematic() -> dict[str, Any]:
        return {"ok": True, **session.ensure_session().save_schematic()}

    tools["eda_save_schematic"] = ToolDef(
        name="eda_save_schematic",
        description="保存原理图。连线完成后、导网表/导入 PCB 之前必须调用。",
        parameters={"type": "object", "properties": {}},
        handler=_eda_save_schematic,
    )

    def _eda_finalize_schematic() -> dict[str, Any]:
        """原理图收尾（代码强制，不靠 LLM 自觉）：保存 → 未用引脚 X → 保存 → 写后回读
        → 【跨会话持久化验证】。"""
        session.require_project()
        w = session.ensure_session()
        w.save_schematic()
        x = session.mark_unused_pins()
        w.save_schematic()
        v = session.verify_schematic()
        # 2026-12-11 v18 架构：Source 线不持久化（同会话网表对、跨会话丢）——
        # finalize 自动执行「三会话补写」（新会话画布 create 批量重写导线，
        # 引擎链路 v18j 全绿实证），然后复验持久化。
        backfill = {"skipped": "无导线记录"}
        if session.wire_records:
            try:
                backfill = session.backfill_wires()
            except Exception as exc:  # noqa: BLE001
                backfill = {"ok": False, "error": str(exc)[:300]}
        # 2026-12-10 铁律沉淀：写后回读（同会话）只证明渲染层；真持久化必须跨会话验证。
        try:
            p = session.verify_persistence()
            persist = {"ok": True, "wireCount": p.get("wireCount"),
                       "netCount": p.get("netCount"),
                       "componentCount": p.get("componentCount"),
                       "backfill": {k: backfill.get(k) for k in
                                    ("ok", "created", "failed", "wireCount", "error")}
                       if backfill.get("created") is not None else backfill}
            persist_note = "跨会话持久化验证通过（含补写）"
        except Exception as exc:  # noqa: BLE001
            persist = {"ok": False, "error": str(exc)[:500],
                       "backfill": backfill}
            persist_note = f"跨会话持久化验证失败（补写后仍未通过）：{str(exc)[:300]}"
        last_persist.clear()
        last_persist.update({"ok": persist.get("ok"), "ts": time.time(),
                             **{k: v for k, v in persist.items() if k != "ok"}})
        return {
            "ok": True,
            "no_connect": {"marked": x.get("marked"),
                           "total_unused": x.get("total_unused")},
            "wire_count": v.get("wireCount"),
            "region": v.get("region"),
            "sch_drc": v.get("drc"),
            "persisted": persist,
            "note": ("每个引脚须有网络或 X；sch_drc.passed=true 且 wireCount>0 "
                     "才算原理图规范达标。DRC 未清零时禁止进入 PCB/导出。"
                     + persist_note),
        }

    tools["eda_finalize_schematic"] = ToolDef(
        name="eda_finalize_schematic",
        description=(
            "原理图收尾（全部连线完成后必须调用）：自动给未使用引脚打 X（No-Connect）、"
            "显式保存、写后独立回读导线数、跑原理图 DRC（sch_Drc.check）、"
            "**跨会话持久化验证**（关会话重开后回读，导线/器件仍在才算真持久化）。"
            "返回 sch_drc.passed 与 persisted.ok；任一未通过时必须在遗留问题里如实标注。"
            "本工具代码强制执行，不依赖 LLM 自述。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_finalize_schematic,
    )

    def _eda_verify_persist() -> dict[str, Any]:
        """单独触发跨会话持久化验证（finalize 已内置，本工具供复检/排障）。"""
        session.require_project()
        try:
            p = session.verify_persistence()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:600],
                    "gate": "PERSIST",
                    "detail": "跨会话持久化验证未通过：写入只停留在渲染层，"
                              "重开工程即丢失。禁止继续 PCB 阶段或导出。"}
        return {"ok": True, **p}

    tools["eda_verify_persist"] = ToolDef(
        name="eda_verify_persist",
        description=(
            "跨会话持久化验证：关闭当前 CLI 会话 → 重开 → 重挂载工程 → 只读回读"
            "导线数/器件数/网表网络数，与代码记录比对。写入会话内的回读"
            "（save/persist/consistent）可能假成功；只有本验证通过才算真持久化。"
            "eda_finalize_schematic 已内置本验证，此工具供复检与排障。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_verify_persist,
    )

    def _eda_export_netlist() -> dict[str, Any]:
        result = session.export_netlist()
        _cache_netlist(result["text"])
        # 12-15 空网表硬闸门（代码强制，不靠 LLM 自觉）：你交互实测里空网表
        # 「规则引擎判 can_export=true」的假通过导致硬闯 PCB。这里拦截并给
        # 可操作指引（重放重连，而非新建工程）。
        try:
            import json as _json
            data = _json.loads(result.get("text") or "{}")
            n_comps = len(data.get("components") or {})
            if n_comps == 0 and session.placed:
                return {
                    "ok": False,
                    "gate": "EMPTY_NETLIST",
                    "detail": (f"网表 components 为空，但 session 记录已放 "
                               f"{len(session.placed)} 颗器件——落图与网表不一致。"),
                    "action": ("工程上下文未丢（session.placed 在）：不要调 eda_new_project 新建。"
                               "先 eda_get_pin_table 抽查一颗器件验证工程挂载；"
                               "若 PRIMITIVE_NOT_FOUND 则整个重放器件重连。"
                               "严禁把空网表传给 run_rule_scan 或进入 PCB。"),
                    "raw_ok": result.get("ok"),
                }
        except Exception:  # noqa: BLE001 —— 解析失败不阻断原返回
            pass
        return result

    tools["eda_export_netlist"] = ToolDef(
        name="eda_export_netlist",
        description=(
            "导出画布级网表（JLCEDA JSON）并落盘，返回 JSON 原文（text）。"
            "把 text 原样传给 run_rule_scan 校验。自动等画布一致，导出为空会报错。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_export_netlist,
    )

    def _eda_create_pcb() -> dict[str, Any]:
        session.require_project()
        w = session.ensure_session()
        pcb = w.ensure_pcb(session.project_uuid)
        session.pcb_uuid = pcb["pcbUuid"]
        session.board_name = pcb["boardName"]
        return {"ok": True, **pcb}

    def _eda_set_design_rules(min_track_mil: float = 8,
                              min_clearance_mil: float = 6,
                              via_outer_mil: float = 24,
                              via_inner_mil: float = 12,
                              power_nets: list[str] | None = None,
                              **_ignored: Any) -> dict[str, Any]:
        """设置 PCB 设计规则（线宽/间距/过孔/PWR 网络类）。

        v23 修复：handler 之前写成无参（schema 空 properties），LLM 按描述
        传 clearance_mil/power_rule_name 直接 TypeError，PCB-001 的修复路径
        永远走不通。现在按 write.set_design_rules 的真实签名接收参数并下传；
        **_ignored 宽容接收 LLM 臆造的别名参数（不因多余参数崩掉整次调用）。
        """
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        return w.set_design_rules(
            session.pcb_uuid,
            min_track_mil=float(min_track_mil),
            min_clearance_mil=float(min_clearance_mil),
            via_outer_mil=float(via_outer_mil),
            via_inner_mil=float(via_inner_mil),
            power_nets=power_nets,
        )

    tools["eda_set_design_rules"] = ToolDef(
        name="eda_set_design_rules",
        description=(
            "设置 PCB 设计规则以满足制版要求（PCB-001 的修复工具）：最小线宽 8mil、"
            "最小间距 6mil、过孔外径 24mil/内径 12mil，并创建 PWR 网络类把电源网"
            "（power_nets，默认 VBUS/VBAT）归入。在 eda_import_changes 之后、"
            "eda_autoroute 之前调用（先改规则再布线，布线结果才符合规则）。幂等可重入。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "min_track_mil": {"type": "number", "description": "最小线宽（mil），默认 8"},
                "min_clearance_mil": {"type": "number", "description": "最小间距（mil），默认 6"},
                "via_outer_mil": {"type": "number", "description": "过孔外径（mil），默认 24"},
                "via_inner_mil": {"type": "number", "description": "过孔内径（mil），默认 12"},
                "power_nets": {"type": "array", "items": {"type": "string"},
                               "description": "须归入 PWR 网络类的电源网络名列表"},
            },
        },
        handler=_eda_set_design_rules,
    )

    def _eda_move_pcb_components(moves: list | None = None, **_ignored) -> dict[str, Any]:
        """PCB 器件自动散开重叠（ASM-001 修复工具）。

        v26（12-31 第 15 跑）：schema 声明了 moves 但 handler 无参 → LLM 传
        moves 会 TypeError。现在接收并下传；**_ignored 宽容别名（如
        designator/x/y 顶格传的写法）。
        """
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        return w.move_pcb_components(session.pcb_uuid, moves=moves)

    tools["eda_move_pcb_components"] = ToolDef(
        name="eda_move_pcb_components",
        description=(
            "移动 PCB 器件解决外形重叠（ASM-001 的修复工具）：自动检测重叠器件对"
            "并推开（保持板框内），或指定 {designator, x, y} 移动单颗。在 "
            "eda_collect_pcb_snapshot 发现 ASM-001 重叠后调用，移动后自动复查"
            "重叠数并保存。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "moves": {"type": "array", "description":
                          "可选：指定移动 [{designator, x, y}]；留空自动散开"},
            },
        },
        handler=_eda_move_pcb_components,
    )

    tools["eda_create_pcb"] = ToolDef(
        name="eda_create_pcb",
        description="确保工程内 PCB 存在（幂等复用 PCB1，防游离 PCB 陷阱）。",
        parameters={"type": "object", "properties": {}},
        handler=_eda_create_pcb,
    )

    def _eda_import_changes(sync_schematic: bool = False) -> dict[str, Any]:
        session.require_project()
        w = session.ensure_session()
        w.save_schematic()                       # 网表键稳定前置
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        cleared: dict[str, Any] = {}
        if sync_schematic:
            # v24 同步路径：原理图改了（网表变了）必须重新导入 —— 但布线后
            # 直接 import_changes 会把旧走线留在原地（autoLayout 重布局 →
            # 走线/焊盘错位 187 错）。所以先清走线/过孔/覆铜再导，之后
            # 必须重跑 eda_set_board_outline → eda_autoroute → eda_pour → eda_run_drc。
            cleared = w.clear_pcb_routes()
        res = w.pcb_sync_route(session.schematic_uuid)

        # ===== NET-005 硬闸门：导入后、布线前，原理图↔PCB 网表一致性必须复核 =====
        # 设计规则 DRC（pcb_Drc.check）查几何/间距，查不出「网名写错/脚没接/NC 漏打/
        # 逻辑接错」；网表一致性是另一套独立检查（本地解析两侧 Protel2 网表比对：
        # 网名集合 + 每网引脚端点 + 器件集合；sys_Tool.netlistComparison 在 4.1.128
        # 上无法跨 sch/PCB 比对，仅作参考信号）。
        # 差异非 0 时禁止进入布线，绝不因「设计规则 DRC 已 0」而放行。
        cmp = w.compare_netlist(session.schematic_uuid, session.pcb_uuid,
                                page_uuid=getattr(session, "page_uuid", None))
        net_diff = cmp.get("netDiff") or []
        comp_diff = cmp.get("componentDiff") or []
        pin_diff = cmp.get("pinDiff") or []
        cmp_ok = bool(cmp.get("ok")) and not net_diff and not comp_diff and not pin_diff
        if not cmp_ok:
            return {
                "ok": False,
                "imported": res.get("imported", False),
                "layout": res.get("layout"),
                "netlist_consistent": False,
                "netlist_method": cmp.get("method"),
                "net_diff": net_diff,
                "component_diff": comp_diff,
                "pin_diff": pin_diff,
                "warnings": cmp.get("warnings") or [],
                "gate": "NET-005",
                "detail": ("导入与自动布局已完成，但原理图↔PCB 网表不一致，硬闸门拦截："
                           "禁止进入 eda_set_board_outline / eda_autoroute。"
                           "先在原理图侧定位差异（网名写错/脚没接/NC 漏打/未保存持久化），"
                           "修正后重新 eda_import_changes 直至差异为 0。"
                           "注意：设计规则 DRC 通过不等于网表一致，二者分开对待。"),
            }
        last_netlist_compare.clear()
        last_netlist_compare.update({
            "method": cmp.get("method"),
            "net_diff": net_diff,
            "component_diff": comp_diff,
            "pin_diff": pin_diff,
            "ts": time.time(),
        })
        return {"ok": True, "imported": res.get("imported", False),
                "layout": res.get("layout"),
                "netlist_consistent": True,
                "netlist_method": cmp.get("method"),
                "net_counts": cmp.get("netCount"),
                "warnings": cmp.get("warnings") or [],
                **({"cleared": cleared} if sync_schematic else {}),
                "detail": "原理图变更已导入 PCB 并自动布局（force 全量），"
                          "且原理图↔PCB 网表一致性复核通过（NET-005，差异 0）；"
                          "下一步必须 eda_set_board_outline 画板框，否则布线引擎拒绝"
                          + ("。已清掉旧走线（sync_schematic）：接下来必须重跑 "
                             "eda_set_board_outline → eda_autoroute → eda_pour → eda_run_drc"
                             if sync_schematic else "")}

    tools["eda_import_changes"] = ToolDef(
        name="eda_import_changes",
        description=(
            "把原理图变更导入 PCB 并自动布局（自动先保存原理图并激活 PCB 文档），"
            "并在导入后立即做 NET-005「原理图↔PCB 网表一致性」硬闸门复核："
            "差异非 0 会返回失败并禁止进入布线，直到两侧网表一致。"
            "不含布线——布线前必须先调 eda_set_board_outline 画板框。"
            "**原理图改了之后的同步路径**：布线完成后若原理图又被修改（网表变了），"
            "必须传 sync_schematic=true —— 工具会先清掉旧走线/过孔/覆铜再重新导入"
            "（避免旧走线留在原地造成走线/焊盘错位），之后必须重跑 "
            "eda_set_board_outline → eda_autoroute → eda_pour → eda_run_drc。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "sync_schematic": {
                    "type": "boolean",
                    "description": "原理图已改动需重新同步到 PCB 时传 true（先清走线再导入）；首次导入不传",
                },
            },
        },
        handler=_eda_import_changes,
    )

    def _eda_set_board_outline(margin_mil: float = 100,
                               width: float | None = None,
                               height: float | None = None,
                               **_ignored: Any) -> dict[str, Any]:
        """画板框：自动量元件包围盒外扩 margin_mil（mil）。

        v23 修复：LLM 按常见习惯传 width_mm/height_mm/width/height
        （实测 width_mm=40, height_mm=30 与 width=40, height=30 两次 TypeError）——
        板框工具只支持"按元件包围盒自动外扩"，不支持显式宽高。这里宽容接收：
        不崩、照常自动画框，并在返回值里明确告知宽高参数被忽略及原因。
        """
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        res = w.set_board_outline(margin=margin_mil) or {}
        rect = res.get("rect") or {}
        size_mm = ""
        ww, hh = rect.get("W"), rect.get("H")
        if isinstance(ww, (int, float)) and isinstance(hh, (int, float)) and ww and hh:
            size_mm = f"（约 {ww * 0.0254:.1f} × {hh * 0.0254:.1f} mm）"
        out = {"ok": True, "primitiveId": res.get("pid"), "layer": res.get("layer"),
               "rect_mil": rect, "size": size_mm,
               "detail": "板框已画在 Board Outline 层并保存；必须在自动布局之后调用"}
        if width is not None or height is not None or _ignored:
            out["note"] = ("板框按元件整体包围盒自动外扩绘制（不接受显式宽高/自定义尺寸）；"
                           "传入的 width/height 等参数已忽略。")
        return out

    tools["eda_set_board_outline"] = ToolDef(
        name="eda_set_board_outline",
        description=(
            "画 PCB 板框（Board Outline 层）：自动量全部元件的包围盒并外扩 margin_mil。"
            "必须在 eda_import_changes（含自动布局）之后、eda_autoroute 之前调用——"
            "没有板框时布线引擎会拒绝工作（所有引脚标记 outside the board outline）。"
            "注意：不支持指定宽高，板框总是按元件整体包围盒自动外扩；"
            "如需更大边距用 margin_mil（默认 100）。幂等：重复调用会替换旧板框。"
            "**自动布线不收敛时**：加大 margin_mil（如 150）重画板框，再 eda_clear_pcb_routes 清走线后重跑 eda_autoroute——"
            "走线被旧结果占死时，清线重布让引擎重新排布线顺序。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "margin_mil": {"type": "number", "description": "元件区外扩边距（mil），默认 100（给自动布线留足绕线空间；不收敛时可加大到 150-200）"},
            },
        },
        handler=_eda_set_board_outline,
    )

    def _eda_clear_pcb_routes() -> dict[str, Any]:
        """清空 PCB 走线/过孔/覆铜（保留器件与板框）——自动布线不收敛时的重布前提。"""
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        res = w.clear_pcb_routes() or {}
        return {"ok": True, "cleared": res,
                "detail": "已清空 PCB 走线/过孔/覆铜（器件与板框保留）；"
                          "下一步 eda_autoroute 重新布线，然后 eda_pour → eda_run_drc"}

    tools["eda_clear_pcb_routes"] = ToolDef(
        name="eda_clear_pcb_routes",
        description=(
            "清空 PCB 上的全部走线/过孔/覆铜（保留器件位置与板框）。用途："
            "自动布线未收敛（routabitity<1 或有飞线残留）时，旧走线把通道占满导致"
            "漏网之鱼永远布不通——清线后重跑 eda_autoroute 让引擎重新按顺序布线；"
            "也用于加大板框 margin 后重布。清完必须重跑 eda_autoroute → eda_pour → eda_run_drc。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_clear_pcb_routes,
    )

    def _eda_autoroute() -> dict[str, Any]:
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        # 翻车 #10：无板框时布线引擎拒绝（JS 内硬检查 layer 11 折线，缺则 throw）
        res = w.auto_route(timeout_ms=120000)
        last_route.update({"ok": True, "ts": time.time(),
                           "routabitity": res.get("routabitity"),
                           "trackCount": res.get("trackCount"),
                           "ratlineCount": res.get("ratlineCount")})
        return {"ok": True, **res,
                "note": "routabitity=1 才是布线收敛；<1 时本工具会抛错而非假成功"}

    tools["eda_autoroute"] = ToolDef(
        name="eda_autoroute",
        description=(
            "PCB 自动布线（异步作业 + 轮询，返回真实布线率 routabitity 与走线统计）。"
            "前置硬要求：板上已有板框（eda_set_board_outline）——缺板框会直接报错。"
            "布线未收敛（routabitity<1）会抛错，严禁把部分布线报成完成。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_autoroute,
    )

    def _eda_run_drc() -> dict[str, Any]:
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        res = w.run_drc()
        errors = res.get("errors") or []
        # v24 方案1（555 第 10 跑）：客户端 Netlist Error（Import Changes）是
        # sys_Tool.netlistComparison 的已知误报——该 API PCB 侧返回空网表(net2:[])
        # → 恒报不匹配；而本地 NET-005 Protel2 双侧比对可证一致（差异 0）。
        # 当本地比对一致时剔除这条误报；其他错误原样保留。
        nc = last_netlist_compare
        netlist_consistent = (bool(nc.get("method")) and not nc.get("net_diff")
                              and not nc.get("component_diff")
                              and not nc.get("pin_diff"))
        kept, dropped = _filter_netlist_false_positives(errors, netlist_consistent)
        last_drc.clear()
        last_drc.update({"passed": bool(res.get("passed")) and not dropped,
                         "error_count": len(kept),
                         "ts": time.time()})
        # 网关层披露：pcb_Drc.check 只查设计规则（几何/间距），
        # 网表一致性是另一套检查（见 eda_import_changes 的 NET-005 闸门）。
        out: dict[str, Any] = {
            "ok": True,
            "passed": bool(res.get("passed")) and not dropped,
            "error_count": len(kept),
            "errors": kept[:20],
            "scope": "design_rules_only",
            "netlist_consistent": netlist_consistent,
            "note": ("passed=true 只代表【设计规则】DRC 清零，不含网表一致性；"
                     "严禁把 error_count>0 报告为通过。"),
        }
        if dropped:
            out["dropped_false_positives"] = {
                "count": len(dropped),
                "reason": ("客户端 Netlist Error（Import Changes）为已知误报"
                           "——sys_Tool.netlistComparison 此版本 PCB 侧返回空网表；"
                           "本地 NET-005 Protel2 双侧比对已证一致（差异 0），已剔除"),
            }
            if kept:
                out["note"] += (f" 已剔除 {len(dropped)} 条 Netlist Error 误报，"
                                f"但仍有 {len(kept)} 条其他错误，passed 仍为 false。")
            else:
                out["note"] += f" 已剔除 {len(dropped)} 条 Netlist Error 误报，其余错误 0。"
        return out

    tools["eda_run_drc"] = ToolDef(
        name="eda_run_drc",
        description="运行 PCB DRC（严格模式），返回 passed 与违规清单。",
        parameters={"type": "object", "properties": {}},
        handler=_eda_run_drc,
    )

    def _eda_pour(net: str = "GND", layers: list[int] | None = None,
                  inset_mil: float = 8) -> dict[str, Any]:
        """铺铜：板框矩形由 JS 从 layer 11 折线实读，LLM 不传坐标。"""
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        try:
            res = w.pour(net=net, layers=layers, inset=inset_mil)
        except Exception as exc:  # noqa: BLE001 —— 业务失败转 ok=false，不中断整条链路
            last_pour.clear()
            last_pour.update({"ok": False, "ts": time.time(), "error": str(exc)[:400]})
            return {"ok": False, "error": f"铺铜失败：{str(exc)[:400]}",
                    "note": "前置：必须已有板框。失败原因要在验收报告里如实记录，"
                            "不得谎报已铺铜；铺铜未成功时后续 DRC 结论不可当作最终验收"}
        last_pour.clear()
        last_pour.update({"ok": True, "ts": time.time(), **res})
        return {"ok": True, **res,
                "note": "覆铜边框按层创建并 rebuildAllCopperRegions 重建，"
                        "回读数量/网名/层号自验通过；下一步必须 eda_run_drc 复检"}

    tools["eda_pour"] = ToolDef(
        name="eda_pour",
        description=(
            "PCB 铺铜（默认顶层+底层 GND）：自动从 layer 11 板框实读矩形并内缩，"
            "幂等清理旧覆铜边框，逐层 create 后 rebuildAllCopperRegions 重建、保存、"
            "再回读覆铜边框自验。必须在 eda_set_board_outline 与 eda_autoroute 之后、"
            "eda_run_drc 之前调用。失败返回 ok=false 并给出原因，严禁谎报已铺铜。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "net": {"type": "string", "description": "铺铜网络名，默认 GND"},
                "layers": {"type": "array", "items": {"type": "integer"},
                           "description": "层号列表，默认 [1,2]（1=顶层 / 2=底层）"},
                "inset_mil": {"type": "number", "description": "相对板框内缩边距（mil），默认 8"},
            },
        },
        handler=_eda_pour,
    )

    def _eda_collect_pcb_snapshot() -> dict[str, Any]:
        """从画布实读 PCB 数据，归一化后落盘并缓存，供 run_rule_scan 喂 PCB 侧规则。"""
        session.require_project()
        w = session.ensure_session()
        w.open_project(session.project_uuid, document_uuid=session.pcb_uuid)
        raw = w.collect_pcb_snapshot()
        if not isinstance(raw, dict):
            return {"ok": False, "error": "PCB 快照采集返回非字典，拒绝写入缓存"}

        # 电源网从最近一次网表推导（与网表侧规则同一判据），不从 PCB 侧猜
        power_nets: list[str] = []
        cached = last_netlist.get("data") or {}
        if cached:
            try:
                nl = parse_netlist(cached)
                power_nets = [n for n in nl.all_nets() if nl.is_power_net(n)]
            except Exception:  # noqa: BLE001
                power_nets = []

        norm = normalize_pcb_raw(raw, power_nets=power_nets)
        path = out_dir / "pcb-snapshot.json"
        path.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
        last_pcb_snapshot.clear()
        last_pcb_snapshot.update({"data": norm, "raw": raw, "path": str(path),
                                  "ts": time.time()})
        meta = norm.get("meta") or {}
        return {"ok": True, "path": str(path),
                "counts": meta.get("counts") or {},
                "warnings": meta.get("warnings") or [],
                "power_nets": power_nets,
                "design_rules": norm["design_rules"],
                "pcb_rules_ready": True,
                "note": "快照来自 lceda-pro 画布实读（非仿真）。调用 run_rule_scan 即可执行 "
                        "全部校验器（网表侧 + PCB-001 / ASM-001）；读不到的设计规则字段"
                        "保持 null，规则会如实判为「未设置」而不是放水通过"}

    tools["eda_collect_pcb_snapshot"] = ToolDef(
        name="eda_collect_pcb_snapshot",
        description=(
            "只读采集 PCB 真实数据并落盘 pcb-snapshot.json：设计规则配置、网络类、"
            "全部走线（网名/线宽/层）、器件（位号/层位/坐标/包围盒/锁定）、过孔、覆铜、板框。"
            "数据来自 lceda-pro 画布实读，读不到的字段如实留空并给 warnings，绝不臆造。"
            "采集后再调用 run_rule_scan，才会额外执行 PCB-001 / ASM-001 两条校验器。"
        ),
        parameters={"type": "object", "properties": {}},
        handler=_eda_collect_pcb_snapshot,
    )

    def _make_export(kind: str):
        def handler() -> dict[str, Any]:
            # EXPORT-001 导出红线（代码级，不靠 LLM 自觉）：
            # DRC 真实通过 + 快照已采集 + 全量扫描 E 级=0 + 扫描晚于快照。
            # 任一不满足直接拒绝导出，红线面前没有"先导出再说"。
            gate = export_gate(last_drc, last_pcb_snapshot or None,
                               last_scan or None)
            if not gate["ok"]:
                return {
                    "ok": False,
                    "gate": "EXPORT-001",
                    "failures": gate["failures"],
                    "state": gate["state"],
                    "action": ("先补齐红线前置条件再导出：eda_run_drc 清零 → "
                               "eda_collect_pcb_snapshot 采集快照 → run_rule_scan "
                               "跑满全量且 E 级=0，然后重新导出。"
                               "（这些工具在 export 阶段白名单内，可直接调用补前置条件；"
                               "补不齐就如实写进验收报告，严禁绕过闸门直接导出制造文件。）"),
                }
            return session.save_file_artifact(kind)
        return handler

    tools["eda_export_gerber"] = ToolDef(
        name="eda_export_gerber",
        description=("导出 Gerber（制板文件，zip），base64 回传落盘到 artifacts/。"
                     "EXPORT-001 红线：DRC 未通过 / 无 PCB 快照 / 全量扫描 E 级>0 / "
                     "快照后未重扫时拒绝执行（ok=false, gate=EXPORT-001）。"),
        parameters={"type": "object", "properties": {}},
        handler=_make_export("gerber"),
    )
    tools["eda_export_bom"] = ToolDef(
        name="eda_export_bom",
        description=("导出 BOM（物料清单），落盘到 artifacts/。"
                     "EXPORT-001 红线：同 eda_export_gerber，前置条件不齐直接拒绝。"),
        parameters={"type": "object", "properties": {}},
        handler=_make_export("bom"),
    )
    tools["eda_export_pickplace"] = ToolDef(
        name="eda_export_pickplace",
        description=("导出贴片坐标文件（Pick and Place），落盘到 artifacts/。"
                     "EXPORT-001 红线：同 eda_export_gerber，前置条件不齐直接拒绝。"),
        parameters={"type": "object", "properties": {}},
        handler=_make_export("pickplace"),
    )

    def _verify_outputs() -> dict[str, Any]:
        """校验三件套存在且非空（zip 再验魔数 PK）。"""
        expect = {"gerber": "artifacts", "bom": "artifacts", "pickplace": "artifacts"}
        found: dict[str, Any] = {}
        missing: list[str] = []
        for kind in expect:
            hits = sorted(session.artifacts_dir.glob("*"))
            pick = None
            for p in hits:
                low = p.name.lower()
                if kind == "gerber" and ("gerber" in low or low.endswith(".zip")):
                    pick = p
                elif kind == "bom" and "bom" in low:
                    pick = p
                elif kind == "pickplace" and ("pick" in low or "place" in low or "pos" in low):
                    pick = p
            if pick is None or pick.stat().st_size == 0:
                missing.append(kind)
            else:
                head = pick.read_bytes()[:4]
                found[kind] = {"path": str(pick), "bytes": pick.stat().st_size,
                               "magic_ok": (head[:2] != b"PK") or (head == b"PK\x03\x04")}
                if kind == "gerber" and head[:2] == b"PK" and head != b"PK\x03\x04":
                    missing.append(f"{kind}(zip 魔数异常)")
        ok = not missing
        return {"ok": ok, "verified": found, "missing": missing,
                "note": "" if ok else f"缺失或为空：{missing}，拒绝出验收报告"}

    tools["verify_outputs"] = ToolDef(
        name="verify_outputs",
        description="校验 Gerber/BOM/坐标三件套已落盘且非空（确定性代码）。",
        parameters={"type": "object", "properties": {}},
        handler=_verify_outputs,
    )

    def _write_acceptance(summary_cn: str, drc_passed: bool,
                          known_issues: list[str] | None = None) -> dict[str, Any]:
        issues = list(known_issues or [])
        scan_summary = last_scan.get("summary") or {}
        blocking = scan_summary.get("blocking", 0)

        # ---- 硬闸门代码化（首跑复盘：can_export 不得信 LLM 传参）----
        # ① DRC：以代码记录的 eda_run_drc 真实结果为准；从未跑过 DRC = 不通过
        if not last_drc:
            real_drc_passed = False
            issues.append("从未运行 eda_run_drc：DRC 状态未知，按未通过处理")
        else:
            real_drc_passed = bool(last_drc.get("passed"))
        if bool(drc_passed) != real_drc_passed:
            issues.append(
                f"警告：LLM 上报 drc_passed={drc_passed} 与代码记录的真实结果 "
                f"{real_drc_passed} 不符，以代码记录为准")
        # ② 布线：routabitity 必须为 1（eda_autoroute 抛错则 last_route 为空）
        route_ok = bool(last_route) and last_route.get("routabitity") == 1
        if not route_ok:
            issues.append("自动布线未收敛或未执行（routabitity≠1）：板子无法生产")
        # ③ 三件套：实际落盘校验（复用 verify_outputs 同一判据）
        verify = _verify_outputs()
        artifacts_ok = bool(verify.get("ok"))
        if not artifacts_ok:
            issues.append(f"交付产物缺失：{verify.get('missing')}（未通过 verify_outputs）")
        # ④ 原理图 DRC（用户 2026-12-09 标准）：每个引脚有网络或 X，警告须清零
        sch = session.last_sch_drc or {}
        sch_drc_ok = bool(sch) and bool(sch.get("passed"))
        if not sch_drc_ok:
            issues.append(
                "原理图 DRC 未清零或未执行："
                f"{sch.get('counts') if sch else '从未运行 eda_finalize_schematic'}"
                "（每引脚须有网络或 X 标记，导线端点不得悬挂）")

        can_export = (blocking == 0 and real_drc_passed and route_ok
                      and artifacts_ok and sch_drc_ok and not known_issues)
        lines = [
            "# Wish2Board 验收报告", "",
            f"- 工程：{session.project_name or '(未命名)'}",
            f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"- 放置器件：{len(session.placed)} 颗（全部经立创实查白名单）",
            f"- 绘制连线：{session.wires} 根",
            f"- 自动布线：{'收敛 routabitity=' + str(last_route.get('routabitity')) if route_ok else '未收敛/未执行'}"
            f"（走线 {last_route.get('trackCount', 0)} 条，残留飞线 {last_route.get('ratlineCount', '?')}）",
            f"- 规则扫描：执行 {scan_summary.get('rules_executed', len(RULES))} 条校验器"
            f"（PCB 侧 {'已执行 PCB-001 / ASM-001' if scan_summary.get('pcb_rules_executed') else '未执行——未采集 PCB 数据快照'}）",
            f"- 规则扫描 E 级阻断：{blocking} 项",
            f"- DRC：{'通过' if real_drc_passed else '未通过'}（代码实测记录，非 LLM 上报）",
            f"- 原理图 DRC：{'通过' if sch_drc_ok else '未通过'}"
            f"（{sch.get('total', '未执行')} 项警告/错误，未用引脚已打 X "
            f"{len(session.no_connect_pins)} 个）",
            f"- 三件套（Gerber/BOM/坐标）：{'已落盘' if artifacts_ok else '缺失 ' + str(verify.get('missing'))}",
            f"- 结论：{'✅ 可下单打样' if can_export else '⛔ 暂不可下单，见遗留问题'}", "",
            "## 设计讲解（给 PCB 初学者）", "", summary_cn, "",
        ]
        if issues:
            lines += ["## 遗留问题（如实记录）", ""]
            lines += [f"- {i}" for i in issues]
            lines.append("")
        if session.placed:
            lines += ["## 器件清单", "", "| 位号 | 立创编号 | 型号 |", "|---|---|---|"]
            lines += [f"| {p.get('designator', '')} | {p.get('lcsc_id', '')} | {p.get('name', '')} |"
                      for p in session.placed]
            lines.append("")
        path = out_dir / "acceptance.md"
        path.write_text("\n".join(lines), encoding="utf-8")
        return {"ok": True, "path": str(path), "can_export": can_export,
                "blocking_issues": blocking,
                "drc_passed": real_drc_passed,
                "drc_claim_mismatch": bool(drc_passed) != real_drc_passed,
                "route_ok": route_ok, "artifacts_ok": artifacts_ok,
                "sch_drc_ok": sch_drc_ok, "issues": issues}

    tools["write_acceptance"] = ToolDef(
        name="write_acceptance",
        description=(
            "生成验收报告（Markdown）：结论 + 小白设计讲解 + 器件清单 + 遗留问题如实记录。"
            "can_export 由代码硬闸门裁定（真实 DRC 记录 + 布线收敛 + 三件套落盘），"
            "LLM 传的 drc_passed 仅作对照——与代码记录不符会在报告中标注警告。"
            "调用前必须已依次跑过 eda_run_drc / eda_autoroute / 三件套导出，否则必然不可交付。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "summary_cn": {"type": "string", "description": "给小白的设计讲解（每个块为什么存在）"},
                "drc_passed": {"type": "boolean", "description": "DRC 是否真实通过"},
                "known_issues": {"type": "array", "items": {"type": "string"},
                                 "description": "遗留问题（没有就传空数组）"},
            },
            "required": ["summary_cn", "drc_passed"],
        },
        handler=_write_acceptance,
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

    # ================= 工程化原理图（draw 命令的 Agent 能力） =================
    # 设计意图来自参考设计库；几何 / 会话 / 落盘 / DRC 全由 SchematicEngineer 代码负责。
    engineer_state: dict[str, Any] = {}

    def _case_library(case_id: str = "usb_ammeter") -> dict[str, Any]:
        case = get_case(case_id)
        if not case.get("ok"):
            return case
        c = case["case"]
        return {
            "ok": True,
            "case_id": c["case_id"],
            "title": c["title"],
            "reference": c["reference"],
            "note": c["note"],
            "verified_parts": {k: {"value": v["value"], "desc": v["desc"]}
                               for k, v in c["parts"].items()},
            "modules": [{"id": m["id"], "title": m["title"], "note": m["note"],
                         "interface": m.get("interface", ""),
                         "component_count": len(m["bom"]), "ports": m["ports"]}
                        for m in c["modules"]],
            "closure_rules": c["closure"],
            "hint": ("把选中的模块 id 按顺序传给 eda_engineer_schematic 的 module_ids；"
                     "全部 6 个模块按 3×2 分区布局排列。闭环硬闸门要求每个网名≥2 端点，"
                     "裁剪模块会破坏闭环，建议全选。"),
        }

    tools["case_library"] = ToolDef(
        name="case_library",
        description=(
            "读取参考设计知识库。返回「USB 简易电流表」的功能分区清单、每个分区的器件数、"
            "对外网名端口，以及已实机验证可放置的立创编号。设计原理图前必须先调用，"
            "器件编号一律以这里为准，禁止自行编造。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "case_id": {"type": "string", "description": "案例 id，默认 usb_ammeter"},
            },
        },
        handler=_case_library,
    )

    def _eda_engineer_schematic(
        module_ids: list[str] | None = None,
        modules: list[dict[str, Any]] | None = None,
        project_name: str = "",
        title: str = "USB 简易电流表",
        net_overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if modules:
            mods = modules
        else:
            ids = module_ids or [m["id"] for m in CASE_USB_AMMETER["modules"]]
            mods = expand_modules(ids)
        if not project_name:
            project_name = f"W2B-USBAmmeter-{time.strftime('%m%d-%H%M%S')}"
        # EDA 官方 FAQ：工程名/路径含中文或空格会写入失败
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in project_name)
        if not any(ch.isalnum() for ch in safe):
            safe = f"W2B-USBAmmeter-{time.strftime('%m%d-%H%M%S')}"
        eng = SchematicEngineer(cfg, eda, lib, session, out_dir)
        verdict = eng.build(mods, safe, title, net_overrides)
        engineer_state.clear()
        engineer_state.update(verdict)
        return verdict

    tools["eda_engineer_schematic"] = ToolDef(
        name="eda_engineer_schematic",
        description=(
            "按工程化标准把设计意图画成真实嘉立创EDA原理图并导出 PNG/SVG。"
            "代码自动完成：6 个矩形功能分区框+标题、对端网名文字说明、"
            "3V3/+5V 电源符号与 GND 地符号就近放置、每个引脚 40mil 网名短桩（零跨模块长线）、"
            "未用脚打 X、等待画布一致性与落盘、原理图 DRC、网表逐脚审计、"
            "功能闭环硬闸门（网名≥2端点/电源网有源器件/ADC 有接收脚/USB 直通）、同会话导出图片。"
            "不再画无电气作用的菱形装饰。"
            "LLM 只传意图：选哪些模块、工程名、标题、可选网名覆盖。"
            "返回 ok / closure_ok / closure_violations / net_endpoints / components / "
            "stubs / nc_x / sch_drc / pins_without_net / files。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "module_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "从 case_library 选中的模块 id 列表；不传则画全部 6 个分区（闭环最强）",
                },
                "modules": {
                    "type": "array", "items": {"type": "object"},
                    "description": "高级：完全自定义模块意图（需含 id/title/note/bom/pin_nets/ports），"
                                   "传了则忽略 module_ids",
                },
                "project_name": {
                    "type": "string",
                    "description": "EDA 工程名，必须纯英文/数字/连字符，不含空格与中文",
                },
                "title": {"type": "string", "description": "图纸标题文字（可中文）"},
                "net_overrides": {
                    "type": "object",
                    "description": "可选：网名重命名映射 {原网名: 新网名}",
                },
            },
        },
        handler=_eda_engineer_schematic,
    )

    gates = {"last_drc": last_drc, "last_route": last_route, "last_scan": last_scan,
             "last_pour": last_pour, "last_pcb_snapshot": last_pcb_snapshot,
             "last_netlist_compare": last_netlist_compare, "last_persist": last_persist,
             "verify_outputs": _verify_outputs, "last_engineer": engineer_state}
    return tools, gates


# ---------- 渲染小工具 ----------

def _esc(text: str) -> str:
    """SVG 文本转义。"""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _md(text: Any) -> str:
    """Markdown 单元格转义（竖线会破坏表格）。"""
    return str(text).replace("|", "\\|").replace("\n", " ")


def _wrap(text: str, width: int) -> list[str]:
    """中文按字数粗折行（框图块内说明用）。"""
    text = str(text or "").strip()
    if not text:
        return []
    return [text[i:i + width] for i in range(0, len(text), width)]


# ---------- 主入口 ----------

def run_wish(
    cfg: Config,
    eda: EDAClient,
    provider: Provider,
    wish: str,
    out_dir: Path,
    on_confirm: Callable[[ConfirmInterrupt], bool] | None = None,
    on_ask: Callable[[str, list[str]], str] | None = None,
    verbose: bool = True,
) -> Trace:
    """从一句话跑完整链路（决策②：两个确认点）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    eda.check_path_safety(out_dir)

    session = BoardSession(eda, out_dir)
    # lib 与 session 共享会话：先让 session 解析/建立 headless 会话
    lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist,
                           session_id=None)
    tools, gates = build_tools(cfg, eda, lib, session, out_dir, on_ask=on_ask)

    loop = AgentLoop(
        cfg=cfg,
        tools=tools,
        stages=STAGES,
        system_prompt=SYSTEM_PROMPT,
        provider_name=provider.spec.name,
        on_confirm=on_confirm,
        verbose=verbose,
    )
    try:
        trace = loop.run(wish)
    finally:
        # 工程上下文快照落盘（无论成败，评审证据 + 断点恢复依据）
        try:
            session.dump_state()
        except Exception:  # noqa: BLE001
            pass

    # Trace 收敛状态按代码实测的硬闸门数据覆写（不信 LLM 自述，首跑复盘产物）
    last_drc = gates.get("last_drc") or {}
    last_route = gates.get("last_route") or {}
    last_cmp = gates.get("last_netlist_compare") or {}
    last_persist = gates.get("last_persist") or {}
    try:
        artifacts_ok = bool((gates["verify_outputs"])().get("ok"))
    except Exception:  # noqa: BLE001
        artifacts_ok = False
    trace.drc_errors_final = (last_drc.get("error_count")
                              if last_drc else None)
    # 原理图 DRC 也纳入收敛（用户 2026-12-09 标准：每引脚有网络或 X、警告清零）
    sch_drc_ok = bool(session.last_sch_drc.get("passed"))
    # 2026-12-10 两道实测闸门（当 12:41 铁律沉淀）：
    #   1. 跨会话持久化（last_persist.ok）——渲染层写入假成功会在这里现形；
    #   2. NET-005 网表一致（last_netlist_compare 三差异任一非空即不收敛）。
    persist_ok = bool(last_persist.get("ok")) if last_persist else False
    netlist_ok = (bool(last_cmp.get("method"))
                  and not last_cmp.get("net_diff")
                  and not last_cmp.get("component_diff")
                  and not last_cmp.get("pin_diff"))
    trace.converged = bool(
        last_drc.get("passed")
        and last_route.get("routabitity") == 1
        and artifacts_ok
        and sch_drc_ok
        and persist_ok
        and netlist_ok
    )

    # BOM 合规审计（官方验收硬指标：全立创编号且有货）
    audit = lib.audit()
    (out_dir / "bom-audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return trace


def run_draw(
    cfg: Config,
    eda: EDAClient,
    provider: Provider,
    wish: str,
    out_dir: Path,
    on_confirm: Callable[[ConfirmInterrupt], bool] | None = None,
    on_ask: Callable[[str, list[str]], str] | None = None,
    verbose: bool = True,
) -> Trace:
    """只画原理图的 Agent 链路：同样的真 AgentLoop + LLM 自主决策，阶段链换成 STAGES_DRAW。

    与 run_wish 的区别：不做 PCB / 布线 / Gerber，交付物是工程化原理图 PNG+SVG。
    收敛状态按 eda_engineer_schematic 的代码实测硬闸门覆写（不信 LLM 自述）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    eda.check_path_safety(out_dir)

    session = BoardSession(eda, out_dir)
    lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist,
                           session_id=None)
    tools, gates = build_tools(cfg, eda, lib, session, out_dir, on_ask=on_ask)

    loop = AgentLoop(
        cfg=cfg,
        tools=tools,
        stages=STAGES_DRAW,
        system_prompt=DRAW_SYSTEM_PROMPT,
        provider_name=provider.spec.name,
        on_confirm=on_confirm,
        verbose=verbose,
    )
    try:
        trace = loop.run(wish)
    finally:
        try:
            session.dump_state()
        except Exception:  # noqa: BLE001
            pass

    verdict = gates.get("last_engineer") or {}
    drc = verdict.get("sch_drc") or {}
    hard = (drc.get("fatal") or 0) + (drc.get("errors") or 0)
    trace.drc_errors_final = hard
    # 用户明确：DRC 面板的「警告」不是错误；只有致命/错误才阻塞交付。
    # 但功能闭环是更硬的闸门——DRC 0 致命不等于电路能工作。
    # 2026-12-10：draw 链路同样受跨会话持久化闸门约束（导线写入渲染层假成功会现形）。
    persist_ok = bool((gates.get("last_persist") or {}).get("ok"))
    trace.converged = bool(
        verdict.get("ok")
        and verdict.get("closure_ok") is True
        and not verdict.get("closure_violations")
        and hard == 0
        and not verdict.get("pins_without_net")
        and not verdict.get("unresolved_pins")
        and persist_ok
    )
    (out_dir / "draw-verdict.json").write_text(
        json.dumps(verdict, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return trace
