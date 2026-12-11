# 案例 A：ESP32-C3 温湿度传感器小板

> 立项书测试案例 A：典型小白的「做个传感器」需求。
> **状态：规划收口中**——电路选型与器件白名单已定，端到端实跑排期中
> （见 `docs/立项目标对照表.md` 缺口清单第 1 项）。

## 电路（规划）

ESP32-C3(M) + SHT40(I²C 温湿度) + Type-C 供电(LDO 3V3) + SWD 烧录口 +
按键 + 状态 LED。防错规则重点：I²C 上拉、去耦电容、电源测试点、
Boot0/EN 上拉、天线净空。

## 安装

同案例 B（`doctor` + `pip install -e .`；引擎驱动需模型 Key）。

## 运行命令（规划，实跑后更新为实测输出）

```bash
python -m wish2board run "ESP32-C3 温湿度传感器小板，Type-C 供电，
SWD 烧录，带按键和 LED" --project esp32-th
```

## 预期结果

| 验收项 | 预期 |
|---|---|
| DRC | 0（含 Type-C 封装轮廓线坑的规避——选几何干净的库料） |
| artifacts/ | Gerber/BOM/坐标文件非空 |
| I²C 上拉/去耦/测试点 | 规则引擎命中并自动补齐（`apply_fix` deterministic 类） |
| BOM | 全立创编号有货 |

## 异常处理演示（规划）

- 缺上拉电阻 → PWR-002/I2C 类规则命中 → 自动补齐 + 报告标注；
- 器件无货 → 白名单换料建议（`search` 实查候选）；
- 用户参数不全 → `escalate_to_user`（ask_user 阶段交互澄清）。

> **收口标准（立项对照表）**：DRC=0 + `artifacts/` 非空 + 本文档补实测数据。
