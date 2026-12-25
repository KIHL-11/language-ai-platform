# 12 — Cross-Agent Reconciliation Matrix（Codex 设计 × Claude 独立审核）

- 日期：2026-12-14。
- **对照依据只使用已推送的文件**：
  - Codex：`codex/v2-master-design` @ `5718554`（Draft #116），即 `docs/v2/{README,ARCHITECTURE,AUDIT,UI,DELIVERY,EVIDENCE}.md`、`OPEN-PRS.tsv`、`BASELINE-FILES.txt`、`requirements/V2.0-ORIGINAL-REQUIREMENTS.md`。
  - Claude：`claude/v2-independent-review`（Draft #117）的 `docs/v2-review/01–11`。
- Codex 的临时工作区不可访问，也没有被假设可以访问。

## 0. 已报告但未在推送文件中找到的成果

Codex 在协调线程中报告已完成以下成果。在 `5718554` 的 31 个变更路径中，按文件名检索 `gateway|learning|engine|prototype|cost|debt`，**零命中**；`docs/v2/` 也没有对应文档：

| Codex 报告的成果 | 推送文件中的实际情况 | 处理 |
|---|---|---|
| AI Gateway | 只有 ARCHITECTURE 中的“Ports → 模型适配器”一行 | **UNVERIFIED（未推送）**。Claude **不重复开发**；03 号 A-3 的结论（`llm_client` 单例、硬编码模型）作为它推送后的对照项 |
| Learning Engine | 只有 DELIVERY V2-13 的一行描述 | 同上；对照 05 号的 SRS 单维度（M 项） |
| Interactive UI Prototype | UI.md 为文字方案（39 行），没有原型文件 | 同上 |
| 54 项技术债 | DELIVERY 为 16 个任务（V2-01…V2-16） | 同上，数量差异待 Codex 推送后核对 |
| Cost Model | ARCHITECTURE 中“免费定义”一段 | 同上；对照 07 号和 08 号的零费用清单 |
| Database Architecture / PostgreSQL Validation | ADR-02、V2-03；EVIDENCE 记录“未配置测试 PostgreSQL” | PG 验证**未在推送证据中出现**，结论待实测 |

**规则**：上表各项在 Codex 推送文件之前一律记为 UNVERIFIED，不计入完成度，也不由 Claude 重做。

## 1. 逐项对照

图例：
- **一致**：可以直接合并采纳。
- **互补**：两边内容可以叠加。
- **冲突**：需要 Owner 或 ChatGPT 裁决。

| # | 议题 | Codex（推送文件） | Claude（独立审核） | 关系 | 需要核验的证据 | 建议选择 |
|---|---|---|---|---|---|---|
| R1 | 单体还是拆分 | ADR-01：一个应用单元，有容量证据才拆 worker | 10 号：保持单进程，但把依赖拆成 CORE / LOCAL AI / PROVIDERS 三个可选安装组；只有 3 处顶层 import 阻碍 core-only 启动；core 空载 114 MB | 互补 | aarch64 上复测 10 号数据；加载模型权重后的 RSS | 采纳两者：单体加依赖分组 |
| R2 | Phase 8 B1–B5（#81–#85） | V2-03：按 #81→…→#85 顺序对齐 main、列出净差 | 11 号：B 系列已**冻结**，0010–0013 被迁移 runner 永久拒绝；与 main 相差 135 个提交，trial merge 有 3 到 7 个冲突文件；建议**按功能移植**（P-1…P-5），新迁移号 ≥0015，而不是整支对齐 | **冲突** | `docs/CLOUD-PHASE1-DB-RUNBOOK.md:96`、迁移 runner 的拒绝逻辑、trial merge 结果 | Claude 方案（移植，不合并旧分支）。理由：源码约束已证实，整支对齐会触碰被冻结的编号 |
| R3 | #106 发布模式 | ADR-06 和“交付制品”：继承 #106 的 commit / 架构 / hash 与激活回滚模式 | 09 号 SEC-07（Medium）：manifest 不覆盖 venv；manifest 在包内，**无来源证明**；root 单元执行 `current`；新 release 在切换前以 root 运行；回滚不再校验。给出 F1–F5 | **冲突（安全）** | `build-release.sh:62`、`lap-activate:30-42,67`、workflow 中没有 attestation | 继承前必须先完成 F1–F5。安全项不可协商 |
| R4 | 海外免费 | OCI Always Free 候选，资格、回收和账单待核验 | 07 号：Oracle A1 按保守规格 2 OCPU / 12 GB 设计，列出 7 项准入清单；Render 已 VERIFIED，但不适合作为持久云版（文件系统临时，PG 30 天到期） | 一致 | Oracle 官方额度口径（1,500 与 3,000 的差异）；账户资格 | 07 号 profile，账户事实保持 UNVERIFIED |
| R5 | 大陆免费 | 已有或赞助的大陆主机；不合格时提供合成静态 demo | 08 号：CN-LOCAL 可交付；CN-STATIC 以**离线包**形态可交付（无需备案），公网托管受 ICP 阻塞；CN-CLOUD 在 6 项准入条件满足前 BLOCKED | 互补 | 备案是否必须购买大陆资源（ChatGPT 读取的官方页面）；“赞助主机”是否存在 | 合并：Codex 的“赞助主机”作为 CN-CLOUD 第 1 条的一种满足方式 |
| R6 | 静态 demo 的实现 | “浏览器内临时练习”，不开放上传或写入 | 08 号：现有前端**全部依赖 `/api`**（约 71 处），没有 IndexedDB 或 speechSynthesis，所以需要**新增** `StaticDataProvider` 和浏览器端 SRS | 互补（Claude 补出了实际工作量） | `frontend/src/api` | 把它加入 DELIVERY，作为 V2-05 的子任务 |
| R7 | 资源与输入限制 | V2-04：硬限制、32 MiB / 15 分钟起调 | 04 号 SEC-01…04：`/api/transcribe`、`/api/extract-doc`、`/api/tts`、`/api/segment`、`/api/ipa` 在 cloud 模式下**目前没有限制**（有行号） | 互补 | `app.py:464,519,595` | Claude 的端点清单作为 V2-04 的验收用例 |
| R8 | 出站网络 | 远程下载默认关闭，私网隔离 | 04 号 SEC-06：#106 安全组出站为 0.0.0.0/0 | 互补 | #106 Terraform | 免费 profile 用主机防火墙限制出站 |
| R9 | AI 供应商 | V2-14：可选，另行授权 | 03 号 A-3：只支持 openai / openrouter，全局单例，默认模型硬编码；国内 API 需要 OpenAI 兼容 adapter（V2-R4） | 互补 | `services/ai/llm_client.py` | 等 Codex 推送 AI Gateway 后逐项对照 |
| R10 | 提示注入 | 未单列 | 04 号 SEC-09：已有工具白名单和 `extra=forbid`，缺少输出侧校验 | Claude 补充 | `ToolDispatcher.allowed_tools` | 纳入 V2-14 的验收 |
| R11 | 需求覆盖 | 冻结了原始 17 章需求 | 05 号：C=3 / P=10 / M=3 | 互补 | `requirements/V2.0-ORIGINAL-REQUIREMENTS.md` | 05 号的 M 项进入 DELIVERY 缺口 |
| R12 | 基线测试 | 706 passed / 356 skipped（3.12.14，无 PG）；前端 413/413 | 10 号：只装 lite 依赖时有 3 个失败（`test_sync_shadowing.py` 依赖 faster_whisper） | 一致（Claude 发现依赖分组后的新增要求） | — | 测试加 `local_ai` marker 和 `importorskip`，不删除测试 |
| R13 | 本地版 | 先保留 macOS；Linux / Windows 不随 macOS 自动通过 | 08 号：同一结论，另外指出离线预置权重、TTS 回退、LAN 必须带认证 | 一致 | `scripts/` | 合并 |
| R14 | 过度设计 | 未单列 | 04 号的过度设计表 | Claude 补充 | — | 交给 Owner 定优先级 |

## 2. 最终选择标准（适用于所有冲突项）

1. **只认推送文件**：没有推送的成果不参与选择。
2. **源码可证**：引用 `file:line`，或者给出可以复现的命令和输出。
3. **保守**：额度、费用、资格存在口径差异时，取最不利的值。
4. **安全不可协商**：SEC-07 的 F1–F5、`security_review` 不得记为 PASS、密钥只在后端。这些不能用工期交换。
5. **不删功能换取“免费”**：受限能力用 capabilities 报告。
6. **最小迁移风险**：不重用冻结编号，不对旧分支做整支合并。

## 3. 需要裁决的冲突

- **R2**（B 系列移植还是对齐）：Owner 或 ChatGPT 裁决。
- **R3**（#106 是否先修 SEC-07 再被继承）：建议在 #106 的 Codex review 范围中加入 SEC-07。
- 其余项属于一致或互补，可以在 Codex 恢复后按本表合并进 DELIVERY。

## 4. Phase IV 复查（2026-12-15）

**核验对象**
- #116 head 仍为 `57185541dfe8133e36ecb0c827b5c3ad1d37db59`，changed_files=9，最后更新时间 2026-12-13T14:12:17Z。
- 63 个 `codex/*` 远程分支中，最新的提交就是 `5718554`（2026-12-13）。其次是 `1ad910c`（2026-11-09），早于 V2 工作。

**结论**：Codex **没有推送**后续成果。§0 中的 8 项（AI Gateway、Database Architecture、PostgreSQL Validation、China/Global Free Deployment、Learning Engine、54 项技术债、Cost Model、Interactive UI Prototype）保持 **WAITING-EXTERNAL-INPUT**。Claude 没有重写其中任何一项，只在 15 号中预留了挂靠的 ID：V2-14、V2-13、V2-R7、V2-08、V2-07、V2-15。

**R2 和 R3 的裁决**（Owner，Phase IV）：
- R2 → ADR-R-01：按功能移植，不使用 BYPASSRLS。
- R3 → ADR-R-02：保留 #106，以 SEC-07 的 F1–F8 作为 Release Activation 的阻塞项。
- 两个冲突都已关闭。Codex 的 DELIVERY V2-03 和 ARCHITECTURE“交付制品”一段需要按这两条 ADR 修订，等 Codex 恢复后处理，Claude 不修改 Codex 的分支。

**绑定**：本矩阵的全部结论只针对 #116 @ `5718554` 和 main @ `1fcaac9`。任何一方的 HEAD 变化后，都需要重新执行本矩阵。
