# Wave 2 检查点

## 0. 起点（2026-12-16）

- main `69f5fd48cb995aa35c1bfcc8c5ef20787d9e0232`：#120 的 merge commit，parents 为 `af43595` 和 `46f005f`，与审核绑定的 HEAD 一致，签名已验证。
- main 合并后 CI 16/16 success，包括五项 required、五个浏览器项目、Backend core-only 和 PostgreSQL 0009/0014。

## 1. 分工与写入范围

| Lane | 分支 / PR | 写入范围 | 状态 |
|---|---|---|---|
| A：SEC-07 F1–F8 | `claude/phase9-deployment-engineering`（#106，Draft） | `deploy/`、#106 的 workflow 和文档 | 实施中 |
| A2：V2-R1 第 7 步 | 同一分支，在 Lane A 推送之后**串行**进行 | 双架构 lockfile、CORE 部署 profile、`requirements-*.txt` 的 paths 过滤 | 等待 Lane A |
| B：V2-05 / C7 | 新分支 `claude/v2-05-capabilities`（新 Draft PR） | `backend/`（capabilities、503 映射、`/api/assess` 泄漏） | 实施中 |
| C：Frontend Reliability | 只读；#110 和 #113 不写入 | — | 核查中 |
| D：Codex 成果恢复 | 只读 | — | 见下 |

Lane A 和 A2 串行，因为两者都会改动 `deploy-validate.yml` 和 `build-release.sh`。

## 2. Lane D 核查结果

- 所有 63 个 `codex/*` 分支中，最新的提交仍是 `codex/v2-master-design` 2026-12-13 15:12（+0100）。
- #116 的 HEAD 仍为 `57185541dfe8133e36ecb0c827b5c3ad1d37db59`，changed_files=9。
- 8 项未推送的成果**没有恢复**，状态为 WAITING-EXTERNAL-INPUT。不重复生成，也不覆盖。

## 3. 不变的约束

不合并、不发布正式 Release、不执行 AWS apply、不创建付费资源、不修改 Ruleset、不执行真实数据库迁移、不操作真实学习数据。所有 PR 保持 Draft。

## 4. Owner 停止了 Lane A、B、C（2026-12-16）

| Lane | 停止时的状态 |
|---|---|
| A | 只完成了第 0 步：签名的 `--no-ff` merge `32a7e20`（parents `173c8c6`、`69f5fd4`，verified），**已推送到 #106**，#106 仍为 Draft。F1–F8 一项都没有实施，也没有新的 CI 结论。worktree `wt-a2w` 干净 |
| A2 | 没有开始 |
| B | 分支 `claude/v2-05-capabilities` **没有推送**，也没有开 PR。worktree `wt-b3` 中有未提交、未审核的进行中改动：`app.py`、`embedder.py`、`retriever.py`、新的 `runtime/capabilities.py` 和测试。保留在本地，没有提交 |
| C | 只读核查进行到一半，没有产出报告；没有写入 #110 或 #113 |

在 Owner 给出新的指示之前，不重新启动任何 Lane。

## 5. Lane C 完成（只读核查；报告见 `LANE-C-W2-FRONTEND.md`）

- **main `69f5fd4` 前端基线**：本地 Node 22.23.5 下 Vitest 414/414（56 个文件），oxlint 通过，build 通过；CI（Node 24）为 414/414，五个浏览器项目各 11 passed / 1 设计性跳过。
- **#110 @ `22421d3`**：落后 main 44 个提交，与 main 本地合并无冲突（scratch merge 的 tree 为 `e6df5ef`，没有推送）。合并后 Vitest 436/436，Chromium 项目通过；firefox 和 webkit 引擎本地未安装，没有运行。
- **真机验收**：Mac Safari M1–M8、iPhone Safari I1–I10、软键盘和 T7-R1 一共 20 项，全部 **NOT VERIFIED**，没有任何证据目录。Playwright WebKit 不能代替。
- **在 main 上复现**：Speaking overflow 不再复现（#114 已修复）；Dictionary popover 和 scrollend/clamp 的 R1–R4 仍然复现，修复只存在于 #110。
- **#113**：保持 DO NOT MERGE。T6 审核没有 High 或 Medium 问题；T6-F1 已在 #110 修复，T6-F2（本地运行浏览器矩阵会写入 `backend/storage`）仍未修复，属于低优先级。
- **需要 Owner 决定**：是否授权把 #110 更新到 main，然后在新 HEAD 上做真机验收。

## 6. #110 已更新到 main（Owner 授权，2026-12-16）

- 新 HEAD `89311653b2ac88212ccfebee60ed27a54b41108b`：签名的 `--no-ff` merge（parents `22421d3`、`69f5fd4`，verified），tree `e6df5ef1c4345f888208a2370ed8472be1e010aa`，与 Lane C 本地测试过的 scratch merge 完全相同。#110 仍为 Draft。
- CI 24/24 success，没有重跑：
  - 五项 required；
  - 五个浏览器项目；
  - Backend core-only（head 和 merge）；
  - Popover repro 五个引擎：chromium、firefox、mobile-chromium、mobile-webkit、webkit。
- **真机验收应以 `8931165` 为准**。#113 上的指南固定在 `22421d3`，HEAD 已经改变，旧 SHA 上的证据不再有效。20 项真机验收仍为 NOT VERIFIED，等 Owner 在真实设备上执行。

## 7. Owner 再次停止 Lane A（2026-12-16）

- #106 HEAD 为 `446087ceb7a53ab18a90d70fab20040e480968b7`，提交信息为 “SEC-07 F1-F8: T0 trust anchor, attested releases, structured unpack, full manifest”，签名 verified，已推送。相对 `32a7e20`：24 个文件，+2318/−118。**这些改动尚未经过审核**，Lane A 停止前没有提交最终报告。
- CI 在停止时的状态：
  - 五项 required、五个浏览器项目、Backend core-only、Terraform/Checkov、Release build + attest（x86_64 和 aarch64）、“Release trust unit + mutation tests (SEC-07)”：success。
  - **“Lockfiles are current”：failure**。预计是合并 main 之后 `# via` 注释漂移，属于 A2 的范围，尚未核实。
  - “Release + deployment”（x86_64 和 aarch64）：仍在运行。
- worktree `wt-a2w` 中 `deploy/host/bin/lap-verify-release` 有一处未提交的改动，保留在本地，没有提交。
- A2 没有开始。SEC-07 仍然 OPEN。

## 8. Lane B：Draft PR #122（V2-05 / C7）

- BASE `69f5fd4`，HEAD `fff61d8a34e3d50984cc3dfed91021cba8b925d0`，TREE `6e0f48b2d55488c63ab5bcbe066e5e513cdc7a40`。提交 `a19cad6` 和 `fff61d8` 均签名 verified；分支落后 main 0 个提交，改动 9 个文件，全部在 `backend/`。
- 修复前在干净的 main 上复现：
  - sentence-transformers 缺失时返回 500；
  - Azure SDK 缺失时返回 500；
  - `/api/assess` 在 500 中泄漏路径和异常文本，在 400 中回显 ffmpeg stderr；
  - `/api/capabilities` 返回 404；
  - URL 路由缺少 ffmpeg 时返回 400；
  - Windows 风格的 ffmpeg 缺失返回 500。
- 作者报告的变异测试：18 个，在两个 venv 中共 36/36 被杀死。
- 测试：全量 1270/0/9/0；core 1254/0/9/0/16（PATH 中去掉 ffmpeg 后结果相同）。
- CI 21/21 success，包括五项 required、五个浏览器项目、core-only，以及 x86_64 和 aarch64 的 acceptance。
- 与 spec 14 C7 的偏差：增加了 `not_configured`，只用于 Azure；已在 PR 中说明。
- 后续工作：前端读取 capabilities；URL 路由在通用 400 中仍会返回 `str(ex)`。
- 状态：独立复审进行中，绑定 `fff61d8`。

### #122 独立复审结果

- 结论 **APPROVE-WITH-NITS**，绑定 `fff61d8a34e3d50984cc3dfed91021cba8b925d0`（tree `6e0f48b`）。BLOCKER 0、MAJOR 0。MINOR 2 个，均为本 PR 之前就存在的问题：Azure 取消时 `error_details` 会在 200 中回显；URL 路由在 400 中返回 `str(ex)`。两者都只在 personal 模式下可达。另有 NIT 4 个。报告见 `reviews/REVIEW-122-fff61d8.md`。
- 复审员自己的变异测试：24 个中杀死 23 个。存活的 M16 近似等价（只是把 503 换成 429），属于 #120 的测试范围。
- 复审员本地复现：全量 1270/0/9/0；core 1254/0/9/0/16；去掉 ffmpeg 后 core 结果相同；两个 audit 均通过。
- #122 保持 Draft。合并需要 Codex 复审和 Owner 授权。

## Lane A (#106 / SEC-07) — 实现完成，待独立复审（2026-12-17）

- BASE main `69f5fd4`；合并提交 `32a7e20`；HEAD `d9ad2c4c4e30283c71658434a5acb87664fcdafd`，TREE `0f9fe761c857476fe594316a2c65c6305820b526`。
- `32a7e20..d9ad2c4` 共 10 个提交，GitHub `verification.verified=true` 全部为真（协调者已复核）。
- CI @d9ad2c4：25/26 success；5 个必需检查、5 个浏览器项目、Release build + attest 与 Release + deployment（x86_64、aarch64）、SEC-07 trust unit + mutation 全部 success。
- 唯一 FAILURE：Lockfiles are current —— 作者称仅为 main 拆分 requirements 后的 `# via` 注释漂移，无 pin/hash 变化；属 A2 范围，待复审员从日志确认。
- 作者证据：test_verify_release 41 OK；mutation-sec07 25/25 killed；reproduce-sec07 REPRODUCED/FIXED；VM 变异（无校验、无回滚复验、root preflight）两架构均被检出。
- 修复的真实缺陷：RELEASE.json/release_index 未绑定到已验证记录（可提升 release_index 绕过降级门）；bundle 后缀 `.tar.gz` 被 gh 拒绝导致 install 全失败（35dfd05）；t0-bootstrap 现拒绝 harness 变体与非正式策略。
- Ruleset（只读）：仅 `main-protection-phase1`；无 tag ruleset、无 workflow 路径保护 —— 任何有写权限者可推 `v*` tag 指向修改过的 release-build.yml。建议新增 `v*` tag ruleset 与 workflow/deploy 必需审查；修改 Ruleset 需 Owner 决定。
- NOT VERIFIED：正式策略正向路径（main 或 `v*` 运行）；真实主机/AWS 部署；离线验证仅在 CI VM `unshare -n` 下证明。
- SEC-07 保持 OPEN；独立复审进行中（绑定 d9ad2c4）。之后在同一分支启动 Lane A2。

## #106 独立复审结果 @d9ad2c4 — REQUEST-CHANGES（2026-12-17）

- 报告：`reviews/REVIEW-106-d9ad2c4.md`。不代替 Codex 复审；原生 `security_review` 仍为 null。
- 结论：F1–F5、F7、F8 PASS；F6 与补充项 3 PARTIAL（F-1）；补充项 8 的宿主状态 PARTIAL（m-2）；DEP-01/02/03 保留。32a7e20 合并干净。
- **F-1 MAJOR**：`lap-verify-release` `_resolve`（:280-303）把绝对链接当作叶子后，外层 `..` 在虚拟栈上回退，导致 `deploy/escape -> ../venv/l/../../../etc` 被判为在根内，实际指向 `/etc`；`safe_unpack` 与 `verify_tree` 都接受。协调者已按代码人工复核确认。需有效签名才能利用，属纵深防御缺口，但违反规范。
- **R-1 MAJOR（仓库设置，Owner 决定）**：main 规则 0 审批、无 code-owner；无 tag ruleset；`.github/workflows/`、`deploy/host/` 无保护；SEC-07 与 Release + deployment 不是必需检查。"只从 main 发布"不足：任何写权限者可自合并到 main 获得正式信任的证明。
- MINOR：m-1 15 个真实测试缺口（复审员 48 个变异 27 杀死，6 个等价/冗余）；m-2 测试模式下验证的记录在关闭测试模式后仍可激活；m-3 `--upgrade-tools` 无降级门；m-4 unit lint 未限制 `OnFailure=`/`AmbientCapabilities=` 等；m-5 bootstrap 用发布自带验证器检查策略。NIT 2 个。
- 计数复现：41 OK；25/25；REPRODUCED/FIXED；CI Release + deployment 两架构 124/0。Lockfiles 失败确认仅 76 行 `# via` 注释，无 pin/hash 变化。
- 下一步：Lane A 修复 F-1（两跳单元测试 + VM 恶意包）、m-2、m-3、补测试；R-1 由 Owner 决定。SEC-07 保持 OPEN。

## #106 修复与增量复审 @448c8b9 — APPROVE-WITH-NITS（代码）（2026-12-17）

- 修复提交 `448c8b9e9857790e4e496bdb6fe52a0fcdf01b77`（TREE `6cc4720a1df47dbffff23ed265b4cb47a0a67b5a`，父 d9ad2c4），签名 verified（协调者复核）。CI 25/26，Release + deployment 两架构 135/0；唯一失败 Lockfiles（仅 `# via` 注释，A2）。
- 测试：test_verify_release 64 OK；mutation-sec07 61/61；复审员原 48 变异 46 杀（R29/R37 等价），新 20 变异 17 杀（N5/N7/N20 为冗余检查的测试缺口）。
- F-1 RESOLVED（`_resolve` 传出绝对链接标记 + `realpath_escapes` 磁盘兜底）；m-2、m-3 RESOLVED；m-1 基本解决；m-4、N-1、N-2 PARTIAL（已声明延期）；m-5、硬链接、R-1 仍 OPEN。
- **D-1 MINOR（可用性，fail-closed）**：记录绑定 policy.json 的确切字节，任何策略字节变化使全部记录失效，回滚停止服务（exit 3），且"重新验证"无法执行（install 拒绝已存在目录）。需在任何策略变更前修复（语义绑定 / `--upgrade-tools` 重签记录 / `reverify` 命令）。
- D-2 NOTE：CI 中 HARNESS ONLY 的记录伪造不掩盖真实检查，但掩盖了 D-1。D-3 NOTE：realpath 检查无 TOCTOU。D-4 NIT。
- R-1（tag ruleset、workflow/deploy 必需审查、SEC-07 作业设为必需）仍需 Owner 决定，阻塞任何真实激活。
- 报告：`reviews/REVIEW-106-delta-448c8b9.md`。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN。
- 下一步：Lane A 修复 D-1 并补 N5/N7/N20 测试 → 增量复审 → Lane A2。

## #106 D-1 修复与增量复审 @38c440c — APPROVE-WITH-NITS（代码）（2026-12-17）

- 修复提交 `38c440c8b72b0cc87fbcfd0f5d6ebb20d7fa4e7c`（TREE `02b69227315b692077386e6617898c2998dcd64f`，父 448c8b9），签名 verified（协调者复核）。CI 25/26，Release + deployment 两架构 144/0；Lockfiles 为 A2 预期失败。
- 测试：73 OK；mutation-sec07 74/74；复审员 run.py 46/48（2 等价）、run2.py 20/20、新 run3.py 5/10。
- D-1 RESOLVED（`reverify` / `restamp`，均 fail-closed，不能洗白测试记录或降级）；N5/N7/N20 RESOLVED。
- 新：N-a MINOR —— 策略替换与 `.next` 移动之间崩溃时回到 D-1 状态，恢复步骤未文档化；残留 `.json.next` 使 production-lint 报误导性错误；移动循环非整体原子。N-b NIT —— VM 上 previous == current。N-c MINOR —— 测试缺口 P1（restamp 保持 test_mode）、P3、P9；P4/P5 NIT。
- R-1 仍需 Owner 决定；延期项不变。报告：`reviews/REVIEW-106-delta-38c440c.md`。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN。
- 下一步：Lane A 补 N-a/N-c，随后在同一分支开始 Lane A2，二者完成后一次增量复审。

## #106 第三轮修复 @a605cbf（2026-12-17）— 待增量复审

- 提交 `a33c5ad`、`302f608`、`a605cbfeada1e4c786020daa7c7651fbe5379dfa`（TREE `1a638fbceca41a1b3ece56aeec7a1a5a0ea3aa78`），均 verified（协调者复核）。CI 25/26；Release + deployment 两架构 150/0；Lockfiles 为 A2 预期失败。
- N-a：新增 `commit-restamp` / `lap-install-host --finish-restamp`（幂等，只移动在已安装策略下通过完整检查的 `.next`），README 崩溃恢复步骤；production-lint 报告残留文件。N-c：P1/P3/P4/P5/P9 测试。N-b：VM 上 previous 为不同版本（`-older`）。
- 测试：78 OK（3.11/3.12/3.13）；mutation-sec07 84/84；复审员 run.py 46/48、run2.py 20/20、run3.py 9/10（P4 因锚点改变不适用，改锚后被杀）。
- 未验证：正式 main/`v*` 路径；真实断电崩溃。
- Lane A2 已在同一分支启动（基于 a605cbf）。完成后对 `38c440c..A2 HEAD` 做一次增量复审。

## Lane A2 (V2-R1 Step 7) @c9e824a（2026-12-17）— 待增量复审

- 提交 `27f9717`、`c9e824ab7381841d3605fc3662e2b378b523e557`（TREE `e38dea4fd7e0304f4a8f1e377dd2de4d722c25ad`，基于 a605cbf），均 verified（协调者复核）。CI 30/30 success，含 Lockfiles are current。
- FULL lockfile 仅注释变化（协调者核对 x86_64：非注释改动 0 行）；默认 FULL 运行时内容不变（仅新增 profile 元数据与 CORE lock 副本）。
- 新增 CORE 配置：`LAP_PROFILE=core`，双架构 CORE lock 为 FULL lock 子集（30/85 包，627 哈希一致），同一签名者证明。
- 生产 CORE venv 构建方式（待 Owner 与独立复审）：无 pip venv + 外部工具 venv 中 `pip --require-hashes --no-deps --no-compile`，`compileall checked-hash` 保留字节码，解释器为符号链接；实测 158/147 MiB（磁盘），含 pip 为 173/163。不等同于 A4 测量的自动结论。
- paths 过滤：deploy-validate 覆盖 `backend/requirements*.txt` 与审计脚本；core-runtime-acceptance.yml 仍有缺口（未改）。
- 测试：CORE 套件 1199/0/9/16（双架构），FULL 1215/9；validate-core-release 14/14；validate-deployment（FULL）150/150。
- 风险：eng-to-ipa 为 sdist，构建后端未哈希锁定；uv 0.13.17 冷缓存构建 FULL 可能失败（未验证）。CORE 未在 systemd/Caddy/PG 下运行。
- 增量复审（38c440c..c9e824a，含第三轮 SEC-07 与 A2）进行中。

## 增量复审 38c440c..c9e824a — 被 Owner 停止（2026-12-17）

- 绑定 c9e824a 的合并增量复审（第三轮 SEC-07 + Lane A2）在完成前被 Owner 手动停止，未产出结论。
- 因此第三轮修复（a605cbf）与 Lane A2（c9e824a）均为**未复审**状态。按规则，未经 Owner 明确要求不重新启动该复审。
- #106 保持 Draft，HEAD c9e824a，CI 30/30。SEC-07 保持 OPEN。

## 增量复审 38c440c..c9e824a（重启）— APPROVE-WITH-NITS（2026-12-17）

- 按 Owner 要求重启，从零开始。报告：`reviews/REVIEW-106-delta-c9e824a.md`。0 BLOCKER / 0 MAJOR。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN；R-1 仍阻塞任何真实激活。
- SEC-07 第三轮：N-a、N-b、N-c、D-2 全部 RESOLVED；12 个伪造 `.next` 探针中，错误 id、较旧 release_index、生产环境下的 test_mode、`..` 名称、非对象 JSON 均被拒，策略不符的被当作过期移除。新增 N-a2 MINOR（发布目录已删的 `.next` 阻塞 `--finish-restamp`，错误不指明文件）与 N-a1/N-a3/N-a4 NIT。
- Lane A2：FULL lock 仅注释变化（85 包 / 2042 哈希）；CORE 为子集（30/85，627 哈希）；验证器、bootstrap 与信任策略未改；每个 tarball 证明主体不同，记录绑定 tarball 摘要，CORE/FULL 不能互换。
  - A2-2 MINOR：签名工作流未锁定 uv（日志 "Falling back to latest"），签名作业恢复 uv 缓存；构建隔离中的 setuptools 未哈希校验（FULL 已有、两种配置都受影响）。应在首个正式发布前修复。
  - A2-3 NIT（文档两处不准确）；A2-1/A2-4/A2-5/A2-6 NOTE（主机无法锁定期望配置；CORE 未在 systemd/Caddy/PG 下运行，生产前应补；core-runtime-acceptance.yml paths 缺口）。
- 计数：78 OK；84/84；run.py 46/48、run2.py 20/20、run3.py 10/10；新变异 11/18（存活为测试缺口或等价）；lockfile 工具 8 OK；CI 30/30；VM 150/0 双架构；CORE 1199/0/9/16，FULL 1215/9。
- 待 Owner：生产 CORE 构建方式审核；R-1；是否进行下一轮修复（锁定 uv 并禁用缓存、setuptools 构建隔离、N-a1/N-a2 测试、CORE systemd 运行）。

## #106 修复轮 @59056b9（2026-12-17）— 待增量复审

- Owner 批准后启动。提交 `d88e6ec`、`067267c`、`02e4b5d`、`bb96c11`、`59056b993ab1c53249a5d4e610124ce2a11edb6e`（TREE `7b8dad4b65ecf68eda64c59f0ea1a3610bce890a`），均 verified（协调者复核）。CI 34/34 success。
- A2-2：uv 固定 0.13.17 且签名作业不用缓存（协调者已核对工作流）；pip 26.3.1 / setuptools 84.2.1 哈希锁定（新 `build-tools.lock.txt`）；eng-to-ipa 无构建隔离、哈希校验地构建一次，4 次构建得到同一 wheel；安装环境密封。运行时 FULL/CORE lock 未变（协调者已核对 diff 只新增两个 build-tools 文件）。冷缓存失败根因：`--copies` venv 下 uv 用 base python 3.13 构建 sdist。
- N-a1..N-a4：先检查全部再移动；错误指明文件；孤立 `.next` 审计 RESTAMP_ORPHANED 后移除，绝不移入；拒绝符号链接与目录残留；清理错误入审计。
- A2-4：CORE 在 systemd + Caddy + PG 下 150/0（双架构），健康检查在已验证的 root 所有目录运行。A2-6：core-runtime-acceptance paths 已补。A2-3：文档修正，仍标注待审核、不等同 A4。
- 计数：86 OK；mutation-sec07 94/94；lockfile 工具 11 OK；复审员 run.py 46/48、run2 20/20、run3 10/10、run4 重定位 + 新增 24/24。
- 残余：uv 下载只锁版本未锁校验和；ensurepip 的 pip 24.0 仍用于引导工具 venv。A2-1、R-1 延期（Owner）。
- 增量复审 c9e824a..59056b9 进行中。

## 增量复审 c9e824a..59056b9 — APPROVE-WITH-NITS（2026-12-17）

- 报告：`reviews/REVIEW-106-delta-59056b9.md`。0 BLOCKER / 0 MAJOR。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN；R-1 仍阻塞真实激活。
- RESOLVED：N-a1..N-a4、A2-2、A2-3、A2-4、A2-6。A2-1 延期（Owner）。
- 复审员独立核对：build-tools 哈希与 PyPI 一致；本地以合并提交的 SOURCE_DATE_EPOCH 复现 eng-to-ipa wheel sha256（按提交可复现）；split 不改 pin/hash；CORE systemd 作业确实使用 CORE tarball（证明主体 0194ac16… / a22f8420…），SEC-07 负面用例全部针对 CORE 运行，150/0 双架构。
- 残余 MINOR：uv 二进制只锁版本，未校验 checksum。
- 新 NIT：N-a5 —— RESTAMP_ORPHANED 只保留 sha256，孤立记录不可恢复；若 releases 根目录存在但为空，`commit-restamp` 会删除所有暂存记录（含 current/previous）并以 0 退出。N-a6 —— 暂存记录按路径读三次、无 O_NONBLOCK（仅 root，可视为加固）。uv 版本检查只匹配 `*.yml` 与单引号写法。
- 计数：86 OK；94/94；11 OK；run.py 46/48、run2 20/20、run3 10/10、run5 24/24、run6 13/16（B1/B7 等价，B4 未测但代码正确）；CI 34/34；4 个 systemd 作业 150/0。
- 建议下一步：uv checksum 锁定；N-a5（隔离孤立记录，或绝不把 current/previous 判为孤立）；N-a6；B4 测试。

## #106 小修复轮 @7851545（2026-12-17）— 待增量复审

- Owner 批准。提交 `5effede`、`1f74ff8`、`7851545e17ec3791bdd5be60288f664b1fd58f13`（TREE `06134bb0dc3aea722421c510e8ebfccb3ea0b404`），均 verified（协调者复核）。CI 34/34。
- uv 校验和：每个 setup-uv 按架构锁定 sha256；协调者从官方 release `.sha256` 文件独立核对一致（x86_64 `aed32e5d…`，aarch64 `2eefc2d3…`）。新 `check-uv-pins.py`（8 测试）要求版本 + 校验和，支持 `.yml/.yaml` 与任意引号。
- N-a5：孤立记录隔离到 `<state>/quarantine/`（0700/0600）并审计，不再删除；current/previous 指向缺失或失效时拒绝；全部为孤立（含空根目录）时拒绝，不再以 0 退出；README 恢复步骤。
- N-a6：暂存记录单 fd 读取（O_NOFOLLOW|O_NONBLOCK），检查与写入同一字节；FIFO 测试。
- 计数：91 OK；103/103；lockfile 11 OK；uv-pins 8 OK；复审员脚本 46/48、20/20、10/10，重定位副本 22/24、15/16（存活声称等价）。
- 未验证：`check_owner=True` 分支的单元测试；setup-uv 拒绝错误 checksum 的负面 CI 运行。
- 增量复审 59056b9..7851545 进行中。

## 增量复审 59056b9..7851545 — APPROVE-WITH-NITS（2026-12-17）

- 报告：`reviews/REVIEW-106-delta-7851545.md`。0 BLOCKER / 0 MAJOR / 1 MINOR。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN；R-1 仍阻塞真实激活。
- RESOLVED：uv 校验和（setup-uv 固定 SHA 下下载后先校验、不符即失败；CI 日志确认实际下载而非工具缓存）；N-a5；N-a6；锁定检查 nit。复审员同意 A2/A13/B7 为等价变异。
- 新 U-1 MINOR：`check-uv-pins.py` 在矩阵某项缺少 `uv_sha256` 时仍通过，该项会无校验安装 uv（setup-uv 收到空 checksum 时静默跳过）。另有若干检查器盲点 NIT（当前均不存在）；`--production-lint` 未提示隔离目录中的文件（NIT）。
- 测试缺口：`check_owner=True` 分支（C1、C8 存活；复审员 ownerprobe.py 可杀 C1）；`*.yaml` 未测。
- 计数：91 OK；103/103；11 OK；8 OK；run/run2/run3 46/48、20/20、10/10；run5b/run6b 22/24、15/16；run8 10/14；CI 34/34；VM ×4 150/0。

## #106 U-1 修复轮 @b5c7e2c（2026-12-17）— 待增量复审

- Owner 批准。提交 `97fc34d`、`b1a6170`、`b5c7e2c6ff0bed2f564b59bfca5eff8c6109f551`（TREE `45755d9a34a2a06b6c054ae69aac3863aa5d8b2b`），均 verified（协调者复核）。CI 34/34；lockfile 未变。
- U-1：检查器要求每个矩阵项都设置非空且与架构匹配的校验和；发布工作流在 setup-uv 前加 `test -n` + 64 位十六进制校验；另修 owner 大小写、flow-mapping、composite action、run 步骤中安装 uv 等盲点。
- 测试：属主/权限（C1、C8）、隔离目录 0700（C9）、`.yaml`（U1）均有单元测试；`--production-lint` 提示隔离目录中的文件（不影响退出码）。
- 计数：94 OK；121/121；uv-pins 13 OK；lockfile 11 OK；复审员 run8b 14/14，uvprobe 5 个旧绕过均被拒。
- 增量复审 7851545..b5c7e2c 进行中。

## 增量复审 7851545..b5c7e2c — APPROVE-WITH-NITS（2026-12-17）

- 报告：`reviews/REVIEW-106-delta-b5c7e2c.md`。0 BLOCKER / 0 MAJOR / 0 MINOR。不代替 Codex 复审；原生 `security_review` 仍为 null；SEC-07 保持 OPEN；R-1 仍阻塞真实激活。
- RESOLVED：U-1（每个 include 项必须设置匹配架构的校验和；release-build 运行时守卫是签名构建的真正保护）；C1/C8/C9/U1 测试缺口（复审员 F1 证明模拟 fstat 的测试确实覆盖属主逻辑）；隔离目录 lint 提示；先前检查器 NIT。
- 新 NIT：U-3 检查器漏看矩阵轴（`arch: [..]` + 仅部分 include 时某组合为空校验和；release-build 守卫在运行时拦截）；U-4 若干仍能通过的 uv 安装写法（当前仓库均不存在）；U-5 两个 fail-closed 误报。
- 计数：94 OK；121/121；13 OK；11 OK；所有复审员脚本结果不变或全杀；新 14 变异 14/14；CI 34/34；VM ×4 150/0。
- 状态：#106 代码层面剩余仅 NIT；SEC-07 剩余工作为 Owner 决定（R-1、生产 CORE 构建方式、A2-1）与 Codex 复审，以及正式 main/`v*` 证明路径的首次验证。

## Lane A 暂停（Owner 决定，2026-12-19）

- #106 停在 HEAD `b5c7e2c6ff0bed2f564b59bfca5eff8c6109f551`，Draft，CI 34/34；最新独立复审 APPROVE-WITH-NITS（仅 NIT：U-3/U-4/U-5）。
- 不再启动修复或复审轮，直到 Owner 另行指示。
- 待 Owner / Codex：R-1 仓库规则；生产 CORE 构建方式；A2-1；Codex 复审；正式 main/`v*` 证明路径首次验证。SEC-07 保持 OPEN；原生 `security_review` 仍为 null。
- 其他 lane：#122 Draft（已复审，待 Codex 与 Owner）；#110 待真机验收（8931165）；Lane D 等待外部输入；A7/A9 待 Owner 裁定。
