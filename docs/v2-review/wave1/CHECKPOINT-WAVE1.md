# Implementation Wave 1：检查点

**授权**（Owner，2026-12-15）：确认 ADR-R-03；Lane A–D 可以独立分支开发、做合成测试、签名提交、推送、创建 Draft PR。
**禁止**：合并、部署、修改 main 或 Ruleset、购买资源、操作真实学习数据。
**登记**：#115 comment 7737799071。

## 本地基线（main 1fcaac9）

- 环境：x86_64，Python 3.12，`backend/requirements.txt` 全量（CPU torch），一次性 PostgreSQL 16，CI 的环境变量。
- 结果：**1053 passed，9 skipped**。9 个 skip 全部是 `audit_skips.py` 允许列表中的 `test_dictionary_real_data`（RUN_REAL_DICTIONARY_SMOKE）。审核通过，0 个意外 skip。

| Lane | 任务 | 分支 | 状态 |
|---|---|---|---|
| A | V2-01 | #114 @ dc415e8（已有分支） | 证据已收集（`LANE-A-V2-01-EVIDENCE.md`），等待独立审核 |
| B | V2-04 SEC-01..04 | `claude/v2-04-resource-limits` | 进行中（subagent） |
| C | V2-R1 steps 1–5 | `claude/v2-r1-core-runtime` | 进行中（subagent），C1 在 B 之后合并 |
| D | V2-11/P-1 | `claude/v2-11-synthetic-dictionary` | 进行中（subagent） |

**保持不变**：SEC-07 OPEN；#106 不修改；V2-03/P-2 不实施；#116 的 8 项成果继续等待外部输入。
