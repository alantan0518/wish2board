# Wish2Board · 第 1 周上手 Checklist（12.05 – 12.12）

> 目标：跑通官方教程，摸清嘉立创EDA CLI 的真实能力边界，并**刻意记录 AI 翻车点**（这些就是规则库的一手素材）。

---

## 一、环境准备（必做，一次性）

- [ ] 下载安装**嘉立创EDA专业版桌面客户端**（lceda.cn/page/download），**版本 ≥ v4.1.118**（不是 4.1.70，要 Source API 全能力）
- [ ] 确认是**专业版**（不是标准版/浏览器版——只有专业版桌面客户端内置 CLI）
- [ ] 记录安装路径（Windows 默认类似 `C:\Users\tan_k\AppData\...\LCEDA-Pro`）
- [ ] 打开一次专业版，确认能正常启动（CLI 需要编辑器在线，或运行时 `lceda-pro open`）

## 二、安装官方 CLI Skill

- [ ] 下载 https://github.com/easyeda/easyeda-cli-skill 的 ZIP
- [ ] 解压 → 文件夹重命名为 `easyeda-cli`
- [ ] 放入 `C:\Users\tan_k\.claude\skills\easyeda-cli`（**SKILL.md 必须直接位于该目录下**）
- [ ] 验证安装：
  - Git Bash：`bash ~/.claude/skills/easyeda-cli/scripts/detect-easyeda-cli.sh --text`
  - PowerShell：`powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\skills\easyeda-cli\scripts\detect-easyeda-cli.ps1" -Text`
- [ ] 记录检测结果：发行版（lceda-pro = 国内版）、安装目录、版本号

## 三、跑通官方 555 呼吸灯练习（报名前指定练习）

1. [ ] 手动创建一个**纯英文短路径**空目录（不要中文和空格），如 `D:/wish2board/lab/555-practice`
2. [ ] 在该目录启动 Agent（或把 Agent 工作目录设到这里）
3. [ ] 发送这句官方练习提示词：

   > 请先安装并使用[嘉立创EDA CLI Skill](https://github.com/easyeda/easyeda-cli-skill)，做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。

4. [ ] 关键动作逐条批准，**不要开"跳过所有权限"**
5. [ ] 用 `lceda-pro doctor` 确认端点 `connected: true`
6. [ ] 全程记录：AI 在哪一步卡住、问了你什么、翻了什么车

## 四、（进阶可选）跑通官方徽章板（LED 点阵，294 器件四层）

> 这是在 555 练习之后、更接近真实难度的靶子，也是后续测试案例要"简化复现"的对象。

- [ ] 准备提示词（官方原文）发给 Agent
- [ ] 设计提示词（官方原文）发给 Agent，工程名 `prompt-badge`
- [ ] 按官方 7 项验收清单逐项核对（见下方模板）

### 官方 7 项验收清单

| # | 项目 | 要求 |
|---|---|---|
| 1 | DRC | PCB 设计规则检查 = 0 错误 |
| 2 | 叠层 | L1 信号 / In1 GND / In2 5V / L4 信号 |
| 3 | 外形 | 96.5 × 49.5 mm（3800 × 1950 mil） |
| 4 | BOM | 每颗料有立创编号、嘉立创贴片库有货 |
| 5 | 导出 | Gerber（压缩包）、BOM(CSV/XLSX)、坐标文件均存在且非空 |
| 6 | 器件 | 256 LED、2×HT16K33A、CH32V203C8T6、12MHz 晶振、USB-C、保险丝、ME6211、LSM6DS3TR-C、3 按键、1×4 SWD |
| 7 | 网表 | ⭐ 人工核对网表（官方自认"AI 生成的原理图可能有连接错误"） |

## 五、⭐ 翻车记录模板（每跑一次填一张，规则库素材）

> 这是第 1 周**最有价值**的输出。官方说"每次生成结果不稳定、需人工核对"——你的任务就是把"不稳定在哪"记成结构化数据。

```markdown
## 翻车记录 #001
- 练习任务：555 呼吸灯 / 徽章板
- 模型：_____（如 deepseek-v4 / claude-opus）
- 环节：原理图 / 布局 / 布线 / DRC / 导出 / 下单
- 现象（AI 做了什么错的）：_____
- 你的困惑/卡点（小白视角）：_____
- 根因归类：□清不清网表 □漏接/错接 □封装/选型 □看不懂 □布局 A 不知摆哪 □其他
- 对应规则库条目（事后标注）：PWR/DIG/USB/DFM/…/ARC/…
- 一句"小白人话"教训：_____
```

**翻车点示例（先埋好，跑的时候对号入座）**：
- AI 画的 555 电路缺限流电阻、漏 Type-C 的 CC 下拉电阻？
- AI 选的分压/定时电阻容值对不对？呼吸频率是否在预设范围？
- 锂电池充电电路有没有漏充电管理芯片的输入/输出电容？
- PCB 布局时，会不会把晶振/退耦放得远离主控？

## 六、第 1 周交付物

- [ ] 环境检测结果截图（发行版 + 版本号）
- [ ] 555 呼吸灯板 .eprj3 工程 + 导出文件（Gerber/BOM/坐标）截图
- [ ] **翻车记录 ≥ 5 条**
- [ ] 一页《CLI 能力边界实测报告》：哪些能做、哪些要绕、哪些官方说不行（SPICE/电磁热/3D光追）

## 七、本周同步动作（不可漏）

- [ ] **报名立项**（官网 → 报名立项 → 填信息 → **必须扫码进群**）
- [ ] **新建 GitHub 公开仓库**，命名建议 `wish2board`，当天提交第一个 commit（开发记录连续性从今天起算）
- [ ] 仓库 README 先占位：项目名 + 一句话简介 + 统一参赛话题（两个标签都先写上占位）
  - `#嘉立创EDA AI生态热身赛`
  - `#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

---

## 附：官方常见问题速查（跑的时候省得翻文章）

| 现象 | 处理 |
|---|---|
| `lceda-pro: command not found` | 用完整路径 / 重开终端 / 确认装的是专业版 |
| `doctor` 返回 `connected:false` | 打开嘉立创EDA，或运行 `lceda-pro open` |
| Agent 找不到器件 | 检查网络和器件库 |
| DRC 不是 0 | 让 Agent 修完违规项再跑 DRC |
| AI 会话卡住 | 发"继续"；不行就关会话重开 |
| 路径乱码/写入失败 | 工程移到短的纯英文路径，不要有空格 |
