# 案例 B：Type-C 充电 555 呼吸灯（官方 Skill 练习增强版）

> 立项书测试案例 B：证明不输官方教程基准，且增加防错与架构可视化。
> **本案例证据最完整**：官方练习原版 + Wish2Board 引擎增强版双轨实跑。

## 电路

Type-C 5V(VBUS) → TP4056 单节锂电充电(VBAT) → ICM7555 无稳态呼吸振荡 →
Q1(MMBT3904) 射随缓冲 → LED 渐亮渐暗。21 器件 / 15 个命名网络。

## 安装

1. 嘉立创EDA专业版 ≥ 4.1.128（CLI `lceda-pro` 在 PATH，`doctor` 探测）：
   ```bash
   python -m wish2board doctor
   ```
2. Python ≥ 3.10：`pip install -e .`（或直接源码运行）
3. 本案例离线部分**无需模型 Key**；引擎驱动需要（`providers` 查看）。

## 运行命令

```bash
# 引擎驱动版（推荐）：模块化原理图 + 电源/地符号就近 + 网名短桩 + NC X
python run/rail-555-draw.py
```

产物：`docs/evidence/rail-555-1210/schematic/W2B-Rail555-<时间戳>.png/.svg`
+ `verdict.json`（结构化验收数据）+ `netlist.json` + `engineer-result.json`。

## 预期结果（逐项）

| 验收项 | 预期 | 实测（2026-12-10 v11） |
|---|---|---|
| 器件放置 | 21 颗，无重叠 | ✅ 21 颗，`overlap_count=0`（EDA 内建检查） |
| 网络 | 15 个命名网全部正确 | ✅ 逐脚核对（J1 四 GND 脚、U1 2=PROG/3=GND/4=VBUS/5=VBAT/6=STDBY/7=CHRG…） |
| 原理图 DRC | 0 警告 0 致命 | ✅ `total: 0, fatal: 0` |
| 功能闭环 | 每网 ≥2 端点、电源网有源器件 | ✅ `closure_violations: []` |
| BOM | 全立创编号、立创商城可搜 | ✅ `BOM.csv` 21 行全带 C 编号（C165948/C17702041/C3304074…） |
| 未用引脚 | 全部 No-Connect X | ✅ `nc_x: 8`（555 未用脚 + Type-C 数据脚） |
| 官方练习对照 | 同源电路官方 Skill 流程跑通 | ✅ `docs/evidence/skill-exercise-1210/`（含官方 skill 检测输出） |

## 异常处理演示

引擎内置三道防线（均会在运行时输出到日志/verdict）：

1. **写后回读闸门**：连线写入后回读画布，代码记录与画布数不符直接抛错
   （防 `ok:true` 假成功）；
2. **闭环硬闸门**：网表逐脚反推端点数，单点网名（如悬空 PROG）会列进
   `closure_violations` 并置 `ok=false`；
3. **防吞网规则**：电源符号锚点与其它网导线端点重合会被避让引擎挪位，
   挪不了则跳过符号改用导线网名（电气等价，`flag_skipped` 记录）。

已知客户端层风险与对策：headless 会话连续高频写入可能触发客户端速率限制
（create failed），引擎已内置指数退避 + Source 降级兜底 + FAIL FAST——
失败会如实报错而不是静默丢线；`python -m wish2board eda_verify_persist`
可对工程做跨会话持久化复检。

## 官方练习原版证据（同源电路）

`docs/evidence/skill-exercise-1210/`：CLI 环境探测输出、BOM、pins、网表
（Protel2）、全幅原理图 PNG/SVG、同步 PCB 的 DRC/铺铜数据。
