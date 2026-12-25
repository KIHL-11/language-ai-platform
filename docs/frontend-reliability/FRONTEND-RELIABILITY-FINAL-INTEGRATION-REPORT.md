# FRONTEND-RELIABILITY-FINAL-INTEGRATION-REPORT

状态：**FINAL CANDIDATE**（2026-12-11 20:20Z）。所有 PR 保持 Draft，未合并任何 PR。
报告人：T6 独立审核线程（非 #109/#110/#111/#112/#114 作者）。所有结论均由本线程自行运行或阅读代码得出，未引用作者报告的结论作为证据。

## 1. 精确候选

| 项 | 值 |
|---|---|
| main | `5bb2614`（20:20Z 复核未变化） |
| #109 矩阵 | `cdda6d9` `claude/project-thread-cffro1` |
| #110 Popover 修复 | **`22421d3`** `claude/project-thread-ajlkba`（取代 `5616d97`，新增 T6-F1 焦点修复） |
| #111 基线文档 | `648ec94` `claude/project-thread-5q3ts0` |
| #112 响应式审计 | `e7b4e31` `claude/project-thread-3vq41f`（= #109 + 2 提交） |
| #114 T7 响应式修复 | **`c246f03`** `claude/project-thread-nhe8mn`（= #112 + 4 提交） |
| 组合候选 | Draft #113 `claude/project-thread-j1bdak` @ **`45eb241`**（= 以上全部 + T6 探针 + 本报告），**DO NOT MERGE** |

合并：#112 → #110 → #111 → #114 依次合入，无冲突。#110 与 #114 都改 `ListeningWorkspace.tsx`，hunk 不相交，git 自动合并。

## 2. 组合候选 CI（#113 @ `45eb241`，GitHub Actions 实测）

| 检查 | 结果 |
|---|---|
| Browser E2E gate (0009 + 0014) — required | success |
| Backup, restore and 0014 rollback drill — required | success |
| Backend and tenant isolation (merge) — required | success |
| Frontend regression (merge) — required | success |
| collection — required | success（仍为 10 tests） |
| Browser matrix chromium-desktop / firefox-desktop / webkit-desktop / mobile-chromium / mobile-webkit | **全部 success**，每个 11 passed / 1 skipped（by design）；含 T7 的 responsive-layout hard assertions 与 F4 联合验收 |
| Popover repro chromium / firefox / webkit | **success**，每个 14 passed / 7 skipped（by design） |
| Popover repro mobile-chromium / mobile-webkit | **success**，每个 9 passed / 12 skipped（by design） |

22/22 check runs success。此后 #113 只追加本报告（docs-only）。Popover 回归（作者用例 + T6-F1 回归 + T6 探针）五引擎共 60 passed、0 failed；skip 均为写明原因的桌面/移动专属用例。

本地（cloud sandbox，Chromium 1243，Node 22）@ `45eb241`：Vitest **436/436**，oxlint 0 问题，`vite build` 通过，matrix harness `tsc --strict` 0 错误，Popover repro chromium + mobile-chromium 23 passed / 19 skipped。

历史：@`f557f50`（无 T7）矩阵仅 mobile-webkit Speaking 溢出红；@`7eed554`（T7 @`4a0ff51`）五个矩阵 job 因 NodeNext import 缺 `.js` 扩展名在 type-check 失败，T7 在 `c246f03` 修复。

## 3. T6 独立审核

### 审核方法
逐行阅读 #110 的 `anchorTracking.ts`、`popoverPosition.ts`、`DictionaryPanel.tsx`、`ListeningWorkspace.tsx` 变更，#109 的 config/workflow/spec，#112 的 audit spec 与报告；另写独立探针 `e2e/repro/t6-review.repro.spec.ts`，在 CI 五引擎上运行：

| 探针 | 内容 | chromium | firefox | webkit | m-chromium | m-webkit |
|---|---|---|---|---|---|---|
| P1 | 5 次开关后 window/document/visualViewport 上的 scroll/scrollend/resize/wheel/touchmove/keydown/pointerdown 监听全部移除 | pass | pass | pass | pass | pass |
| P2a | 移除 `onscrollend` 后：小滚动不关闭；滚出视野后关闭并把焦点还给词 | pass | pass | pass | skip（桌面输入） | skip |
| P2b | 移除 `onscrollend` 后：auto-follow 平滑滚动、词仍可见时不关闭 | pass | pass | pass | skip | skip |
| P3 | 同一滚动手势内词滚出再滚回：重现且焦点在 Popover 内，或关闭且焦点回到词；不得落在 body | @f557f50 **fail**（T6-F1）→ @45eb241 pass | 同左 | pass（WebKit 关闭并聚焦词） | skip | skip |
| P4 | 打开并稳定后 1.5s 内 0 次 DOM 变更、0 次滚动（无渲染/reveal 循环） | pass | pass | pass | pass | pass |

### 重点项结论

| 重点 | 结论 |
|---|---|
| Scrollend fallback | 特性检测 `'onscrollend' in window`；不支持时 150ms 静止判定，支持时 400ms 安全网。多容器用 Set 追踪；viewport 的 window/document/root 统一为一个 key。P2 验证无 scrollend 路径。Safari 26.2 起原生支持 scrollend，更早版本走 fallback，两条路径都需真机确认。 |
| 事件监听清理 | 所有 add 都有对称 remove（含 capture 标志），rAF / timer / ResizeObserver / MutationObserver 均在 cleanup 中释放。P1 五引擎通过。 |
| 焦点 | 打开聚焦 Close（`preventScroll`），关闭还给词（`preventScroll`），Esc 正常。T6-F1（短暂隐藏丢焦点）已在 #110 @22421d3 修复并复核。 |
| Auto-follow | 桌面：词可见时不关闭（作者测试 + P2b）。移动 Sheet 打开时暂停，关闭不跳动，下一句恢复。实现只影响 `scrollIntoView` 分支，未改动播放、进度保存逻辑。 |
| visualViewport | 定位使用 visualViewport 偏移并夹紧；Sheet 贴可视区底部并加 safe-area margin；监听 vv resize/scroll。仅 Playwright 与 jsdom 覆盖，真实软键盘/工具栏/捏合需真机。 |
| 移动端 Sheet | reveal 只滚动词所在容器的最小距离，已可见不滚动，用户滚动后不再自动滚动，过小视口在 Sheet 内显示原句。 |
| 滚动性能 | scroll 监听 passive，更新合并到每帧一次；`samePosition` 避免无变化的 setState；P4 证明无空闲循环。`isAnchorVisible` 每帧对祖先做 `getComputedStyle`，层级浅，可接受。 |
| 学习进度持久化 | #110 未改动进度保存、SRS、Study Bank 写入路径；Frontend regression 435/435 与 Browser E2E gate 全绿。 |
| 账号隔离 | 无后端改动；Backend and tenant isolation 全绿。 |

### T7（#114 @ `c246f03`）审核

| 要求 | 结论 |
|---|---|
| 修复 F1/F2/F3/F5，F6–F8 不扩大 | 仅 5 个产品文件的 Tailwind class：Speaking `label min-w-0` + `select block w-full`（F1）；Shadowing 区块与句子列表 `min-w-0 wrap-anywhere`（F2）；ClickableText / Listening 当前句、转写列表、Words & Chunks `wrap-anywhere` + `min-w-0`、Save/Saved `shrink-0`（F3）；Today 过滤 `flex-wrap`（F5）。未触及 F6–F8。 |
| 根因修复，无全局 overflow hidden | 是。grep 未见新增 `overflow-hidden`/`overflow-x`；新 spec 另外断言页面容器没有水平裁剪（防止用 overflow 掩盖）。 |
| 不删除/放宽测试 | 是。T5 audit 仍为 report-only，fixtures 抽到 `t5-fixtures.ts`；新增 `responsive-layout.spec.ts` 为 hard assertions（文档 scrollWidth ≤ viewport+1、无内部横向滚动、长词在视口内、select 在 label 内、Save 单行）。`app-shell.spec.ts` 未改动。 |
| 320–1440px / 五个 project | 矩阵五 project 全部 success（§2）。 |
| F4 与 #110 联合验收 | 在组合候选上：mobile 长词 Popover 在 visualViewport 内、layout viewport 未被撑大，mobile-chromium 与 mobile-webkit 通过；#110 的 `?longToken=1` 用例同样通过。 |
| 播放、进度、SRS、账号隔离 | 仅 class 改动；Frontend regression 与 Backend/tenant isolation required checks 通过。 |

### 审核发现

| ID | 级别 | PR | 描述 | 处理建议 |
|---|---|---|---|---|
| T6-F1 | **Low — FIXED @22421d3** | #110 | 词在一次滚动手势中滚出又滚回时，Popover 以 `visibility:hidden` 隐藏，Chromium/Firefox 会把焦点移到 `<body>`，Popover 重现后焦点不再在其内。WebKit 在手势反转时即触发 scrollend 并关闭 Popover（焦点正确还给词）。Esc 仍有效，正常关闭路径不受影响。主要影响键盘/读屏用户的少见路径。 | #110 @`22421d3`：隐藏时记录焦点是否在 Popover 内，重现时若焦点在 body 则聚焦 Close（`preventScroll`）。已复核代码；T6 P3（接受“重现且焦点在内”或“关闭且焦点在词”）在三个桌面引擎通过（移动端不适用，skip）。 |
| T6-F2 | Low | #109/#112 | 本地运行矩阵/审计会向“disposable” app 的 `backend/storage` 写入合成课程；防护只能检查端口和 loopback，无法识别存储目录，“必须用新 clone”仅为文档约束。CI 不受影响。 | 不阻塞。在 Mac 上运行必须用全新 clone（真机指南已写明）。后续可加存储目录环境变量或启动前检查 storage 为空。 |
| T6-N1 | 信息 | #109 | 若只合 #109 不合 #114，main 上 `Browser matrix (mobile-webkit)` 会红（Speaking 溢出）。 | #109 → #112 → #114 连续合并（见 §5）。 |
| T7-R1 | 信息 | #114 | `wrap-anywhere` 会降低 min-content 宽度；在 shrink-to-fit 容器中可能让普通单词也被断开。已检查：只加在 ClickableText（仅 Listening 使用）、Shadowing/Listening 区块与 Speaking 目标列表，均为块级/定宽上下文；Save/Saved 已 `shrink-0`，且有单行断言。 | 不阻塞；真机目测窄屏 Listening 普通句子不应出现词中断行。 |

无 High / Medium 问题；唯一需代码修复的 Low（T6-F1）已修复。

## 4. Ready Gate

| PR | 精确 HEAD | IMPLEMENTED | TESTED | REVIEWED | REAL-MAC VERIFIED | Gate |
|---|---|---|---|---|---|---|
| #111 | `648ec94` | yes | n/a（文档） | yes | n/a | **READY**（文档合并验收，需 Owner 批准） |
| #110 | `22421d3` | yes | 五引擎 CI + T6 探针 | yes | **no** | **BLOCKED on 真机验收**（代码层面 ready） |
| #109 | `cdda6d9` | yes | 五 project CI | yes | n/a | **READY**，须与 #112、#114 连续合并 |
| #112 | `e7b4e31` | yes | 五 project CI | yes | n/a | **READY**，在 #109 之后 |
| #114 | `c246f03` | yes | 五 project CI + hard assertions | yes | 未做（建议窄屏目测） | **READY**，在 #112 之后 |

注意：组合 CI 绿只证明 *这个组合* 绿。按 Strict Policy，每合一个 PR 后，下一个 PR 必须先更新到新 main 并重新拿到 5 项 required。

## 5. 建议合并顺序（需 Owner 逐个批准）

1. **#111**（独立文档，随时）
2. **#109** → 3. **#112** → 4. **#114**（链式叠加：#112 含 #109 的相同提交，#114 含 #112 的相同提交；按此顺序合并不会重复带入提交，且 main 上的 mobile-webkit 矩阵在 #114 合入后恢复绿）
5. **#110**（真机验收通过后；与 #114 在 `ListeningWorkspace.tsx` 自动合并无冲突，已在组合候选验证）

#110 也可在真机通过后提前到第 2 位；顺序不影响冲突。每次 main 变化后：确认各 PR 精确 HEAD，必要时 update branch，重跑 5 项 required；合并结束后在 main 上确认矩阵与 Popover repro。

## 6. 真机验收

见 [T6-REAL-DEVICE-ACCEPTANCE.md](T6-REAL-DEVICE-ACCEPTANCE.md)：全新 clone、`git checkout --detach 22421d3`、Vite harness 局域网访问，Mac Safari 8 项 + iPhone Safari 10 项。只有真机证据才能标记 REAL-MAC / REAL-IOS VERIFIED。

## 7. 边界

未修改 #106、Phase 9、Ruleset、部署配置、生产资源或真实学习数据。新增检查（T6 探针、T7 responsive-layout）都在已有的 non-required workflow 中运行，未改 Ruleset，不是 required。
