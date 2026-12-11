# FRONTEND-RELIABILITY-FINAL-INTEGRATION-REPORT

状态：**INTERIM（T7 候选尚未提供）**。T7 到达后在同一文件更新，并重跑全部检查。
报告人：T6 独立审核线程（非 #109/#110/#111/#112 作者）。所有结论均由本线程自行运行或阅读代码得出，未引用作者报告的结论作为证据。

## 1. 精确候选

| 项 | 值 |
|---|---|
| main | `5bb2614`（截至 2026-12-11 20:10Z 未变化） |
| #109 矩阵 | `cdda6d9` `claude/project-thread-cffro1` |
| #110 Popover 修复 | `5616d97` `claude/project-thread-ajlkba`（代码最后改动 `814e1d5`） |
| #111 基线文档 | `648ec94` `claude/project-thread-5q3ts0` |
| #112 响应式审计 | `e7b4e31` `claude/project-thread-3vq41f`（= #109 的两个提交 + 2 个提交） |
| T7 | 待定 |
| 组合候选 | Draft #113 `claude/project-thread-j1bdak` @ `f557f50`（= 上述合并 + T6 探针），**DO NOT MERGE** |

合并：#112 → #110 → #111 依次合入 main，无冲突。#110 与 #109/#112 无重叠文件。

## 2. 组合候选 CI（#113 @ `f557f50`）

| 检查 | 结果 |
|---|---|
| Browser E2E gate (0009 + 0014) — required | success |
| Backup, restore and 0014 rollback drill — required | success |
| Backend and tenant isolation (merge) — required | success |
| Frontend regression (merge) — required | success |
| collection — required | success（仍为 10 tests） |
| Browser matrix chromium-desktop / firefox-desktop / webkit-desktop / mobile-chromium | success |
| Browser matrix mobile-webkit | **failure**：Speaking 横向溢出（T5 F1，属 T7 范围，非回归） |
| Popover repro mobile-chromium / mobile-webkit | success（9 passed，11 skipped by design） |
| Popover repro chromium / firefox / webkit | **failure：仅 T6 P3 一项**（12 passed，7 skipped by design，1 failed） |

作者的 38 项 Popover 回归在五个引擎上全部通过；T6 探针 P1/P2/P4 全部通过；唯一失败为 T6 P3（见 T6-F1）。

本地（cloud sandbox，Chromium 1243，Node 22）：Vitest **435/435**，oxlint 0 问题，`vite build` 通过；Popover repro chromium + mobile-chromium 15 passed / 15 skipped。

## 3. T6 独立审核

### 审核方法
逐行阅读 #110 的 `anchorTracking.ts`、`popoverPosition.ts`、`DictionaryPanel.tsx`、`ListeningWorkspace.tsx` 变更，#109 的 config/workflow/spec，#112 的 audit spec 与报告；另写独立探针 `e2e/repro/t6-review.repro.spec.ts`，在 CI 五引擎上运行：

| 探针 | 内容 | chromium | firefox | webkit | m-chromium | m-webkit |
|---|---|---|---|---|---|---|
| P1 | 5 次开关后 window/document/visualViewport 上的 scroll/scrollend/resize/wheel/touchmove/keydown/pointerdown 监听全部移除 | pass | pass | pass | pass | pass |
| P2a | 移除 `onscrollend` 后：小滚动不关闭；滚出视野后关闭并把焦点还给词 | pass | pass | pass | skip（桌面输入） | skip |
| P2b | 移除 `onscrollend` 后：auto-follow 平滑滚动、词仍可见时不关闭 | pass | pass | pass | skip | skip |
| P3 | 同一滚动手势内词滚出再滚回：Popover 重现且焦点仍在 Popover 内 | **fail** | **fail** | **fail**（见下） | skip | skip |
| P4 | 打开并稳定后 1.5s 内 0 次 DOM 变更、0 次滚动（无渲染/reveal 循环） | pass | pass | pass | pass | pass |

### 重点项结论

| 重点 | 结论 |
|---|---|
| Scrollend fallback | 特性检测 `'onscrollend' in window`；不支持时 150ms 静止判定，支持时 400ms 安全网。多容器用 Set 追踪；viewport 的 window/document/root 统一为一个 key。P2 验证无 scrollend 路径。Safari 26.2 起原生支持 scrollend，更早版本走 fallback，两条路径都需真机确认。 |
| 事件监听清理 | 所有 add 都有对称 remove（含 capture 标志），rAF / timer / ResizeObserver / MutationObserver 均在 cleanup 中释放。P1 五引擎通过。 |
| 焦点 | 打开聚焦 Close（`preventScroll`），关闭还给词（`preventScroll`），Esc 正常。**T6-F1**：短暂隐藏会丢焦点。 |
| Auto-follow | 桌面：词可见时不关闭（作者测试 + P2b）。移动 Sheet 打开时暂停，关闭不跳动，下一句恢复。实现只影响 `scrollIntoView` 分支，未改动播放、进度保存逻辑。 |
| visualViewport | 定位使用 visualViewport 偏移并夹紧；Sheet 贴可视区底部并加 safe-area margin；监听 vv resize/scroll。仅 Playwright 与 jsdom 覆盖，真实软键盘/工具栏/捏合需真机。 |
| 移动端 Sheet | reveal 只滚动词所在容器的最小距离，已可见不滚动，用户滚动后不再自动滚动，过小视口在 Sheet 内显示原句。 |
| 滚动性能 | scroll 监听 passive，更新合并到每帧一次；`samePosition` 避免无变化的 setState；P4 证明无空闲循环。`isAnchorVisible` 每帧对祖先做 `getComputedStyle`，层级浅，可接受。 |
| 学习进度持久化 | #110 未改动进度保存、SRS、Study Bank 写入路径；Frontend regression 435/435 与 Browser E2E gate 全绿。 |
| 账号隔离 | 无后端改动；Backend and tenant isolation 全绿。 |

### 审核发现

| ID | 级别 | PR | 描述 | 处理建议 |
|---|---|---|---|---|
| T6-F1 | **Low** | #110 | 词在一次滚动手势中滚出又滚回时，Popover 以 `visibility:hidden` 隐藏，Chromium/Firefox 会把焦点移到 `<body>`，Popover 重现后焦点不再在其内。WebKit 在手势反转时即触发 scrollend 并关闭 Popover（焦点正确还给词）。Esc 仍有效，正常关闭路径不受影响。主要影响键盘/读屏用户的少见路径。 | 不阻塞合并。建议 #110 或后续小 PR：重现时若焦点在 body 且隐藏前在 Popover 内，`closeRef.focus({preventScroll:true})`。修复后 P3 应转绿（WebKit 需调整为“关闭则焦点在词”两种结果均可）。 |
| T6-F2 | Low | #109/#112 | 本地运行矩阵/审计会向“disposable” app 的 `backend/storage` 写入合成课程；防护只能检查端口和 loopback，无法识别存储目录，“必须用新 clone”仅为文档约束。CI 不受影响。 | 不阻塞。在 Mac 上运行必须用全新 clone（真机指南已写明）。后续可加存储目录环境变量或启动前检查 storage 为空。 |
| T6-N1 | 信息 | #109 | #109 合入后，在 T7 修复 F1 之前，main 上 `Browser matrix (mobile-webkit)` 与 summary 会一直为红（non-required，不阻塞合并，但会造成噪声）。 | 建议 T7 与 #109/#112 同批合并，或 T7 先于/紧随 #109。 |

无新的 High / Medium 问题。

## 4. Ready Gate（当前）

| PR | IMPLEMENTED | TESTED | REVIEWED | REAL-MAC VERIFIED | Gate |
|---|---|---|---|---|---|
| #111 | yes | n/a（文档） | yes（内容与证据一致，未发现夸大标记） | n/a | **READY for docs merge**（需 Owner 批准） |
| #109 | yes | 五项目 CI（mobile-webkit 红 = 已知 F1） | yes | n/a | READY，等待 T7 决定合并批次 |
| #112 | yes | 五项目 CI，report-only | yes | n/a | READY，在 #109 之后合并 |
| #110 | yes | 五引擎 38/38 + T6 探针 P1/P2/P4 | yes（T6-F1 Low） | **no** | 等待真机验收（`T6-REAL-DEVICE-ACCEPTANCE.md`） |
| T7 | — | — | — | — | 未提供 |

所有 PR 保持 Draft，未合并任何 PR。

## 5. 建议合并顺序（需 Owner 逐个批准）

1. **#111**（独立文档，可随时）
2. **#110**（真机验收通过后；与其余 PR 无文件重叠）
3. **#109** → 4. **#112**（#112 包含 #109 的同一提交，先合 #109 后 #112 只带入自己的 2 个提交，不会重复）
5. **T7**（与 3/4 同批或紧随；F4 与 #110 联合验收）

每次 main 变化后：重新确认各 PR 的精确 HEAD，重建组合候选并重跑 5 项 required + 矩阵 + Popover 回归。

## 6. 真机验收

见 [T6-REAL-DEVICE-ACCEPTANCE.md](T6-REAL-DEVICE-ACCEPTANCE.md)：全新 clone、`git checkout --detach 5616d97`、Vite harness 局域网访问，Mac Safari 8 项 + iPhone Safari 10 项。只有真机证据才能标记 REAL-MAC / REAL-IOS VERIFIED。

## 7. 边界

未修改 #106、Phase 9、Ruleset、部署配置、生产资源或真实学习数据。新增检查（T6 探针）在已存在的 non-required Popover repro workflow 中运行，不是 required。
