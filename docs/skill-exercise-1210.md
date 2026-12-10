# 报名练习补做：嘉立创EDA CLI Skill + 锂电池供电 555 呼吸灯板（Type-C 充电）

> 日期：2026-12-10 ｜ 工程：`W2B-Skill-LiIon555-1210-B`（uuid `66a4ea5d22f84ba4a77598826bac7f7b`）
> 证据目录：`docs/evidence/skill-exercise-1210/` ｜ 可复现脚本：`run/skill-exercise-1210.py` + `run/skill-exercise-1210-js/`

## 一、之前做没做过

| 项 | 之前 | 本次 |
|---|---|---|
| 安装并使用官方 `easyeda-cli-skill` | **没做过**（本机全盘无该目录；Wish2Board 是独立程序，官方 Skill 只是对标物） | 已安装到 `~/.claude/skills/easyeda-cli/` 与 `~/.workbuddy/skills/easyeda-cli/`，两个官方检测脚本均跑通 |
| 555 呼吸灯板 | 做过 `docs/evidence/first-run-555/`、`rerun-555/`，但是 **Type-C 5V 直供**，无锂电池、无充电 IC | 本次是「锂电池供电 + Type-C 充电」的**不同电路** |
| README 案例 B「Type-C 充电 555 呼吸灯」 | 只是规划条目（案例进度 1/3） | 用官方 Skill 独立脚本做出实物工程；**未走 Wish2Board 主链路 A/B/C 验收**，案例进度仍按 1/3 计 |

## 二、Skill 安装与验证（官方 README 指定路径）

```
C:\Users\tan_k\.claude\skills\easyeda-cli\SKILL.md        ← 官方指定位置，SKILL.md 直接位于目录内
C:\Users\tan_k\.workbuddy\skills\easyeda-cli\SKILL.md     ← 便于当前 Agent 加载
```

两个官方检测脚本都返回：

```
edition    : lceda-pro (mainland)
installDir : C:/Program Files/lceda-pro
version    : 4.1.128.eafc08c8
on PATH    : true
CLI usable : true
```

`docs/evidence/skill-exercise-1210/skill-检测输出.txt` 为原始存档。

## 三、按 Skill 工作流执行（不是只装不用）

| Skill 规则 | 本次落实 |
|---|---|
| 每次会话先跑检测脚本 | 两个平台各跑一次，记录版本 4.1.128 |
| 从本机 `--help` 发现命令，不靠记忆 | `lceda-pro --help` 得到 activate/open/stop/doctor/session/mode/invoke/functions/doc/format；另查 `session --help`、`doc --help`、`invoke --help` |
| 用 `doc api` 渐进确认签名 | `--search Source` / `SYS_FileSystem`（得到 `sys_FileSystem` callPath）/ `LIB_Device`（得到 `lib_Device`）/ `PCB_PrimitivePour`（得到 create、rebuildAllCopperRegions） |
| 用 `invoke --code-file` 驱动 | 11 个独立 JS code-file，全部走 `lceda-pro invoke --session <自建 cli 会话> --args <JSON> --code-file` |
| 每个响应检查 `ok`，Source 方法检查自身 `ok` 并回读 | 放件后 `sch_SourcePrimitiveComponent.get` 回读；失败抛错不静默继续 |
| 写后等待正确屏障 | `waitForAllDocsConsistent` 后再读 DRC / 网表（`consistent.timeout=false`） |
| 只写在允许目录、不臆造工程名 | 工程名明确为 `W2B-Skill-LiIon555-1210-B`；ONLINE 模式 `getProjectsPaths()` 被拒（「非半、全离线客户端环境无法调用本接口」），如实适配为 `dmt_Workspace` + `dmt_Project` 工程路径 |
| 关闭自建会话 | 收尾用 `session close --session <id> --destroy`；**用户自己打开的窗口（origin:user）全程未碰** |

**一处必须记录的适配**：headless 会话被 EDA 回收后 `invoke` 返回 `SESSION_NOT_FOUND`；驱动脚本加了 `ensure_session()` 自动复用/新建 cli 会话，并用 `ex-reopen.js` 重新 `openProject`（bare editor 冷启动时 `getCurrentProjectInfo()` 返回 undefined，不能靠工作区树遍历判就绪）。

## 四、电路与真实工程判断

**关键约束**：标准双极 NE555 最低工作电压 **4.5V**，单节锂电只有 **3.0~4.2V**，直接挂电池带不动。两条路：加升压，或用 CMOS 555。本次选 **ICM7555IPA（DIP-8，2~18V，`C3304074`）直挂电池**，理由：器件少、手焊友好、无升压损耗。若用 TP5400（`C2891434`，充电+升压 5V 二合一）也能驱动 NE555，但多一颗 ESOP-8 芯片与升压损耗。

| 模块 | 器件 | 作用 |
|---|---|---|
| ① Type-C 输入 | J1 `C165948`、R1/R2 `C269696` 5.1k | 5V 取电；CC1/CC2 各下拉 5.1k（**漏了 C-to-C 线不给电**） |
| ② 锂电充电 | U1 TP4056 `C17702041`、R3 `C5123581` PROG 10k、C1/C2 `C46867109` 10µF、D1/D2 `C2889166` 状态灯、R4/R5 `C5123583` 1k、J2 `C49009989` PH2.0 电池座 | VBUS → 充电 → VBAT；CHRG/STDBY 灌电流点灯；EP 散热焊盘接地 |
| ③ 呼吸灯 | U2 ICM7555IPA、R6/R7 `C2912579` 100k、C3 10µF、C4 `C56174830` 100nF、C5 `C55554442` 10nF、Q1 `C2931710` MMBT3904、R8 1k、D3 LED | 555 无稳态在 TIMING 节点产生 1/3~2/3 VBAT 的三角波，**经 NPN 射随器缓冲**后驱动 LED 渐亮渐暗 |

> 为什么加 Q1：555 输出脚是方波，直接接 LED 只会闪不会呼吸。真正渐亮渐暗要靠 2/6 脚定时电容上的充放电电压，但该节点高阻、带不动 LED，所以用射随器做缓冲。这是本电路能「呼吸」而不是「闪烁」的关键。

**BOM 全部实查**：21 颗器件、每颗有真实立创编号（`BOM.csv`）。放件脚本加了两道闸：第一关键词用**精确 C 编号**（`lib_Device.search` 支持按编号命中单颗），以及**引脚数硬校验**——首轮模糊搜索曾把「1k」匹配成 4P 接线端子 `KF2EDGV-3.81-4P`、把「10nF」匹配成 4 脚滤波器，靠脚数当场剔除并换料，B 版重建后 21/21 全部正确。

## 五、结果（全部回读验证，不靠 `ok:true`）

| 指标 | 结果 |
|---|---|
| 原理图器件 / 网名短桩 / NC X | 21 颗 / 62 根 / 8 个 |
| 电源地专属符号 | **34 颗全部落地，0 跳过**；符号承载网名，落符号的脚导线不重复写网名 |
| 网表闭环硬审计 | **15 个网络，端点数逐个与预期一致；0 个 `$1N` 匿名网名；0 缺失 / 0 多出 → PASS**（⚠️ 2026-12-10 10:59 加注：此为当时内存态读数；10:58 用户重开工程导出 SVG 证实**导线未持久化**，重开后原理图实际无连线，见未完成项 #4） |
| 原理图 DRC | 致命 0 / 错误 0 / **警告 1**：`warn:ATTRMATCHCODE`（U1/C4/C5/Q1 的库属性匹配码，属器件库自带，主项目排针也报同款，改属性无效） |
| 器件重叠 | checked=21，**0 对** |
| 转 PCB / 板框 / 布局 | `importChanges(force)` + `autoLayout`：21 颗全部成功；板框 layer 11 折线已画 |
| 自动布线 | `routabitity=1`、211 条走线、18 过孔、**0 飞线**、0 出框、0 错误 |
| PCB DRC（布线后，**仅设计规则**） | `pcb_Drc.check(true,false,true)` → `passed=true` / 0 违规；**不含「原理图↔PCB 网表一致性」检查** |
| GND 铺铜 | 顶层 + 底层各一块，`rebuildAllCopperRegions` 重建 2 个区域，保存成功 |
| PCB DRC（铺铜后，**仅设计规则**） | `passed=true` / 0 违规。**2026-12-10 10:24 用户在 GUI 另见 1 条「网表错误 / 导入更新：PCB与原理图网表不一致」**，故不能说全链路 0 错误，详见 [映射表 8.7](exam-rules-mapping.md) |

产物：`原理图-全幅.png` / `.svg`、`netlist-protel2.txt`、`BOM.csv`、各阶段 JSON（`placed/pins/wire/verify/pcb/pour/drc-after-pour`）。

## 六、对昨天映射表的重要修正（P0 有答案了）

`docs/exam-rules-mapping.md` 第 2 节原写「第 7 步泪滴 + 铺铜**完全缺失**，全库检索 `pour`/`teardrop`/`copper` 零命中」。本次按 Skill 的 discover-first 规则查本机 4.1.128 客户端 API 后，结论要分层：

| 能力 | 客户端 API（4.1.128） | 说明 |
|---|---|---|
| **铺铜** | **有**：`pcb_PrimitivePour.create` / `rebuildAllCopperRegions` / `rebuildCopperRegionsByLayer` / `PCB_PrimitivePoured` / `EPCB_PrimitivePourFillMethod` | 本次已直接用 `invoke` 调用成功；考试要求的「重建铺铜」对应 `rebuildAllCopperRegions` |
| **泪滴** | **无**：`doc api --search teardrop` → `total: 0` | 客户端未提供该能力，不是 Wish2Board 没封装 |

所以「零命中」指的是 **Wish2Board 代码库（截至本次练习当时）未封装**，不是客户端没有。映射表已在对应章节补注这一点。

> **后续进展（2026-12-10 晚）**：当晚已把铺铜封装进主链路（`eda_pour` / `pour.js`），并补了 `eda_collect_pcb_snapshot` 与 `run_rule_scan` 接线。本节「代码库未封装」只描述练习当时的状态；现状见 [映射表 8.6](exam-rules-mapping.md)。

## 七、如实披露的未完成项

1. **泪滴未做**：客户端 4.1.128 `doc api --search teardrop` 返回 0，无 API 可调。考试「添加圆弧或线条泪滴」这 1 分拿不到，不硬造。
2. **原理图 DRC 仍有 1 条 `ATTRMATCHCODE` 警告**：库属性警告，非设计错误；未强行凑 0。
3. **考试级细节未做**：设计规则配置（6/8/20mil、`PWR_Class`、24/12mil 过孔）、指定坐标与锁定、70×40mm 圆角板框、字符丝印 Arial≥45mil、接口提示丝印、开尔文/USB 差分约束。本次练习按「快速上手示例」定位，只走通完整链路，未对齐考试评分表逐项。
4. **`sch_Document.save()` 返回 `false` = 持久化失败（2026-12-10 10:59 定案；11:20 已修复）**：当时误判为「无待保存变更」，理由是网表回读完整——但那只证明**内存/渲染层**写入生效。用户 10:58 从 GUI 导出的 SVG 与 09:07 内存态导出的 SVG 对比：**恰好少 62 条 line（= 62 根导线）**，TIMING/PROG/CHRG/LED_* 等导线网名标签全部缺失，而器件 21 颗、NetFlag 电源符号、NC X 都在。

   **根因（最小复现实验定案）**：`sch_SourcePrimitiveWire.add` 在 headless 会话写入**不持久化**（同会话读在、关会话重开即消失，save/persist/consistent 三个信号全部假成功）；而画布级 `sch_PrimitiveWire.create`（需图页激活）能真正持久化。器件/NetFlag 用 Source API 却能持久化——是 Source 导线接口的专属缺陷。

   **修复（11:14–11:26，已跨会话验证通过）**：改用画布级 API 重写 62 根导线（`run/repair-wires-canvas-1210.js`）+ Q1 E/C 桩分离（`run/fix-q1-v4.js`：原设计把 VBAT 符号摆在 Q1 E/C 公共交点 (480,300)，画布并组把 E 桵吞进 VBAT 导致 E-C 电气短接——删合并组、迁移 VBAT 符号到 (480,340)、E 桵向上带 LED_DRV）。终验：重开会话回读 **62 根导线、15 网络（含 LED_DRV）全部存活**；网表复核 `LED_DRV=[Q1-2,R8-1]`、`VBAT 含 Q1-3 不含 Q1-2`（E-C 不再短接）。修复后图 `docs/evidence/repair-wires-1210/LiIon555-Repaired-Final.png`。教训：**回读到数据 ≠ 持久化成功；验证持久化的唯一方法是重开工程后回读**。
5. **首轮 A 版工程 `W2B-Skill-LiIon555-1210` 作废**（4 颗料被模糊搜索选错），工作区里仍留着该废弃工程，未删除。
6. 本次是**官方 Skill 独立驱动脚本**的产物，**不等于** Wish2Board 主链路 A/B/C 验收案例完成；案例进度仍按 1/3 计。
7. **原理图↔PCB 网表一致性（已补上）**：`run_drc.js` 只跑 `pcb_Drc.check`（设计规则），没做网表比对；用户 GUI 实拍到 1 条「网表错误 / 导入更新」。规则库 `NET-005` 本来标「未实装」，**已在主链路实装为 `eda_import_changes` 内的硬闸门**（见 [映射表 8.8](exam-rules-mapping.md)）。但本练习脚本是独立驱动、不走主链路，所以它**不包含**这道闸门——练习工程这条网表错误需人工在 GUI「更新/查看差异」里修，或用主链路重跑。

## 八、复现

```bash
# 前提：已安装 easyeda-cli Skill、已打开嘉立创EDA专业版桌面客户端（ONLINE 可）
python run/skill-exercise-1210.py setup     # 建工程（幂等，已有 setup.json 则只重新挂载）
python run/skill-exercise-1210.py place     # 立创实查 + 试放 + 引脚数校验
python run/skill-exercise-1210.py pins      # 读引脚几何
python run/skill-exercise-1210.py wire      # 网名短桩 + 电源地符号 + NC X
python run/skill-exercise-1210.py verify    # 屏障 + DRC + 网表 + 重叠
python run/skill-exercise-1210.py image     # 导出 PNG/SVG
python run/skill-exercise-1210.py pcb       # 转 PCB + 板框 + 布局 + 布线 + DRC
python run/skill-exercise-1210.py pour      # 顶/底层 GND 铺铜 + 重建 + 复跑 DRC
```

脚本只依赖 `lceda-pro` CLI 与 Python 标准库，**不 import wish2board 包**；`pcb` 阶段复用了仓库里已实测的 `wish2board/tools/js/` 画布脚本作为 code-file。
