<div align="center">

# Wish2Board

**一句话，到一块能下单的板子**

面向 PCB 初学者的一句话硬件开发 Agent —— 基于嘉立创EDA CLI 与 `.eprj3` 工程文件

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/License-Apache--2.0-green)](LICENSE)
[![Tests](https://github.com/alantan0518/wish2board/actions/workflows/test.yml/badge.svg)](https://github.com/alantan0518/wish2board/actions/workflows/test.yml)

</div>

`#嘉立创EDA AI生态热身赛` `#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

> 参赛项目 · AI Agent 赛道 · 选题方向 #1 许愿式硬件开发

---

## 这是什么

你说一句「我想要个能测温湿度、Type-C 供电的小板子」，Wish2Board 自己驱动嘉立创EDA专业版，
把这块板从原理图一路做到 **DRC 清零 + 能直接下单的 Gerber / BOM / 坐标文件**。

中间你不需要碰鼠标，也不需要看得懂原理图。

**它是独立 Agent，不是宿主插件** —— 自带中文对话入口、自带 agent loop、自接多家大模型 API，
把 `lceda-pro` CLI 当作执行工具调用。

---

## 为什么做这个

嘉立创EDA 官方教程已经演示了「一段提示词 → 出板」，但教程自己在"已知问题"里写明：

> **"AI 生成的原理图需要人工检查。请人工核对网表是否正确；每次生成的网表和 BOM 可能不一样。"**

也就是说，现有方案是**给工程师的提示词**，不是给初学者的产品。而初学者真正的痛点是：

| 痛点 | 具体表现 |
|---|---|
| **看不懂** | 抄得动原理图，但不知道每个功能块是干嘛的 |
| **不会连** | 不知道各块之间怎么接、接到谁、按什么顺序摆进板框 |
| **连不对** | 漏去耦电容、I²C 忘上拉、Type-C 少接 CC 下拉电阻 —— 软件查不出，上电才暴露 |
| **改不动** | 追加一个需求就担心牵一发动全身，没有约束锁定与变更记录 |

> 这些痛点来自项目作者参加 **PCB Layout 初级考试**的真实体验：4 小时里最耗时间的不是画图，
> 而是"每部分之间如何连接、如何分布到指定版型"——一头雾水。

**Wish2Board 的答案**：把官方教程的黑盒打开。先看框图再画图，生成后自动核对网表，改动时锁定约束。

---

## 核心能力

### 1️⃣ 架构可视化 —— 解决"看不懂 / 不会连 / 不会摆"

在画原理图**之前**，先给你一张中文功能块框图 + 连接关系表 + 版型分区建议，你确认了才动手。

```
许愿 → [功能块分解] → [块间连线推导] → [电压域识别] → [版型分区] → 你确认 → 才开始画
```

### 2️⃣ 初学者防错规则库 —— 解决"连不对"

**62 条规则**（设计目录），其中 **34 条已实装为可执行校验器**：32 条读原理图导出网表，2 条读 PCB 数据快照。
规则来源：作者真实考试扣分点 + 实战踩坑记录 + **2026《PCB Layout 工程师（初级）专业技术证书》模拟考试说明**。

| 类别 | 已实装规则 | 抓什么 |
|---|---|---|
| **H 网表核验** | NET-001/002/003/004 | 悬空网络、**电源-地短接（阻断导出）**、网络名与电压域不符、电源脚漏接 |
| **A 电源完整性** | PWR-001~005/007/008/010/011 | 缺去耦电容、缺 bulk 电容、**LDO 入出电容**、**LDO 压差**、**悬空电源轨**、**去耦共用**、**Buck 三件套/自举**、LED 无限流电阻 |
| **B 数字接口** | DIG-001~006/008 | I²C 上拉/地址冲突、SPI CS 上拉、1-Wire 上拉、复位上拉、**BOOT 引脚悬空**、UART 跨电压域 |
| **C USB Type-C** | USB-001/002/006 | **CC 5.1kΩ 下拉**（经典翻车点）、主机端 CC 上拉、VBUS→LDO 散热 |
| **D/G 封装选型** | DFM-001/002/003、SEL-001/002/004 | 封装过小、缺立创编号、封装突变核对、模组化建议、耐压不足、封装不统一 |
| **E 测试调试** | TST-001/002/003 | 电源测试点、无 SWD 排针、无电源指示 LED |
| **J PCB 红线** | PCB-001/ASM-001 | **设计规则与载流线宽**、**器件全顶层/零重叠/不出板框**（考试 0 分否决项） |

> **关于 [S] 类的如实声明**：PWR-004（LDO 压差）、DIG-006（BOOT 悬空）、DIG-008（跨电压域）、
> USB-002（主机 CC）、USB-006（VBUS 散热）、SEL-001（模组化）、NET-003（名实不符）、DIG-002（I²C 地址）
> 等在规则库里是 `[S]` 半自动（需 LLM 理解手册）。本轮实装的是它们的**确定性子集**——LLM 负责识别
> （写进 `params` / 网络名），代码负责判定；识别不到就跳过、不告警不臆造。所以对外统计时，
> 34 条校验器里 **29 条是 [A] 全自动 + 5 条是 [S] 确定性子集**，不虚报成全自动。

**另有 5 条以「工具 / 生成器」形式落地**（不在 `@rule` 校验器表里，但功能已实现）：

| 规则 | 实现形态 | 位置 |
|---|---|---|
| ARC-001 功能块自动分解 | 工具 `arch_decompose` | `pipeline.py` |
| ARC-002 块间连线自动推导 | 工具 `arch_derive_links` | `pipeline.py` |
| ARC-004 版型分区布局推导 | 工具 `arch_plan_layout` | `pipeline.py` |
| ARC-006 框图先行、确认后再画 | 阶段 `confirm_after=True` 硬确认点 | `pipeline.py` STAGES |
| NET-006 网表审查报告 | 报告生成器 | `rules/report.py` |

**J 类 2 条的数据源与上面不同（如实披露）**：它们读 **PCB 数据快照**
（设计规则、走线宽度、器件层位/包围盒/锁定、板框），实现为 `wish2board/rules/pcb.py` 的
`PCB_RULES` + `scan_pcb()`，与网表侧 `scan()` 并列；主链路 `run_rule_scan` 在
`eda_collect_pcb_snapshot` 采集到快照后自动执行这两条（无快照则如实标注未执行）。

**报错说人话，不说术语**（这是刻意设计——规则库不只是校验器，还是教学器）：

> ⛔ `USB-001` USB Type-C 的 CC 引脚有问题（J1: CC(A5) 无下拉到 GND）。少了 5.1kΩ 下拉电阻，
> 用 C-to-C 线连接时充电器根本不给电——板子看起来"完全没反应"，新手会以为整块板子废了。

#### 待实装的 23 条（如实列出，不藏）

> 统计口径：**62 条设计目录 = 34 条可执行校验器 + 5 条工具/生成器形态 + 23 条尚未实现**。
> 34 条校验器 = 32 条网表侧 `@rule`（`rules/engine.py` 14 条 + `rules/v2.py` 18 条）+ 2 条 PCB 侧 `@pcb_rule`。
> 待实装的 23 条中：9 条 `[A]`（其中多为 PCB/布局数据侧）、7 条 `[S]`、7 条 `[H]` —— 多为
> **布局几何类**（晶振包地、板边距、差分等长等）需要 PCB 快照坐标数据或人工判断，属 v3 范畴。
>
> 完整规则原文（查什么 / 为什么小白会漏 / Agent 怎么修）见 [`rules/规则库v1.md`](rules/规则库v1.md)。

| 类别 | 待实现规则（检测方式 / 严重度） | 条数 |
|---|---|---|
| **A 电源完整性** | PWR-006 电源走线宽度 `[S]W`、PWR-009 反馈分压比 `[S]E`、PWR-012 模拟/数字电源分区 `[H]W`、PWR-013 防反接/保险丝 `[H]I` | 4 |
| **B 数字接口** | DIG-007 未用 GPIO 不悬空 `[S]I`、DIG-009 晶振负载电容计算 `[S]E`、DIG-010 晶振布局包地 `[H]W` | 3 |
| **C USB/Type-C** | USB-003 D+/D- 等长差分 `[S]W`、USB-004 VBUS 保险丝+ESD `[A]W`、USB-005 ESD 靠近连接器 `[H]W` | 3 |
| **D 封装/DFM** | DFM-004 极性器件丝印 `[A]W`、DFM-005 板边工艺边距 `[A]W`、DFM-006 大器件维修空间 `[H]I`、DFM-007 安装孔与禁布区 `[A]W` | 4 |
| **E 测试调试** | TST-004 功耗测量跳线 `[H]I` | 1 |
| **F 接地/EMC** | GND-001 完整地平面 `[A]E`、GND-002 去耦电容就近接地 `[S]W`、GND-003 敏感信号包地 `[H]W`、GND-004 接口单点接地 `[S]I` | 4 |
| **G 器件选型** | SEL-003 优先现货料 `[A]W` | 1 |
| **H 网表核验** | NET-005 原理图↔PCB 网表双向 diff `[A]E`（已实装为 `eda_import_changes` 内硬闸门，未进规则表） | 1 |
| **I 架构推导** | ARC-003 电压域识别与隔离 `[A]E`、ARC-005 关键约束锁定与回显 `[A]E` | 2 |

**实现优先级**（v1 目标：先把 `[A]` 全自动规则做成可执行校验器）：
待实现的 23 条中有 **9 条 `[A]` 全自动**、7 条 `[S]` 半自动、7 条 `[H]` 需人工确认。
`[A]` 类完成度 **33 / 42**（34 校验器中的 29 条 + 4 条工具形态）。
`[S]` / `[H]` 类下一步接入 LLM 推理与用户交互，并补齐 PCB 快照侧坐标数据（v3）。

### 3️⃣ 收敛控制器 —— 解决"DRC 越修越多"

官方教程的板子能跑通，是因为**工程师在旁边盯着手动干预**。Wish2Board 自己会收敛：

```
校验 → 按【根因】聚类 → 修复 → 重跑  （最多 8 轮）
```

三条铁律：

1. **按根因聚类修复**，不逐条修（逐条修会震荡：修 A 引发 B、修 B 引发 C）
2. **同一根因不重复尝试**（记录签名，重复即升级求助用户，不硬试）
3. **不收敛时诚实报告**，绝不假装 DRC 已清零

修复方式三分类：`deterministic`（引擎直接改）/ `tool`（回调 lib.\* 或 eda.\*）/ `manual`（需人判断设计意图，Agent 不得自作主张）。

### 4️⃣ 幻觉防护 —— 工具层硬拦截，不靠提示词求

```
❌ Skill 做法：提示词里写"请使用真实存在的立创编号"
✅ 本项目做法：LLM 无法直接写型号，只能调 search_components() 拿实查列表 →
              从 candidates 里 pick 一个 id → place_component() 校验 id 必须在白名单内，
              不在白名单直接拒绝，返回错误让 LLM 重选
```

编造一个立创编号，用户下单就是废板。所以这道闸必须在工具层。

---

## 快速开始

### 环境要求

| 项 | 要求 |
|---|---|
| Python | 3.10+ |
| 嘉立创EDA | **专业版桌面客户端 ≥ v4.1.118**（CLI 需 v4.1.70+，Source API 需 v4.1.83+，落盘等待 v4.1.106+，画布一致性 v4.1.118+） |
| 依赖 | 仅 `PyYAML`（开发另需 `pytest`） |
| 系统 | Windows / macOS / Linux |

> ⚠️ 只有**专业版桌面客户端**有 CLI，浏览器版不支持。在线/半离线/离线模式均可。

### 安装

```bash
git clone https://github.com/alantan0518/wish2board.git
cd wish2board
pip install -e .
```

> 如果 `wish2board` 提示「找不到命令」（用户级安装时 Scripts 目录不在 PATH），
> **所有命令改用 `python -m wish2board` 即可，完全等价**。本文后续示例统一用这个写法。

### 30 秒验证（无需 EDA、无需模型 Key）

规则引擎与收敛控制器是**确定性代码**，可离线完整复现：

```bash
# 1. 健康板：应当 0 命中、CLEAN、可导出
python -m wish2board check tests/fixtures/clean-board.json --project clean-demo

# 2. 病板：应当抓出阻断问题、BLOCKED、拒绝导出
python -m wish2board check tests/fixtures/broken-board.json --project broken-demo

# 3. 跑全部单元测试
pytest tests/ -q

# 4. ECO 增量改版审计（离线：两份网表 + 锁定清单）
python -m wish2board eco 改版前.json 改版后.json -o report \
       --lock-ref U1,J1 --lock-net GND,VBUS --change "改电压域"
```

> **Windows 默认控制台（GBK）**：CLI 已内置 UTF-8 输出自动重配置，正常直接跑即可；
> 若个别老环境仍显示乱码，先执行 `chcp 65001` 再运行，或设置 `PYTHONIOENCODING=utf-8`。

### 产出长什么样（两图速览）

**架构框图**（Agent 第 2 阶段产出，用户确认后才画原理图）：

![功能框图示例](docs/images/arch-example.svg)

**CLEAN 审查报告**（第 5 阶段规则引擎产出，离线可复现）：

> 完整示例见 [docs/images/report-clean-example.md](docs/images/report-clean-example.md)：
> 该示例为早期快照（14 条规则执行、0 阻断 0 警告，✅ 通过）；现版校验器已增至 34 条。

**PCB 硬性规则速查手册**（规则库对外速查版，按"烧板 / 0 分 / 生产不了 / 调不动"四层分级）：

> 见 [docs/pcb-hard-rules.md](docs/pcb-hard-rules.md)：62 条规则的数值红线（6/8/20mil、
> 5.1kΩ CC 下拉、去耦 100nF 等）、每条对应的库内编号与严重度、数值适用边界。

### 项目统计（单一数据源）

规则/工具/测试/设计目录数字**由代码实时统计**（不再手工维护）：

```bash
python -m wish2board stats          # 人类可读表
python -m wish2board stats --json   # 机读（CI/badge 用）
```

> 上面两条命令就是数字的唯一来源。**本文不再手工抄表**（抄过三次，三次都过期）；
> CI 每次跑完会把同一份统计输出成 `docs/stats.md` 作为可下载 artifact，见 `.github/workflows/test.yml`。

<details>
<summary><b>点击看预期输出</b></summary>

**健康板**（10 器件 / 8 网络）：
```
== 收敛结果 ==
状态：CLEAN
可导出：✅
✅ 首次校验即通过：0 个阻断问题、0 个警告，无需修复，可以导出制造文件。
```

**病板**（5 器件 / 11 网络，故意做坏）：
```
规模：{"parts": 5, "nets": 11, "pins": 24, "no_lcsc": ["U2"], "floating_pins": ["U1.12"]}
    轮 1: 11 → 11 项
== 收敛结果 ==
状态：BLOCKED
可导出：⛔
⛔ 已阻断导出：存在 1 个必须人工处理的严重问题（NET-001）。带这些问题下单会做出废板，所以本 Agent 拒绝导出。
```

> 病板里 `VBUS` 网络只连了连接器一脚（演示板没画充电电路）。这属于 `manual` —— "这根线该接谁"
> 需要人判断设计意图，Agent **不得**自作主张接上去。所以正确结果是 BLOCKED 而非 CLEAN。
> 若这里报 CLEAN，反而说明 Agent 在假装成功。

</details>

### 探测你的 EDA 环境

```bash
python -m wish2board doctor
```

输出客户端路径、发行版、版本、版本门槛核对、端点连通性、运行模式、现有会话。

<details>
<summary><b>实测输出（Windows + JLCEDA Pro 4.1.126）</b></summary>

```
== 嘉立创EDA 客户端探测 ==
{
  "ok": true,
  "executable": "C:\\Program Files\\lceda-pro\\lceda-pro.EXE",
  "edition": "lceda-pro",
  "version": "4.1.126.e878aa07",
  "on_path": true
}

== 版本门槛核对 ==
  ✅ 版本 4.1.126.e878aa07 ≥ 4.1.118，Source API 全能力可用

== 端点连通性（doctor）==
  connected   : True
  bridgeVersion: 4.1.126.e878aa07
  versionMatch : True
```

</details>

> ⚠️ **Windows + PowerShell 用户注意**：PowerShell **无法捕获** `lceda-pro` 的 stdout
> （`$x = & lceda-pro --help` 会得到空值，`> out.txt` 会得到空文件）。
> 请用管道 `| Out-String`，或 `Start-Process -Wait -RedirectStandardOutput`。
> 本项目内部走 `subprocess` 管道，不受此限制影响。

### 查看模型厂商配置

```bash
python -m wish2board providers
```

### 🎮 自己跑一遍完整 Agent（约 5–6 分钟）

**唯一前置**：先打开**嘉立创EDA专业版桌面客户端并登录**。Agent 会自动建立 headless
会话（`lceda-pro open --headless true`），不用你手动配；客户端没开时 `doctor` 会显示
`connected: false`，`run` 会在画布操作处失败。

```bash
cd wish2board          # 克隆后的仓库目录

# 第一次建议保留交互：亲自回答 Agent 的提问、确认中文框图
python -m wish2board run "我想要个 555 呼吸灯板，Type-C 5V 供电，LED 渐亮渐暗，手焊友好，越小越好。" --provider deepseek -o C:/w2b-run/my-first-board

# 想全自动不提问，追加 --no-confirm（约 336s / 94 次工具调用）
```

跑的时候会依次打印 **8 个阶段**：写规格 → 功能块分解 → 框图/连线/分区 → 规则扫描 →
器件实查 → 原理图 → PCB（导入布局 → 画板框 → 布线 → DRC）→ 导出 → 验收。
两个确认点会停下来等你按 `Y`；Agent 也可能用 `ask_user` 问选型偏好，直接打字回答
（输数字 `1/2/3` 选选项也行）。`-o` 路径**必须纯英文、无空格**。

**跑完看这几样**（都在 `-o` 目录里）：

| 文件 | 看什么 |
|---|---|
| `arch/arch.svg` | 中文功能块框图 + 连线（画原理图之前先给你确认的那张图） |
| `arch/arch.md` | 连接关系表 + 版型分区建议 |
| `acceptance.md` | 给小白的设计讲解 + 验收结论 + 遗留问题如实记录 |
| `trace.json` | 90+ 次工具调用的完整轨迹，可逐步复核（含失败重试） |
| `artifacts/` | Gerber zip / BOM xlsx / 坐标文件（**仅当 DRC 清零才导出**） |
| `session-state.json` | 工程 uuid / PCB uuid，可在 EDA 客户端里打开继续编辑 |

> ⚠️ **如实预期**：若 DRC 没清零，`acceptance.md` 会写「⛔ 暂不可下单」且 `artifacts/` 为空
> —— 这是**刻意设计**（官方要求不得虚构使用效果），不是跑挂了。555 案例已知遗留：
> Type-C 封装库自带内部轮廓线导致板框间距 DRC 报错，Agent 会 `escalate_to_user`
> 如实升级并给出可选方向，而不是假装修好。
>
> 💡 客户端没开 / 不想烧 token，就跑上面的「30 秒验证」`check` 命令 —— 规则引擎与
> 收敛控制器是纯确定性代码，离线完整可复现。

### 🖊️ 只画一张工程化原理图（`draw`，约 1–2 分钟）

`run` 是「一句话到一块能下单的板子」；只想让 Agent **画原理图**（不做 PCB / 布线 / Gerber）
就用 `draw`。它走**同一个真 AgentLoop + 同一个 LLM**，只是阶段链换成
「确认范围 → 读参考设计库 → 落图」，由 LLM 自己决定画哪些功能分区、工程叫什么名字。

```bash
python -m wish2board draw "画一个USB简易电流表" --no-confirm -o C:/w2b-run/my-schematic
```

工具 `eda_engineer_schematic` 自动完成：6 个矩形功能分区框 + 标题、对端网名文字说明、
每个引脚网名短桩（**零跨模块长线**）、**未使用引脚一律打 X**、原理图 DRC 自验、
网表逐脚审计、**功能闭环硬闸门**、**器件零重叠硬闸门**、同会话导出 PNG + SVG。
坐标 / uuid / 引脚端点 / 栅格对齐全由代码算，LLM 只传设计意图。

**版面（2026-12-09 重修）**：每个模块在 `cases.py` 里带 `layout.box`（A4 图框内的分区矩形）
与 `cols×rows` 单元网格，每颗器件带 `cell=(col,row,跨列,跨行)`。旧版把所有器件按
95×36mil 固定网格排，MCU（170×250mil）、Type-C（70×130mil）与 0603 挤在同一格，
用户一眼就看出「元器件都重叠了」。现在按符号真实尺寸分格，短桩长度由单元余量决定
（不越过单元边界，否则相邻短桩对穿会触发 `GLOBALNETSHORTED`）。

**重叠硬闸门**：布局是否合格不靠肉眼 —— 调 EDA 内建 `sch_Document.checkComponentOverlaps()`
逐对检查符号包围盒，`overlap_count` 必须为 0，否则 `ok=false`。
2026-12-09 实测：39 颗器件 `checkedCount=39 / overlap_count=0`。

**电源/地专属符号（2026-12-09 傍晚补齐）**：`3V3` / `+5V` / `VBUS` / `GND` 这些网络
会在短桩末端画 EDA 原生的电源符号 / 地符号。
符号几何经隔离实测（`run/probe-flag12-1209.py`）：Power rot0/90/180/270 = 上/左/下/右，
Ground 方向相反；符号沿短桩方向继续往外画，不压器件本体。
落位守三条硬约束：锚点不与已落符号重合（实测唯一会报 `fatalError:OVERLAPPIN` 的条件）、
包围盒不与已落符号或器件本体相交、不越出图框。
实测：75 个电源/地脚中 **49 颗符号落地、26 颗因同侧 10mil 引脚间距放不下而跳过**，
DRC 仍为警告 1。

**有符号的线不再写网名（2026-12-09 晚，用户要求）**：
符号**承载网名** —— 经生产路径二次实测（`run/probe-flag13/14-1209.py`，DRC 致命 0 / 错误 0）
推翻了 Phase 13「符号不承载网名」的旧结论（那次探测连带 `net` 的导线也读出空网名，本身失效）：

| 组 | 导线 net | 符号 | 网表该脚网名 |
|---|---|---|---|
| 对照 | `3V3` | 无 | `3V3` |
| **关键** | **无** | Power 3V3 | **`3V3`** |
| **关键** | **无** | Ground GND | **`GND`** |

并用 Protel2 分组网表确认：**符号网与导线同名网并成同一网络**（3V3 分组同时含
导线派与符号派），混用不会分裂成孤岛。

因此 `_draw_stubs` 改成三遍：**先算几何 → 先定符号落位 → 再写导线**。
落符号的电源/地脚导线 `net=None`（图上不再重复出现网名文字）；
放不下符号的脚导线仍带网名。**不变量：每个电源/地脚要么有符号、要么导线带网名，
绝不能两者皆无**（已加单测锁住）。
实测 49 颗符号的脚全部改为「网名由符号承载」，全图无「网名 + 符号」重复。

闭环硬闸门（不信 DRC）：每个网名 ≥2 端点、`3V3` 由 LDO `U1.5` 产生、
`ADC_CURRENT`/`ADC_VOLTAGE` 落到 MCU `U4.11`/`U4.12`、
`USB_D±`/`IN-` 同时连 Type-C 输入与 Type-A 输出连接器。
DRC 0 致命只证明电气规则合规，**不证明电路能工作** —— 交付以 `closure_ok` 为准。

产物：`schematic/*.png|svg`、`trace.json`、`draw-verdict.json`、`engineer-result.json`。
最新实测见 `docs/evidence/agent-symbolnet-1209/`（6 分区 / 39 器件 / 128 短桩 /
31 个 NC X / 22 网名全 ≥2 端点 / 159 脚 0 空网络 / 闭环 31 项 0 失败 /
**器件重叠 0 对** / **49 颗电源地符号、网名由符号承载** / DRC 致命 0、错误 0、警告 1 ——
仅剩排针 `H1/H2` 库属性 `ATTRMATCHCODE`，属库自带、改属性无效，如实披露不强行凑 0）。
前一版（符号 + 网名重复）见 `docs/evidence/agent-symbols-1209/`，
更早（无电源地符号）见 `docs/evidence/agent-layoutfix-1209/`，
历史版本：`docs/evidence/agent-minloop-1209/`（分格前，5 对符号重叠、DRC 60 警告）、
`docs/evidence/agent-draw-1209/`（4 分区占位图，已被用户否决）。

布局参数想调？不用跑整条 Agent 链路（约 6 分钟），直接跑引擎即可（约 1.5 分钟）：

> 该脚本（`run/rerun-engineer-1209.py`）**尚未入库**，等 `run/` 目录整理后再补；
> 现在要单独复跑引擎，见 `run/verify-pcb-pipeline.py` 与 `docs/skill-exercise-1210.md`。

---

## 工程结构

```
wish2board/
├── cli.py                 # 入口：doctor / providers / check / run / draw / eco / version
├── eco/                    # ECO 增量改版审计：网表 diff + 锁定约束 + 报告/日志（选题 #1 第 3 段）
├── config.py              # 配置与路径；异步屏障与收敛上限常量
├── pipeline.py            # 8 阶段端到端流水线 + 系统提示词 + 工具注册
├── agent/
│   └── loop.py            # agent loop：阶段驱动 + 工具调度 + 确认点 + 轨迹
├── provider/
│   └── base.py            # LLM 厂商抽象（OpenAI-compatible，零第三方 HTTP 依赖）
├── tools/
│   ├── eda.py             # lceda-pro CLI 封装（探测/会话/invoke/异步屏障/路径安全）
│   ├── lib.py             # 器件实查 + 白名单三道闸（幻觉防护）
│   ├── session.py         # BoardSession：工程 uuid/坐标/产物由代码保管
│   ├── write.py           # EdaWriter：JS 动作经 invoke 落真实工程
│   └── js/                # 板框、布线、导出等画布动作（JS 源码）
├── rules/
│   ├── netlist.py         # 归一化网表中间表示（换导出格式只改这里）
│   ├── engine.py          # 14 条网表侧 @rule + FixKind 三分类 + 两侧汇总入口
│   ├── v2.py              # 18 条网表侧 @rule 增补（PWR/DIG/USB/SEL/TST/NET/DFM）
│   ├── pcb.py             # 2 条 PCB 侧 @pcb_rule（设计规则/布局红线，读数据快照）
│   └── report.py          # 中文审查报告生成
└── converge/
    └── controller.py      # 收敛控制器：根因聚类 / 防死循环 / 诚实报告
```

**分层原则**：规则只依赖归一化中间表示 `Netlist`，不直接依赖厂商导出格式 ——
将来换导出格式只需改 `netlist.py` 的 parser，规则引擎零改动。

---

## 测试案例（验收标准）

| 案例 | 目标 | 验收 |
|---|---|---|
| **A** ESP32-C3 温湿度传感器小板 | 典型小白的"做个传感器"需求 | DRC=0，I²C 上拉 / 去耦 / 电源测试点自动补齐 |
| **B** Type-C 充电 555 呼吸灯 | 官方练习题的**增强版**，可直接对标官方基准 | DRC=0，Type-C CC 下拉、限流电阻、充电 IC 电容自动补齐 |
| **C** USB-C PD 取电板 | 覆盖电压域/PD 约束，验证增量改版 | 先出 5V 版 → 增量改 12V 版，ECO 记录完整，两版 DRC 均为 0 |

**每案例统一验收项**（对应官方 7 项验收清单）：

- [ ] DRC = 0 错误
- [ ] BOM 每颗料有真实立创编号且嘉立创贴片库有货
- [ ] Gerber（压缩包）、BOM（CSV/XLSX）、坐标文件均存在且非空
- [ ] 网表无漏件 / 无错连 / 无电源-地短接
- [ ] 自动生成中文网表审查报告
- [ ] 叠层与外形尺寸符合规格书
- [ ] `.eprj3` 可在嘉立创EDA专业版正常打开编辑

---

## 与官方教程 / 已有方案的边界

本项目**复用**官方 [`easyeda-cli-skill`](https://github.com/easyeda/easyeda-cli-skill)（Apache-2.0）的
CLI 用法知识（异步 Source API 屏障、版本门槛、运行时命令发现），并保留其许可证与版权声明。
**2026-12-10 已实际安装并完整跑通该 Skill**（两处安装路径、两个官方检测脚本均验证通过，
按 discover-first 用 `invoke --code-file` 独立做出一块「锂电池 + Type-C 充电 555 呼吸灯」板，
并据实机探测补了映射表第 8 节）—— 不只是「参考其知识」。
复盘见 [`docs/skill-exercise-1210.md`](docs/skill-exercise-1210.md)。
在此之上做的是**不同层次**的事：

| 维度 | 官方 easyeda-cli-skill | Wish2Board |
|---|---|---|
| 形态 | `SKILL.md` 指令 + 检测脚本，**寄生宿主 Agent** | **独立可执行程序**，自带 agent loop |
| 模型 | 宿主决定 | **自接，可跨厂商横测** |
| 器件选型 | LLM 自由生成 | **实查白名单强制**，工具层拦截幻觉 |
| 网表核对 | 官方明确"需人工核对" | **程序化自动核对**（34 条已实装校验器） |
| 收敛 | 靠工程师盯着干预 | **收敛控制器自动闭环** |
| 小白可用性 | 需懂提示词工程 | 中文对话 + 框图确认 + 人话报告 |

与 Agent 赛道 **#9「跨手册电气安全裕量审查」** 的边界：#9 是给专家用的**深度安规审查器**
（跨手册推理 SOA / 热降额裕量，不生成设计）；本项目是给小白用的**端到端生成 Agent**，
规则库是其内部质量保障子模块，浅而广。**主线不同、用户不同、深度不同。**

---

## 立项目标对照（评审导航）

立项书 v1 的证据路径与实际实现结构存在差异（`src/` 等目录为计划口径，实际为 `wish2board/`）。**逐条真实位置 + 完成度 + 缺口**见 **[docs/立项目标对照表.md](docs/立项目标对照表.md)**——包括规则数 42（设计）vs 34（实装）口径声明、增量改版未开始等如实标注。

## 已知限制（如实声明）

| 限制 | 说明 |
|---|---|
| **端到端链路已实装，但未收敛到零缺陷** | 工具/测试数量见上方统计表（`stats` 实时口径）；DeepSeek 真 LLM 已跑通 555 全链路（336.3s / 94 次调用 / 布线 routabitity=1、111 条走线）。剩余问题如实列在 `docs/cli-capability-probe.md` 与 `docs/first-run-555-retro.md`：Type-C 封装库轮廓线导致 DRC 未清零、USB-001/TST-003 规则误报、`component_stock` 恒 null、3 个测试案例只完成 1 个 |
| 规则实装 34 / 62 | 已实装为可执行校验器的 34 条：`wish2board/rules/engine.py` 的 14 条 + `wish2board/rules/v2.py` 的 18 条网表侧 `@rule` + `wish2board/rules/pcb.py` 的 2 条 PCB 侧 `@pcb_rule`。其余 28 条（23 条未实现 + 5 条工具形态）在规则目录 [`rules/`](rules/)（`规则库v1.md` + `rules_v1.yaml`）中，按路线图逐步实现。报告里会**如实标注执行了多少条**。PCB 侧 2 条现已由 `eda_collect_pcb_snapshot` 采集真实快照喂给 `run_rule_scan`：无快照时只跑 32 条网表侧规则并标注 `pcb_rules_executed=false`，有快照时才跑满 34 条，绝不虚报 |
| 电源/地符号 26 颗放不下 | 75 个电源/地脚中 49 颗落符号、26 颗因 MCU/Type-C 同侧 10mil 引脚间距物理上排不下（符号占 20~26mil），这些脚退回「导线带网名」，电气等价。要全部落符号需 A3 幅面或分页，而 `createSchematicPage` 仍未打通 |
| 原理图 A4 单页已近容量极限 | 6 分区 / 39 器件 / 128 短桩已接近 A4 单页上限，再加器件必然拥挤 |
| 铺铜与 PCB 规则已接入主链路 | 12-10 晚已把 `pcb_PrimitivePour` 封装为 `eda_pour`、新增 `eda_collect_pcb_snapshot` 采集真实 PCB 快照，`run_rule_scan` 接到 `scan_all`（无快照 32 条 / 有快照 34 条，如实披露）。客户端 **无泪滴 API**（`doc api --search teardrop` → `total:0`）。端到端实机验证脚本 `run/verify-pcb-pipeline.py`，结果如实落在运行产物 `run/verify-pcb-pipeline.json`（不入库、不虚报）；单测 `tests/test_pcb_pipeline.py` 9 项已通过。详见 [练习复盘](docs/skill-exercise-1210.md) 与 [映射表 8.6](docs/exam-rules-mapping.md) |
| **主链路 PCB 工具（eda_pour / 快照）端到端实机验证未完成** | 2026-12-10 晚自建可见 / 隐藏 CLI 会话重挂载练习工程时，`invoke` 均在 180s 超时（`UNKNOWN_OR_STILL_RUNNING`），画布 API 未激活；**根因已证实为该 online 工程被用户窗口占用**——用户关闭窗口后（12-10 10:46），同路径自建 headless 会话即重挂载成功、PCB 画布激活（15 网络），NET-005 闸门生产路径 `EdaWriter.compare_netlist` 实跑通过（见下一条）。`eda_pour` / `eda_collect_pcb_snapshot` 的端到端组合仍待在无占用状态下复跑 `python run/verify-pcb-pipeline.py`，不虚报 |
| **`pcb_Drc.check` 不等于「全链路 0 错误」** | `run_drc.js` 跑的是**设计规则**检查（间距 / 线宽 / 短路 / 开路），返回 `passed=true` 只说明这一类过了。「原理图↔PCB 网表一致性」是客户端另一套独立检查，2026-12-10 用户在练习工程 GUI 里实拍到 1 条「网表错误 / 导入更新：PCB与原理图网表不一致」。对应规则 `NET-005`（`[A]E`、关联一票否决）**已实装为 `eda_import_changes` 内的硬闸门**：导入后立即 `sys_Tool.netlistComparison` 比对（不可用时降级本地 Protel2 双侧比），差异非 0 即返回失败并禁止进入布线；`eda_run_drc` 也新增 `scope: design_rules_only` + `netlist_consistent` 字段，把两类检查分开披露。**实机验证已通过**（12-10 10:48，生产路径 `EdaWriter.compare_netlist` 在练习工程上 2.3s 返回，交叉验证 API 口径正确；当时差异已收敛为 0，用户 GUI 那条属更早状态），拦截行为由单测锁定。详见 [映射表 8.7/8.8](docs/exam-rules-mapping.md) |
| **run 链路新增两道实测关卡（12-10）** | ① `eda_finalize_schematic` 内置**跨会话持久化验证**（关会话重开回读导线/器件，`eda_verify_persist` 可单独复检；渲染层写入假成功会在此现形）；② `run_wish`/`run_draw` 的 `converged` 除 DRC/布线/产物外，还需 `persisted.ok=true` 与 NET-005 网表一致（`net_diff/component_diff/pin_diff` 全空）。`add_wire` 已切换为画布级 `sch_PrimitiveWire.create`（Source 版 headless 不持久化，实测定案）。已知限制：headless 重挂载后 `waitForDocumentReady` 可能长期 false，网表类读取（netCount）降为参考信号，判定以图元计数（Source 路径）为准 |
| **规则数口径（立项书 42 vs 实装 34）** | 立项书 42 条为**设计目录口径**（`docs/exam-rules-mapping.md` 62 条全集中的可自动执行子集）；当前**实装 34 条**（原理图 32 + PCB 2），逐条映射与缺口见 `docs/立项目标对照表.md`。其余 28 条（23 条未实现 + 5 条工具/生成器形态）按优先级持续实装中，逐条缺口见 `docs/立项目标对照表.md` |
| 不支持 SPICE 仿真 | 嘉立创EDA CLI 本身不支持，官方教程同样注明 |
| 不支持电磁热仿真 | 同上，需导出后用外部工具（如 KiPI） |
| 3D 光追渲染需手动 | CLI 不支持直接输出 3D 光追图片 |
| 器件实查依赖客户端 | `lib.*` 经客户端查询立创器件库；接口不可用时降级为预置白名单，报告中会标注 `source: preset`，此时库存数据可能非实时 |
| 网表阶段只能验"有没有" | "去耦电容离电源脚够不够近"属布局阶段，需 PCB 布局后复检 |

---

## 路线图

| Phase | 内容 | 状态 |
|---|---|---|
| 0 | 跑通官方 555 练习，摸清 CLI 真实边界 | ✅ 已完成 |
| 1 | 独立 Agent 内核：Provider 抽象 + agent loop + 规则引擎 + 收敛控制器 | ✅ **已完成** |
| 2 | `eda.*` 回写动作 + `lib.*` 实查接通 + 8 阶段流水线（现 39 工具零占位，见 `python -m wish2board stats`） | ✅ **已完成** |
| 3 | 板框/自动布线打通（翻车 #10 闭环）+ 验收硬闸门代码化 | ✅ **已完成** |
| 4 | 案例 A（555）跑通 + 架构可视化；案例 B/C 待做（**1/3**） | 🔄 进行中 |
| 4b | `draw` 命令：Agent 自主画工程化原理图（12-09 一天从 Phase 5 推到 **Phase 14**） | ✅ **已完成** |
| 4c | 依初级证书考试说明补 J 类 2 条 `[A]` 规则：设计目录 **62 条 / `[A]` 42 条 / 34 条校验器**（v2 增补 18 条后，口径勘误后与立项书一致） | ✅ **已完成** |
| 4d | 把考试说明 100 分评分表逐项固化成 [规则 / 工具链差距映射表](docs/exam-rules-mapping.md)（含 PCB 后半段缺口与优先级） | ✅ **已完成** |
| 4e | 安装并使用官方 `easyeda-cli-skill`，独立做出「锂电池 + Type-C 充电 555 呼吸灯」板；实机探明**客户端铺铜 API 可用 / 泪滴 API 不存在**，据此补 [映射表第 8 节](docs/exam-rules-mapping.md) | ✅ **已完成**（2026-12-10） |
| 5 | 把 `pcb_PrimitivePour` 铺铜封装成 `eda_pour`、新增 `eda_collect_pcb_snapshot` 采集真实 PCB 快照，并把 `run_rule_scan` 接到 `scan_all`（32 / 34 条如实披露） | ✅ **已完成**（2026-12-10） |
| 6 | 案例 C + 增量改版 ECO + 兼容性矩阵（现 2 家，目标 ≥5 家） | ⬜ |
| 7 | 演示视频 + 文档 + 提交（截止 2027-02-12） | ⬜ |

> **案例进度说明（2026-12-10 更新）**：A/B/C 三个验收案例仍是 **1/3**。
> 12-09 做的 USB 简易电流表属于 `draw` 命令产物（原理图质量攻坚，Phase 5–14）；
> 12-10 用官方 Skill 独立脚本做的「Type-C 充电 555 呼吸灯」虽然**电路主题正好是案例 B**，
> 但该脚本不经过 Wish2Board 主链路、不走 A/B/C 统一验收项，**同样不计入案例进度**。
> 换句话说：目前验证的是「底层能力能跑通」，不是「Agent 端到端交付了 3 个案例」。
> 复盘见 [`docs/skill-exercise-1210.md`](docs/skill-exercise-1210.md)。

> 真实进度与翻车记录见 [`docs/cli-capability-probe.md`](docs/cli-capability-probe.md)
> 与 [`docs/first-run-555-retro.md`](docs/first-run-555-retro.md)。
> 考试要求与现有能力的逐项对照见
> [`docs/exam-rules-mapping.md`](docs/exam-rules-mapping.md)（100 分评分表 → 62 条规则 / 34 个工具，
> 第 8 节为 12-10 客户端 API 实机探测）。
> 12-10 官方 Skill 练习的可复现脚本：`run/skill-exercise-1210.py` + `run/skill-exercise-1210-js/`。
> 主链路 PCB 工具端到端实机验证：`run/verify-pcb-pipeline.py` + `run/verify-pcb-pipeline-js/`。

---

## 开发

```bash
pip install -e ".[dev]"
pytest tests/ -q              # 数量以 python -m wish2board stats 为准
pytest tests/test_rules.py -v # 只看规则引擎
```

**测试策略**：不仅测"有病的板子能被抓出来"（不漏报），同样测"健康的板子不能被误报"
（不误杀）—— 误报会让用户对整个 Agent 失去信任。另含一条**反向测试**：
即使注入一个"什么都敢改"的恶意修复器，控制器也必须拒绝为 `manual` 项调用它。

---

## 致谢与许可

- 本项目基于嘉立创EDA专业版 CLI 构建，感谢嘉立创开放 CLI 与 `.eprj3` 工程格式
- 复用 [easyeda-cli-skill](https://github.com/easyeda/easyeda-cli-skill)（Apache-2.0）的 CLI 用法知识
- 参赛赛事：[AI 驱动硬件开发工具生态热身赛](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)

**License**: Apache-2.0
