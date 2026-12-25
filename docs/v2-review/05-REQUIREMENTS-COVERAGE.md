# 05 — 原始 17 章需求覆盖率检查

- 需求来源：#115 comment 7673826009。#116 已把它冻结为 `docs/v2/requirements/V2.0-ORIGINAL-REQUIREMENTS.md`。
- 被检对象：#116 @ `5718554` 中的设计文档（README、ARCHITECTURE、AUDIT、UI、DELIVERY、EVIDENCE、OPEN-PRS）。
- 判定标准：
  - **C**（覆盖）：有可执行的设计内容或任务，且有验收方式。
  - **P**（部分）：只提到方向，缺接口、数据或验收。
  - **M**（缺失）：没有对应内容。
- Codex 自报但未推送的成果（AI Gateway、DB、PG Validation、免费部署、学习引擎、54 项债务、成本、UI 原型）**不计入**，因为远端不存在。
- 日期：2026-12-13

## 1. 按章汇总

| 章 | 主题 | 判定 | #116 所在位置 | 主要缺口 |
|---|---|---|---|---|
| 一 | 角色 | n/a | — | 无交付物要求 |
| 二 | 背景与审计 | **C** | AUDIT.md、EVIDENCE.md、BASELINE-FILES.txt、OPEN-PRS.tsv | Issues（关闭的）和历史架构文档的审计范围只写了“历史文档”，没有列出清单 |
| 三 | 总体目标（三版本共享代码） | **C** | ARCHITECTURE ADR-01/03、交付矩阵 | — |
| 四 | 产品功能（10 个模块） | **P** | AUDIT「main 功能」表、UI.md 页面表 | 见 §2：多数模块只有现状描述，没有补全设计 |
| 五 | UI/UX | **P** | UI.md | 缺 Design System（字体、色彩 token、间距、组件、深色模式），缺平板布局，视口验收只写到 1440（需求为 320–2560），缺可运行原型 |
| 六 | 双版本免费部署 | **P** | ARCHITECTURE 交付矩阵、“免费定义” | 没有逐项核验的服务商清单（6.3 的 18 个字段），没有核验日期和 URL，没有三档 profile（Zero/Low/Scalable）的明确定义。01/02 号补充了这一部分，但仍受网络限制 |
| 七 | 统一技术架构（适配器、Feature Flag、REGION 变量） | **P** | ARCHITECTURE「运行分层」 | 没有审计实际环境变量（见 03 号 A-2：`AI_PROVIDER` 只支持 openai/openrouter；`LANGUAGE_AI_DEPLOYMENT_MODE` 只有 personal/cloud），没有最终接口定义，没有说明 AWS 如何成为 Scalable profile 的映射 |
| 八 | AI Gateway | **M** | 只有一句“模型适配器” | 15 个要素全部缺失，没有分项成本统计，没有 BYO key 安全存储方案（04 号 SEC-05 给出约束） |
| 九 | 数据库与数据治理 | **P** | ARCHITECTURE「状态契约」「导入导出」 | 缺 ER 图、Repository 层说明、缓存、同步冲突、国内/海外/本地三种存储策略，缺删除与隐私的细节 |
| 十 | 安全体系（威胁建模，20 个面） | **P** | AUDIT「#106 单独阅读」「补充安全复核」 | 没有按 Critical/High/Medium/Low 分级的发现清单，没有逐条复现和回归测试。04 号补充了 SEC-01..09 |
| 十一 | Control Plane V2 | **P** | #115 正文、EVIDENCE 交接模板、DELIVERY V2-15 | 缺 FAILED/SUPERSEDED 状态、STAGING/PRODUCTION VERIFIED 标记、依赖图、Review/Merge Queue 的具体做法，“评论能否自动触发”未验证（#115 也只列为试点项） |
| 十二 | 测试与发布 | **P** | DELIVERY「发布顺序与验收门禁」、UI 验收 | 测试金字塔 13 层没有逐层说明现状与缺口，三 profile 测试矩阵缺失，模拟器与真机的区分只在 UI 验收中出现 |
| 十三 | 成本模型 | **M** | ARCHITECTURE「免费定义」只给原则 | 缺 1/10/100/1000 用户的月度模型、12 个成本项、5 类成本标记、预算保护机制 |
| 十四 | 交付物（20 个文件加 12 类图表或材料） | **P** | 5 个文档 | 文件映射见 §3；缺 ER 图、数据流图、部署拓扑、Agent 协作流程图、技术债清单、可直接执行的任务提示词 |
| 十五 | 执行方式（Phase A–K） | **P** | — | 没有记录 Phase I/J（交叉审核和修正）的执行结果。本审核分支承担了一部分 Phase I |
| 十六 | 权限边界 | **C** | README、DELIVERY 第 5 步 | — |
| 十七 | 最终验收（11 问加 9 类状态标记） | **M** | — | 没有 `LANGUAGE-AI-PLATFORM-MASTER-DESIGN-REPORT-V2`。03 号 §3 回答了 11 问中的 6 问 |

**统计**（16 个有交付要求的章）：C = 3，P = 10，M = 3。

## 2. 第四章子模块明细

| 模块 | 判定 | 现有设计 | 主要缺口 |
|---|---|---|---|
| 4.1 Today | P | 现状加 UI 主操作 | 英德双轨计划、薄弱项、连续记录、目标管理、多设备同步 |
| 4.2 Library | P | 现状、UI、媒体限额 | 标签、搜索、去重、版权来源记录的数据模型 |
| 4.3 Listening | P | UI 与 #110/#114 衔接 | 双语字幕、变速、听写、进度恢复的接口 |
| 4.4 AI Chunk | P | 现状一行 | 难度分级、词频、场景迁移、去重合并、掌握度、自动复测；“禁止编造来源”的校验机制（04 号 SEC-09 给出） |
| 4.5 Dictionary | P | DQ-02 任务 V2-11 | 中文释义、多义选义、发音、缓存与本地/云兼容的规格 |
| 4.6 Speaking | P | Topic Mock 与智能会话的区分 | 角色扮演、语法纠正、提示依赖度、流畅度评估、长期追踪；实时与异步语音的区分只在现状中提到 |
| 4.7 Shadowing | M | 只有现状一行 | 发音对齐、停顿、重音节奏分析全部缺失 |
| 4.8 Study Bank | P | 不重置 SRS 已作为验收 | Grammar、Speaking Errors、Pronunciation Errors 等资产类型，归档恢复、批量管理 |
| 4.9 SRS | M | — | 识别、理解、输出分离；D0–D14；FSRS 评估（03 号 B-1 给出兼容方案） |
| 4.10 AI Tutor | M | — | 长期档案、计划、周复盘全部缺失 |

## 3. 第十四章文件映射

| 原始约定文件 | #116 实际位置 | 状态 |
|---|---|---|
| 01-SYSTEM-AUDIT | AUDIT.md | C |
| 02-PRODUCT-REQUIREMENTS | requirements/V2.0-ORIGINAL-REQUIREMENTS.md（原文） | P（只有原文，没有产品化需求） |
| 03-MASTER-ARCHITECTURE | ARCHITECTURE.md | P |
| 04-FEATURE-COMPLETENESS-MATRIX | AUDIT「main 功能」 | P（没有完成度百分比或状态枚举） |
| 05-UI-UX-DESIGN-SYSTEM | UI.md | P |
| 06-DATABASE-ARCHITECTURE | — | M |
| 07-AI-GATEWAY | — | M |
| 08-CHINA-FREE-DEPLOYMENT | ARCHITECTURE 矩阵一列；本分支 01 号 | P（UNVERIFIED） |
| 09-GLOBAL-FREE-DEPLOYMENT | ARCHITECTURE 矩阵一列；本分支 02 号 | P |
| 10-LOCAL-EDITION | 矩阵一列、DELIVERY V2-09 | P |
| 11-SECURITY-ARCHITECTURE | AUDIT 部分；本分支 04 号 | P |
| 12-TESTING-STRATEGY | DELIVERY 门禁 | P |
| 13-ENGINEERING-CONTROL-PLANE-V2 | #115 加交接模板 | P |
| 14-COST-MODEL | — | M |
| 15-RISK-REGISTER | — | M |
| 16-IMPLEMENTATION-ROADMAP | DELIVERY 发布顺序；本分支 06 号 | P |
| 17-TASK-DEPENDENCY-GRAPH | —；本分支 06 号 | M → 由 06 号补充 |
| 18-ACCEPTANCE-CRITERIA | DELIVERY 各行「验收」列 | P |
| 19-OPERATIONS-RUNBOOK | 只有 #106 的 AWS runbook | P（免费 profile 没有） |
| 20-EXECUTIVE-SUMMARY | README.md | P |

## 4. 结论与整合建议

1. #116 是一份质量较好的**基线审计**：现状核对准确，见 03 号 §1。但它还不是原始第十四章要求的完整设计包。缺失最大的三块是：AI Gateway（八）、成本模型（十三）、学习引擎（4.9/4.10）。
2. Codex 自报的 8 项成果如果在其临时工作区里存在，正好能补上这些缺口。Codex 恢复后，第一步应当是**推送这些成果**，再按本表逐行重新判定。在推送之前，这些成果不能算作完成。
3. 整合方式：由 Codex 或协调者在 #116 中引用本分支的 01–06 号文档（以文档 PR 的方式），或由 Owner 决定合并路径。本分支不会写入 #116。
