# Language AI Platform V2.0

**ENVIRONMENT-READINESS = PASS**（2026-12-13，Owner 复核）。此前把 `deploy/` 当作 main 验收必要项，判定有误。当前 main 为 `1fcaac9c1afb2710c8ba85a917a366feacb318d7`，部署目录属于 Draft #106。环境通过与产品发布审批是两个独立状态。

| 文档 | 供后续任务使用 |
| --- | --- |
| [现状与 PR 审计](AUDIT.md) | main 能力、实际证据、开放 PR 去重、Phase 9 安全复核 |
| [共享核心与三种版本](ARCHITECTURE.md) | 产品范围、部署决策、接口、数据、故障与成本边界 |
| [UI 方案](UI.md) | 页面、桌面与移动布局、状态、可访问性和场景验收 |
| [实施与验收](DELIVERY.md) | 功能欠账、缺陷、技术债、待验证项、依赖和发布门禁 |
| [证据索引](EVIDENCE.md) | 基线、检查结果、逐文件清单与后续交接模板 |

本包是提案基线。后续实施按 [#115](https://github.com/KIHL-11/language-ai-platform/issues/115) 分配任务和分支并记录审批。Owner 提供的本轮目标作为 V2 输入，仓库对话索引指向的外部历史归档在当前机器不可用，聊天中未提供独立的完整 V2 规格正文。本文档中的范围和指标是可评审的设计决策。
