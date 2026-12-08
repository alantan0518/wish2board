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
