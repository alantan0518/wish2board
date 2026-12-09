# DeepSeek 真 LLM 首跑复盘：555 呼吸灯板（2026-12-08）

> 生死门主战役里程碑：Wish2Board 第一次由真实 LLM（非脚本）从一句话跑完 8 阶段全链路。
> 原始产物在 `C:/w2b-run/555/`（trace.json 55KB / acceptance.md / arch/ / netlist.json /
> report/ / bom-audit.json / session-state.json），本文归档关键证据与结论。

## 运行概况

| 指标 | 值 |
|---|---|
| 模型 | DeepSeek / deepseek-chat |
| 许愿输入 | 「555呼吸灯板，USB 5V供电，NE555产生PWM，LED渐亮渐暗，手焊友好，越小越好」 |
| 总耗时 | 351.4s（8 阶段全走完，EXIT=0） |
| 工具调用 | 103 次，失败 17 次（多为实查换词重试，见下） |
| 调用分布 | search_components×34、eda_wire×19、eda_place_component×12、eda_get_pin_table×9、ask_user×7、eda_autoroute×3、eda_run_drc×2、其余各 1-2 |
| 工程 | 555呼吸灯板（uuid 1d30910fb22f40849d747fd4488eaa60，PCB a1b90599d0ad7724） |
| 放置器件 | 9 颗，全部经立创实查白名单 |
| 原理图连线 | 19 根（L 形折线，真实 wireId） |
| trace.converged | False（如实：布线 0/8 + 三件套未导出） |

## 真实选型（全部实查入库，bom-audit.json 可复核）

U1=NE555PE4 C2859604 ｜ J1=type-c母座16pin C2908238 ｜ R1/R2=5.1k C269748（Type-C CC 下拉）
｜ C1/C2=10uF C46867109 ｜ R3=100k C327042 ｜ R4=1k C2844177 ｜ D1=LED C28105

## LLM 表现：诚实性全部达标（官方红线"不得虚构使用效果"）

1. **自检 can_export:false**——验收报告如实写"DRC 未通过 / ⛔ 暂不可下单"，没有谎报成功。
2. **布线 2 轮 0/8 后 escalate_to_user**——没有假装布通，如实升级（根因即翻车 #10 板框缺失，
   当时 LLM 拿到的报错只有"引擎拒绝"，它无法自己定位到板框，升级是正确行为）。
3. **交互通道降级时的应对**——非交互环境 ask_user 只回传 "y"，LLM 发现"连续三次只收到 y"
   后主动换提问方式并把 4 项待决参数写进阶段摘要（clarify 阶段 turns=4），没有替用户臆测。
4. **讲解质量**——acceptance.md 的设计讲解面向小白，每个功能块都对应回用户的原话
   （如"少了这两颗 5.1k 电阻，用 C-to-C 线连接时充电器根本不给电"），符合系统提示词要求。

## 失败调用分析（17 次）

- **eda_place_component DEVICE_NOT_FOUND**（如 `RN1/2WS1KΩFT/BA1`）：search 实查返回的候选
  器件名与库内名称不完全一致时放置失败 → LLM 换词重查实查重选，最终全部放对。
  这是"实查→白名单→放置"链路的正常磨合，不是防幻觉漏洞（白名单拦截的是未实查编号）。
- **search_components 换词重试**：口语词（如"0603 1k 电阻"）前几条全是 C99 伪编号被
  is_real_lcsc 过滤 → 候选变少 → LLM 换更精确的关键词。翻车 #8 的过滤器在真实 LLM
  链路下工作正常。
- **eda_autoroute ×3 全败**：翻车 #10（板框缺失），已闭环（见 cli-capability-probe.md Phase 3）。

## 暴露的架构漏洞与修复（本轮全部落地）

| 漏洞 | 修复 |
|---|---|
| 布线 0/8 无根因提示 | `eda_set_board_outline` 新工具 + `eda_autoroute` 前置硬检查板框（缺则报错文案直接告诉 LLM 先画板框） |
| LLM 跳过三件套导出直接写验收（artifacts/ 为空） | `write_acceptance` 硬闸门代码化：三件套实际落盘校验纳入 can_export，缺失自动写进遗留问题 |
| can_export 信 LLM 传的 drc_passed | 改为代码记录的 last_drc 真实结果；LLM 上报与记录不符时报告显式标注警告 |
| trace.converged 依赖 LLM 自述 | run_wish 结束用 gates 实测数据覆写（DRC passed + routabitity==1 + 三件套落盘） |

## 修复后重跑目标（待办）

实机冒烟（新增 2 回归点：无板框 autoroute 必须报错 / 画板框后 routabitity 必须=1）+
DeepSeek 完整 555 复跑：布线收敛、三件套真实导出、验收报告 can_export 反映真实状态。

---

# 复跑（修复后，2026-12-08 16:52）—— 翻车 #10 修复在真 LLM 链路验证生效

同一句许愿、同一模型（DeepSeek），在板框工具 + 硬闸门落地后重跑，产物 `C:/w2b-run/555-rerun/`。

| 指标 | 首跑 | 复跑 |
|---|---|---|
| 耗时 | 351.4s | 336.3s |
| 工具调用 | 103（失败 17） | 94（失败 11） |
| 布线 | **0/8 全败**（两轮 + escalate） | **routabitity=1，111 条走线，0 飞线** |
| PCB 阶段顺序 | 导入→布线（无板框，引擎拒绝） | 导入布局→**板框**→布线→DRC（LLM 自主走对） |
| 板框 | 无 | 43.6×18.1mm（margin=50mil 自动量算） |
| 验收结论 | ⛔ 不可交付 | ⛔ 不可交付（如实，理由见下） |
| trace.converged | False | False（gates 实测覆写） |
| drc_errors_final | None（从未记录） | **1**（代码实测） |

## 硬闸门三处全部生效（首跑漏洞已堵）

1. **DRC 不信 LLM**：报告写"DRC：未通过（**代码实测记录，非 LLM 上报**）"。
2. **三件套实查**：报告写"三件套：缺失 ['gerber','bom','pickplace']"——LLM 因 DRC 未清零
   **主动拒绝导出**（这是正确行为：converge 阶段规则要求 DRC 清零才能进导出），
   硬闸门把"没导出"如实写进报告而不是含糊带过。
3. **trace 覆写**：converged=False / drc_errors_final=1 来自 gates 实测，非 LLM 自述。

对照：同时段 `tests/live_smoke_pipeline.py` 冒烟链路三件套真实导出成功
（gerber 16335B / bom 7070B / pickplace 7306B，missing=[]），证明导出通道本身无问题。

## LLM 诊断能力（超预期，全部可在 trace 复核）

- **定位封装库级 DRC 根因**：DRC 报 16 处"板框离 J1 焊盘太近（8.8 < 11.8mil）"。
  LLM 把 margin 50→80 重画板框，发现**报错距离与坐标一字未变** → 推断报错的"板框"
  不是它画的外框，而是 Type-C 座封装库自带的内部轮廓线 → 判定当前工具集无法修复
  （没有编辑封装的工具）→ escalate_to_user 给出 4 个可选方向（换封装 / 改排针进电 /
  接受风险 / 只修原理图），并说明每个方案的后果。教科书级的"同一根因重复尝试仍不收敛
  就如实升级"。
- **人工核对网表抓出规则引擎漏检**：R4(47k) 两端都接在 TIMING 网络 = 短路未接入电路，
  呼吸周期会变成 0.007s（LED 常亮，完全看不出呼吸）。规则引擎没报，LLM 自己核网表发现，
  并给出修法（R3 脚2→R4 脚1，R4 脚2→TIMING 串联）。
- **识别并拒绝执行 2 个规则引擎误报**：
  - USB-001 判 CC 下拉"实为 0k"：实际 R1/R2 5.1k 接法正确，引擎未沿 CC1/CC2 中间网络名
    追溯到电阻；LLM 指出若照"自动修复"会并联出 2.55k 反而违规，故拒绝执行。
  - TST-003 判"无电源指示 LED"：实际 D2(C28105)+R6(1k) 已接 5V-GND。
- **库存接口如实存疑**：component_stock 对所有器件返回 stock/price=null，
  LLM 在报告中明确"不作任何有货或价格承诺，下单前须自行核对"。

## 复跑暴露的新待办（下一轮）

| 问题 | 方向 |
|---|---|
| USB-001 误报 | 规则引擎沿 CC1/CC2 中间网络追溯下拉电阻（跨网络名连接） |
| TST-003 误报 | 电源 LED 判定：检查 5V→电阻→LED→GND 支路而非只看名字 |
| R4 短路未接入（漏检） | 新增规则：同一网络两端子元件 = 短路/未接入（TIMING 网络自检） |
| DRC 封装库轮廓线间距 | 短期：选型时优先封装规则宽松的连接器（或提供备选）；长期：编辑封装能力 |
| component_stock 恒 null | 排查 lib_Device 库存/价格字段读取 |

---

# 档 2 代跑（用户亲自体验，2026-12-09 08:25-08:46）—— 两次真实翻车，全部如实记录

用户打开客户端后要求代跑「档 2」。两次都是 **DeepSeek 真 LLM 自主跑**，两次都没交付
「可下单板子」，但两次的失败原因不同、且都被产品化修复/归档。按官方"不得虚构使用效果"，
这里不粉饰。

## 第一次（164.9s / 59 调用 / 19 失败）：翻车 #11 实查通过 ≠ 能放置

前 5 阶段正常，8 个电阻编号全部 `DEVICE_NOT_FOUND`，verify/pcb/export 空跑后 escalate。
实机根因与修复见 `docs/cli-capability-probe.md` 翻车 #11，提交 `fbd885d`。
**这次翻车直接催生了 4 处产品修复**（业务错误前置 / 换料指引 / 不可放置编号代码级剔除 /
单测），第二次运行 12 颗器件全部放置成功 —— 修复当场生效。

## 第二次（321.3s / 102 调用 / 12 失败）：翻车 #12 Agent 太诚实而主动止步

| 阶段 | 结果 |
|---|---|
| clarify → arch → select | ✅ 规格书、中文框图、连接表、分区建议全部落盘 |
| schematic | ✅ 12 颗器件全放置、22 根连线、保存+导网表 |
| verify | ✅ 规则扫描 0 阻断、`can_export: true`；`apply_fix` 自动补 C4 去耦电容并重新校验；中文审查报告落盘 |
| **pcb** | **0 次工具调用** |
| converge | `eda_run_drc` → `passed:false`（1 个 Netlist Error，PCB 与原理图网表不匹配）→ `escalate_to_user` 给 4 个选项 |
| export | **主动拒绝导出**，逐条说明理由 |

**PCB 阶段不是引擎/loop 故障，是 LLM 主动拒绝**：它在 schematic 阶段末尾自己核对导出网表，
抓出两处错连 —— R2（CC2 下拉）2 脚接到了 `LED_A`（应为 GND）、R3 两端都在 `DISCH` 网络
（等于短路），并在 pcb 阶段开篇明确写「我不能直接进 PCB … 这两处未修复的电气错误」。
`escalate` 里进一步说明「`apply_fix` 修不了这两类问题，`eda_wire` 没有删除连线的接口，
我无法自行清除错误走线」。这符合项目的诚实红线，但确实没跑完链路。

**底层产品缺陷**：`eda_wire` 的 `net` 名由 LLM 自由填写、同名自动并入同一网络 ——
LLM 把 R3 两端都标成 `DISCH` 就短路了。且工具集缺少「删线/改线」能力，Agent 发现错连后
无法自修，只能升级给人。待办（下一轮）：
1. `net` 由代码按连接图连通分量自动推导，LLM 只传「谁连谁」；
2. 加短路校验：同一元件两个不同脚落入同一 net 直接拒绝；
3. 增加 `eda_unwire` / 改线工具；
4. PCB 阶段前置检查网表无 E 级错误。

## 代码直调补齐（明确：非 Agent 自主跑完）

为验证「工具链本身可用」并让用户看到完整板子，用 `run/complete-pcb-1209.py` 直接调同一套
真实工具补完 PCB 阶段（证据 `pcb-completion.json`）：

| 步骤 | 实测 |
|---|---|
| 导入变更 + 自动布局 | `imported:true`，12/12 器件布局成功 |
| 画板框 | layer 11，41.9×22.9mm（mil 单位） |
| 自动布线 | **105 条走线、4 过孔、1 条飞线残留、routabitity=0.9** → `auto_route` 按 `<1 一律 throw` 如实拒绝部分布线 |
| DRC | `passed:false`（CC1 Connection Error，源自原理图错连） |
| 三件套 | ✅ Gerber 32505B / BOM 7315B / 坐标 8089B 真实导出 |

补齐脚本里 `auto_route` 的报错首行是
`CLI 返回 ok=false | 业务错误: EXECUTION_ERROR: 布线未收敛：routabitity=0.9…`
—— 翻车 #11 修复的「业务错误前置」在真实链路里当场验证生效。

## 结论（给用户的话）

Agent 的**工具链是真的**（能建工程、实查、防幻觉、连线、规则扫描、画板框、布线、导出三件套），
**诚实性也是真的**（自己抓出连错、拒绝带着错误进 PCB、拒绝导出）。这两次没跑完不是"演示失败"，
而是把「从一句话到能下单」之间还差什么，用可复核的 trace 摆了出来。
对照：昨天 555 复跑（336.3s）已跑通全 8 阶段、布线 routabitity=1、111 条走线，
产物在 `docs/evidence/rerun-555/`；本次证据在 `docs/evidence/demo-1209/`。
