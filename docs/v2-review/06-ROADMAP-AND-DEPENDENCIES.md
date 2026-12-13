# 06 — 独立实施路线与任务依赖

- 来源：#116 DELIVERY 中的 V2-01…V2-16，加上本审核 03/04/05 号发现的缺口。
- 编号规则：
  - 沿用 #116 的 `V2-xx`，避免重复任务 ID（#115 要求统一任务 ID）。
  - 本审核新增的任务用 `V2-R1…` 编号，并注明来源。
- 所有任务的初始状态都是 **PROPOSED**。开工前按 #115 记录 base SHA、分支、允许写入的范围和责任角色。
- 通用 Owner 审批边界（适用于全部任务，下文不再重复）：
  - 不得合并、部署，不得执行 AWS apply 或真实迁移；
  - 不得使用真实凭据，不得产生付费调用，不得发送真实邮件，不得改动真实学习数据，不得下载词典数据。
  - 以上每一项都需要单独授权。

## 1. 依赖图

```mermaid
flowchart LR
  subgraph W0["W0 保护主线（已在进行）"]
    V201["V2-01 Speaking 溢出 #114"]
    V202["V2-02 Popover #110"]
    V215["V2-15 协调基线 #115"]
    V212a["V2-12a #106 基线刷新+Codex 复核"]
  end
  subgraph W1["W1 地基（无产品行为变化）"]
    R1["V2-R1 依赖分层 core/ml/provider"]
    R2["V2-R2 Capabilities 端点"]
    R3["V2-R3 资源上限 SEC-01..04"]
    V203["V2-03 B1–B5 对齐 #81→#85"]
  end
  subgraph W2["W2 核心闭环"]
    V204["V2-04 媒体可靠性"]
    V205["V2-05 Profile 与契约测试"]
    V206["V2-06 身份/限流/日志"]
    V210["V2-10 备份与导入导出 lap-export/v1"]
    R4["V2-R4 AI Gateway 最小实现"]
    R5["V2-R5 SRS skill 维度"]
  end
  subgraph W3["W3 三版本验证"]
    V207["V2-07 大陆版"]
    V208["V2-08 海外版"]
    V209["V2-09 本地版"]
    R6["V2-R6 本地 AI Worker"]
  end
  subgraph W4["W4 体验与增强"]
    V211["V2-11 词典 DQ-02"]
    V213["V2-13 UI/学习路径"]
    V214["V2-14 真实 Provider"]
    V216["V2-16 隐私与删除"]
    R7["V2-R7 成本模型与预算保护"]
    R8["V2-R8 Release 签名 SEC-07"]
  end
  V201 --> V213
  V202 --> V213
  R1 --> R2 --> V205
  R3 --> V206
  V203 --> V204 --> V205
  V203 --> R5
  V205 --> V207 & V208 & V209
  V206 --> V207 & V208
  V210 --> V207 & V208 & V209
  R4 --> V214
  R4 --> R6
  R1 --> R6 --> V207
  R7 --> V207 & V208
  V212a --> R8 --> V207 & V208
  V206 --> V216
  V210 --> V216
  V205 --> V211
```

关键路径：V2-03 → V2-04 → V2-05 → V2-07/08。V2-03 涉及 5 个叠加的 PR，是最大的排期风险。

## 2. 新增任务（详细）

`V2-xx` 任务的范围和验收以 #116 DELIVERY 为准，这里只列本审核补充的字段。

### V2-R1 · 依赖分层（来源：03 号 A-1）
- **Scope**
  - 把 `backend/requirements.txt` 拆成 `requirements-core.txt`、`requirements-ml.txt`、`requirements-provider-{azure,edge-tts,ytdlp}.txt`。
  - 原 `requirements.txt` 改为 `-r` 汇总文件，保证本地版行为不变。
  - ML 和 Provider 模块的导入保持惰性。缺少依赖时，capabilities 报告 `unavailable`，不得导入失败。
  - 不做的事：不删除任何功能，不升级任何依赖版本。
- **Dependencies**：无。可以与 #106 并行；#106 的 lock 生成要同步调整（`deploy/requirements/`）。
- **Acceptance**
  - 只装 core 的 venv 能启动应用，`/api/health` 返回 ok。
  - 文本、字幕、七步、Library 和 SRS 的测试通过。
  - ML 相关测试显示 skipped，并写明原因。
  - 记录空载 RSS 实测值。
- **Tests**：新增 CI job “core-only import and test”。完整套件与五项 Required Checks 不变。
- **Owner boundary**：通用。

### V2-R2 · Capabilities 端点（来源：#116 候选；03 号 A-3/A-4）
- **Scope**
  - 新增 `GET /api/capabilities`，返回 profile、版本，以及每项能力的状态（`available` / `disabled` / `unavailable` / `degraded`）和原因码。覆盖 ASR、TTS、AI、Realtime、Dictionary、Email、Upload、URL extract。
  - 被关闭的能力在服务端返回 503 `capability_disabled`。
  - 前端在对应页面显示降级状态。
- **Dependencies**：V2-R1。
- **Acceptance**
  - 每项能力在关闭状态下都有服务端负测。
  - 旧前端调用被关闭的能力时得到 503，不会静默成功。
  - 响应中不出现任何密钥或内部路径。
- **Tests**：API contract test 覆盖 personal、cloud、demo 三种配置；Vitest 覆盖降级 UI。
- **Owner boundary**：通用。

### V2-R3 · 资源上限（来源：04 号 SEC-01..04）
- **Scope**
  - 为 `/api/transcribe` 增加上传、时长和每日配额限制。
  - 为 `/api/extract-doc` 增加大小、页数和解压上限，解析放进子进程并设超时，错误信息改为错误码。
  - 为 `/api/tts` 增加文本长度上限和账户配额，cloud 模式默认关闭。
  - 为 `/api/segment` 和 `/api/ipa` 加 `max_length`。
- **Dependencies**：无。V2-R2 可以复用这里的关闭逻辑。
- **Acceptance**：04 号中每条发现列出的回归测试全部通过；personal 模式行为不变。
- **Tests**：pytest 合成负测。构造的大文件只在测试临时目录生成，不提交到仓库。
- **Owner boundary**：通用。

### V2-R4 · AI Gateway 最小实现（来源：03 号 A-2；04 号 §3）
- **Scope**
  - 用 `ProviderConfig(base_url, model, api_key_ref, timeout, max_retries)` 替换全局单例 `llm`，在应用启动时注入。
  - 增加任务路由表：`lesson_analysis`、`translation`、`chunk_explain`、`tutor` 分别映射到 `(provider, model)`。
  - 每次调用记录 token 数和估算成本，每个 profile 设置每日 token 和金额**硬上限**，超出后进入 mock 或确定性回退。
  - 输出用 JSON schema 校验，失败最多重试一次，然后回退。
  - 熔断：连续 N 次失败后冷却。
  - BYO key 按 owner 用信封加密存储（04 号 SEC-05）。
  - 不做的事：Realtime 和 Live 语音；Provider 专有 SDK。
- **Dependencies**：V2-R2。
- **Acceptance**
  - `AI_MODE=mock` 行为不变。
  - 使用本地桩服务器模拟 OpenAI 兼容接口，覆盖 timeout、429、5xx 和非法 JSON，均有回归测试。
  - 达到预算后不再发出外部请求。
  - 日志中不出现 key 和学习正文。
- **Tests**：只用本地 HTTP 桩，**不调用任何真实 API**。
- **Owner boundary**：真实 Provider 调用和费用由 V2-14 单独授权。

### V2-R5 · SRS skill 维度（来源：03 号 B-1/B-2；需求 4.9）
- **Scope**
  - 调度状态增加 `skill ∈ {recognition, comprehension, production}`。
  - 评分改为 append-only 事件并带幂等键，调度状态由事件重放得到。
  - 旧卡片迁移为 `recognition`，保留原有 interval、ease 和计数。
  - 掌握判定只依据评分事件，“完成”按钮不再推进掌握度。
  - 用合成复习日志离线比较 FSRS 和现有 SM-2。
- **Dependencies**
  - V2-03：Study Bank 和 Review 的 PG 迁移要先对齐 #84/#85。
  - 新增 PG 迁移编号由协调者分配。叠加 PR 已经占用：`0010_library_media_cleanup_worker`（#81 起）、`0011_ai_chunk_edit_action`（#83 起）、`0012_review_new_card_quota`（#85）。main 有 0014，0013 在这些分支中未见。新迁移编号必须在 B1–B5 落地顺序确定后再分配，避免冲突。
- **Acceptance**
  - 迁移前后对同一合成数据集的到期计算一致，即零重置。
  - 两个标签页重复提交同一评分只记录一次。
  - 0009/0014 门禁和备份、恢复、回滚演练仍然通过。
- **Tests**：调度器单测和小范围 mutation test，迁移 up/down 测试，两标签 E2E。
- **Owner boundary**：真实数据迁移单独授权。

### V2-R6 · 本地 AI Worker（来源：需求 6.4；04 号 SEC-08）
- **Scope**
  - 新增 PG `jobs` 表（`SKIP LOCKED`）。
  - Worker 通过 HTTPS 主动拉取任务，令牌 scope 只有 `jobs:pull` 和 `jobs:complete`，可吊销。
  - 媒体通过短期签名 URL 获取。
  - 结果按 schema 校验，时间戳必须落在源媒体时长以内。
- **Dependencies**：V2-R1、V2-R4、V2-04。
- **Acceptance**：04 号 SEC-08 的回归测试全部通过；Worker 离线时任务保持排队，UI 显示等待状态。
- **Tests**：在同一 CI 主机上运行合成 Worker 进程，不使用外部网络。
- **Owner boundary**：通用。

### V2-R7 · 成本模型与预算保护（来源：05 号，第十三章缺失）
- **Scope**
  - 编写 1、10、100、1000 用户规模的月度模型。12 个成本项按 5 类标记。价格只引用已核验的官方页面，否则标为 UNVERIFIED。
  - 预算保护：
    - 应用内对 AI、ASR、TTS 和邮件设硬上限（与 V2-R4 共用计数）；
    - 云账户侧设置可阻断的上限，或者不绑定付款方式。
- **Dependencies**：01/02 号核验需要升级为 VERIFIED，见交接报告中的网络放行决策。
- **Acceptance**：每个数字都有来源 URL 和核验日期；“免费额度内”与“限时试用”分开列出。
- **Owner boundary**：任何付费方案都需要 Owner 选择。

### V2-R8 · Release 来源签名（来源：04 号 SEC-07）
- **Scope**
  - CI 用 GitHub artifact attestation 或 cosign keyless 签名 release。
  - `lap-activate` 在切换前校验签名身份（仓库、workflow、ref）。
  - `lap-check-media` 改为安装在 root 所有的 `/usr/local/sbin` 中。
- **Dependencies**：V2-12a。在 #106 完成 Codex 复核和基线刷新之后进行，避免再触发一轮双架构 CI。
- **Acceptance**：未签名、签名身份不符或篡改过的包都被拒绝，`current` 保持不变；双架构 CI 通过。
- **Owner boundary**：通用。不改变 ruleset，不改变现有签名策略。

## 3. 排期建议（不自动执行）

| 波次 | 可并行任务 | 进入条件 | 退出条件 |
|---|---|---|---|
| W0 | V2-01、V2-02、V2-15、V2-12a | 已在进行 | 各自达到 READY 并获得 Owner 授权 |
| W1 | V2-R1、V2-R3、V2-03 | W0 不阻塞，三者互不冲突 | core-only CI 通过；资源负测通过；B1–B5 净差清单完成 |
| W2 | V2-R2→V2-05、V2-04、V2-06、V2-10、V2-R4、V2-R5 | W1 完成 | 五项 Required Checks 加新增契约测试全部通过 |
| W3 | V2-07、V2-08、V2-09、V2-R6 | W2 完成，且 01/02 号已 VERIFIED | 每个 profile 的准入检查清单都有证据，不满足的按设计降级 |
| W4 | V2-11、V2-13、V2-14、V2-16、V2-R7、V2-R8 | 按依赖 | 按各自验收标准 |

## 4. 交给开发 Agent 的任务提示词模板

```text
TASK V2-Rn — <标题>   STATE: APPROVED（需 Owner 在 #115 记录）
BASE: main <SHA>      BRANCH: claude/<task>   PR: Draft
SCOPE / OUT OF SCOPE: <复制本文件对应段落>
ALLOWED WRITES: <路径列表>
DEPENDENCIES: <任务 ID 与其 MAIN VERIFIED 的 SHA>
ACCEPTANCE + TESTS: <复制>；保留五项 Required Checks；不得删除断言或跳过测试
OWNER BOUNDARY: 通用边界 + <任务特有>
HANDOFF: 按 #115 模板在 PR 中发布 BASE/HEAD/TREE/检查 run ID/阻塞/下一步
```
