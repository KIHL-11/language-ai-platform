# FRONTEND-RELIABILITY-BASELINE-REPORT

日期：2026-12-11 · 基线 main：`5bb2614b1b92d42dbccd9c25d3066154dc84b820` · 本报告只记录基线，不包含修复。

状态标记：IMPLEMENTED / TESTED / REVIEWED / MERGED / REAL-MAC VERIFIED。没有证据的项不标 PASS。

## 1. 任务状态总览

| 任务 | 状态 | Branch / PR / SHA | 证据 |
|---|---|---|---|
| T0 本地工作恢复 | COMPLETE（只读审计） | — | 本文 §2 |
| T1 问题复现 | REPRODUCED（未修复） | `claude/project-thread-ajlkba` · Draft #110 · `9d66a3e` | `docs/frontend-reliability/T1-POPOVER-REPRO.md`、`evidence/t1-before/*.png` |
| T2 浏览器矩阵 | IMPLEMENTED + TESTED（非 required） | `claude/project-thread-cffro1` · Draft #109 · `cdda6d9` | Actions run 48849758622 |
| T3/T4 Scrollend + Clamp 修复 | 已授权，进行中（与 T1 同分支） | #110 | — |
| T5 响应式审计 | 待开始（T2 已完成） | — | 已知 1 个发现，见 §4.3 |
| T6 独立审核 / REAL-MAC | 未开始 | — | — |

所有任务目前都没有达到 REVIEWED、MERGED 或 REAL-MAC VERIFIED。

## 2. T0：原始实现恢复审计

结论：ORIGINAL IMPLEMENTATION EVIDENCE = UNAVAILABLE。不认定任何历史实现已完成。

- GitHub：103 个分支的代码、全部 commit message、PR 和 Issue 中搜索 `scrollend` / `layout clamp` / `clampLayout`，结果为 0。
- 原会话 "Layout-Clamp and Scrollend Remediation"：会话元数据显示它在云端容器运行，工作分支是 `claude/phase9-deployment-engineering`（#106），没有未推送的工作。转录只能在受信任设备上读取，所以"它实际做的是 Phase 9"是推断。#106 分支相对 main 没有 frontend 或 e2e 改动。
- 用户 Mac 本地主仓库（只读检查）：未推送 commit 为 0；reflog、本地分支和 stash 都没有相关代码。`stash@{0}` 是 M5.1 词典的工作，予以保留。本地 main 落后 origin/main，不做处理。
- Codex worktree `codex/ch-01-02-f1-f3`：AI Chunk 的工作，工作树干净，已全部推送，与本任务无关。
- 处置：后续开发使用基于最新 origin/main 的独立 worktree，不修改本地未提交数据。

## 3. CI 与 Ruleset 基线

- Ruleset `main-protection-phase1`（active），保持不变：strict status checks、仅允许 merge commit、禁止 force push 和删除。
- 5 项 required checks：Browser E2E gate (0009 + 0014)、Backup, restore and 0014 rollback drill、Backend and tenant isolation (merge)、Frontend regression (merge)、collection。main `5bb2614` 上全部 success。
- 新增检查都不是 required：#109 的 `Browser matrix (*)` / `Browser matrix summary`，以及 #110 的 `Popover repro (*)`，都在独立的 workflow 文件中。

## 4. 复现与矩阵结果

### 4.1 T1：Popover 缺陷（#110 @ `9d66a3e`）

| 缺陷 | 用例 | 结果 |
|---|---|---|
| Clamp 导致弹层遮挡被点击的单词 | `frontend/src/dictionary/popoverPosition.repro.test.ts`（3 个） | FAIL：扫描的 112 个尺寸组合中有 79 个遮挡锚点 |
| Auto-follow 程序化滚动误关弹层 | `frontend/src/components/DictionaryPanel.repro.test.tsx` | FAIL |
| visualViewport：软键盘、resize | 同上（2 个） | FAIL |
| 浏览器端复现 | `e2e/repro/dictionary-popover.repro.spec.ts` | Chromium 4 失败 / 1 通过；Mobile Chromium 2 失败 |
| 跨引擎复现（CI） | `Popover repro (chromium / firefox / webkit / mobile-chromium / mobile-webkit)` | 5 个引擎全部 FAIL，符合预期 |

- Vitest 共 413 passed / 6 failed，6 个失败全部是新增的 repro 用例。lint 和 build 通过。
- 预期结果：#110 上的 `Frontend regression (head/merge)` 现在是红的，原因就是这些故意失败的 repro 用例。T3/T4 修复后必须转绿，否则 #110 不能合并。

### 4.2 T2：浏览器矩阵（#109 @ `cdda6d9`，run 48849758622）

| Project | 结果 |
|---|---|
| chromium-desktop | PASS（3 passed，1 skipped by design） |
| firefox-desktop | PASS（同上） |
| webkit-desktop | PASS（同上） |
| mobile-chromium | PASS（同上） |
| mobile-webkit（iPhone 15） | FAIL：真实产品缺陷，见 §4.3 |

- 五项 required checks 在 `cdda6d9` 上全部 success；collection 仍为 10 tests。
- 能力快照：5 个 project 的 scrollend、visualViewport、ResizeObserver、dvh 都可用（Playwright WebKit 对应 Safari 26.0）。旧版 Safari 仍需要 fallback。

### 4.3 新发现（交给 T5，不扩大 T3/T4 的范围）

- Speaking 页面在 iPhone 15 视口下横向溢出：scrollWidth 407 > 393。见 PR #109 的评论 issuecomment-7630923259。严重程度待 T5 评估。

## 5. 风险与阻塞

- REAL-MAC VERIFIED 需要真实的 Mac Safari 和 iOS 设备证据，不能用 Playwright WebKit 代替。
- 引入 scrollend 必须带 feature detection 和 fallback；不能用 setTimeout 掩盖问题。
- #109 和 #110 都会新增 workflow 和 e2e 配置，合并时可能冲突，需要协调合并顺序。#82/#83 也会改到 Listening/Dictionary 相关文件。
- 本报告和所有任务都没有改动 #106、Phase 9 部署配置、Ruleset、生产资源或真实学习数据。

## 6. 下一步与授权

- T3/T4 在 #110 上完成修复，产出修复前失败、修复后通过的证据和 IMPLEMENTATION-REPORT。
- T5 开始做 320–1440px 响应式审计，先只报告。
- T6 做独立审核、全量 CI 和 REAL-MAC 验证。
- 任何合并都需要 Owner 授权。
