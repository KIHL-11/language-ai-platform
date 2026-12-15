# Wave 1 · Lane A · V2-01 证据包（#114）

- 审核对象：#114 `claude/project-thread-nhe8mn` @ `dc415e83962acdd8b34552cb8e33a784ec07fd68`（Draft）。它是 T7 的提交 `5d4771a`、`e8cdedf`、`4a0ff51`、`c246f03`，加上合并进来的 main `1fcaac9`。
- 本 Lane **没有向 #114 推送任何提交**。全部验收证据都来自已有的 head，独立审核者可以直接绑定这个 SHA。
- 收集者：Claude（协调会话）。这不是独立审核结论，原生 `security_review` 为 null。

## 1. CI（精确 head dc415e8，2026-12-15）

| Run | Workflow | 结果 |
|---|---|---|
| [49558364882](https://github.com/KIHL-11/language-ai-platform/actions/runs/49558364882) | Phase 8 cloud foundation（Backend and tenant isolation head/merge；Frontend regression head/merge） | success |
| [49558364807](https://github.com/KIHL-11/language-ai-platform/actions/runs/49558364807) | Frontend browser matrix（non-required） | success |
| [49558364767](https://github.com/KIHL-11/language-ai-platform/actions/runs/49558364767) | Disposable Cloud Chromium E2E（0009、0014） | success |
| [49558364857](https://github.com/KIHL-11/language-ai-platform/actions/runs/49558364857) | Browser E2E collection gate | success |
| [49558364872](https://github.com/KIHL-11/language-ai-platform/actions/runs/49558364872) | Backup、restore、0014 rollback drill | success |

`check-runs` 共 17 个，全部 completed / success。

**Browser matrix，五个项目（job 日志）**

| 项目 | 结果 |
|---|---|
| chromium-desktop | 11 passed / 1 skipped |
| firefox-desktop | 11 passed / 1 skipped |
| webkit-desktop | 11 passed / 1 skipped |
| mobile-chromium | 11 passed / 1 skipped |
| **mobile-webkit** | **11 passed / 1 skipped**（这是此前在 main 上失败的项目） |

- 每个项目各有 1 个 skip，都是 main 上已经存在的、按设备区分的设计性跳过（`e2e/matrix/app-shell.spec.ts:67`：resize 只在桌面项目运行；`:79`：touch 只在移动项目运行）。#114 **没有新增 skip**。
- mobile-webkit 通过的测试包括 F1 Speaking（320–1440 px，含已保存的目标 chunk）、F2 Shadowing、F3 Listening、F5 Today、其余主要页面无横向溢出，以及 F4 popover 位于 visual viewport 之内。
- 前端回归（CI head 和 merge）：56 个文件，**414/414**。

## 2. 断言保留核对（Speaking 等）

- `responsive-audit.spec.ts` 中删除的 113 行是**把 fixture 移到** `e2e/matrix/t5-fixtures.ts`。
- 核对方法：把 main 上 `responsive-audit.spec.ts` 中的全部 `expect(...)` 行，与 #114 中 `responsive-audit.spec.ts` 加 `t5-fixtures.ts` 的全部 `expect(...)` 行，各自排序后做 `comm` 比较。结果：**main 13 条，#114 13 条，main 独有的为 0 条**。
- `Speaking` 页面仍在页面列表中（`t5-fixtures.ts:36`）。
- `frontend/src/**/*.test.tsx` 中没有删除任何测试行（diff 中只有新增）。
- 新增的硬断言集中在 `e2e/matrix/responsive-layout.spec.ts`（199 行）。

## 3. 本地复现（独立于 CI）

- 环境：x86_64 Linux，Node v22.23.5（CI 使用 Node 24），工作树为 dc415e8 的 detached worktree。
- `npm ci`：成功。
- `vitest run`：56 个文件，**414 passed**，0 failed。
- `npm run lint`（oxlint）：通过，0 个问题。
- `npm run build`：成功，有一个已知的 chunk size 告警（V2-13 中已记录）。
- **没有执行**：本地五引擎矩阵（会话无法下载 Firefox 和 WebKit 引擎，以 CI 为准）；真实 Mac 和 iPhone Safari（V2-02 要求真机，属于 Owner 设备）。

## 4. V2-01 验收状态

| 验收项（#116 DELIVERY V2-01） | 状态 |
|---|---|
| 五个项目在准确候选上的结果 | **PASS**（dc415e8，见 §1） |
| Mobile WebKit 矩阵转绿 | **PASS** |
| 320–1440 px 截图 | 已有：`docs/frontend-reliability/evidence/t7/*`（基于 c246f03 之前的本地 Chromium）。dc415e8 只合并了 main，相对 c246f03 只多出 1 个文档文件（`FRONTEND-RELIABILITY-BASELINE-REPORT.md`），产品代码没有变化 |
| 所有 Speaking 断言保留 | **PASS**（§2） |
| 独立审核 | **PENDING**（Codex 或另一个审核者） |
| 真实 Mac / iPhone | **NOT VERIFIED**（属于 V2-02 的范围） |

状态：TESTED（CI 五引擎，加本地 vitest、lint、build）。没有经过审核，没有合并，保持 Draft。
