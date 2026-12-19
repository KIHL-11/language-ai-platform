# 03 — #116 V2 架构反向审核

- 审核对象：#116 `codex/v2-master-design` @ `57185541dfe8133e36ecb0c827b5c3ad1d37db59`，重点是 `docs/v2/ARCHITECTURE.md`、`AUDIT.md`、`DELIVERY.md`、`UI.md`、`EVIDENCE.md`。
- 对照基线：main `1fcaac9c1afb2710c8ba85a917a366feacb318d7` 的实际源码，以及 #106 `173c8c6`。
- 方法：逐条把设计主张与源码对照。不采纳聊天摘要。本审核由独立作者（Claude）完成，不等同 Codex 的 security review，也不代替原生 `security_review`（仍为 null）。
- 日期：2026-12-13

## 1. 核验通过的主张（与源码一致）

| #116 主张 | 源码证据 |
|---|---|
| 部署模式只有 personal / cloud | `backend/services/auth/identity.py:14` `DeploymentMode {PERSONAL, CLOUD}`；`LANGUAGE_AI_DEPLOYMENT_MODE` 默认 `personal`，非法值返回 503 |
| 旧存储在 cloud 模式下 fail closed | `require_personal_storage`（`identity.py:157`）在 CLOUD 模式返回 503 `cloud_tenant_storage_not_configured` |
| 迁移只有 0001–0009 与 0014 | `backend/migrations/postgresql/` 实际文件，0010–0013 不存在 |
| `/api/capabilities` 尚不存在（候选） | 全仓库没有该路由。#116 标为“候选新增”，表述正确 |
| #106 出站 80/443/587 对任意 IPv4 开放 | `deploy/terraform/network.tf:74-99`（#106 分支）`cidr_ipv4 = "0.0.0.0/0"` |
| 开放 PR 均为 Draft | GitHub API：当前 24 个开放 PR，即 #116 加上它清点的 23 个 |

## 2. 发现的问题

严重级别：**A** = 设计与源码矛盾或不可实施，开发前必须修正；**B** = 有重要遗漏，会导致后续返工；**C** = 表述或可维护性问题。

### A-1 “云端轻量 API”与实际依赖不符
- 依据：`backend/requirements.txt` 把 `sentence-transformers`（带入 torch）、`faster-whisper`/`ctranslate2`、`azure-cognitiveservices-speech` 和 `yt-dlp` 都列为核心依赖。#106 的 release 因此必须构建 CPU-only torch。
- 问题：
  - #116 ADR-01 规定“继续采用一个应用单元”，免费版又要求跑在免费 VM 上，但没有说明安装体积和首次模型下载的内存、磁盘需求。
  - 免费 VM 常见的 1 GB 内存规格装不下这套依赖（规格见 02 号核验）。
  - 模型权重首次下载要访问 Hugging Face。在中国大陆这一路径不保证可达。
- 修正：增加“依赖分层”决策。
  - `requirements-core.txt`：FastAPI、psycopg、文本/字幕、PDF。
  - `requirements-ml.txt`：torch、sentence-transformers、faster-whisper。
  - `requirements-provider-*.txt`：Azure、edge-tts、yt-dlp。
  - 能力缺失时由 capabilities 报告 `unavailable`。
  - 验收：core 镜像不含 torch，空载内存有实测值。#106 direct 模式下应用 RSS 为 112 MB，那是 ML 尚未加载的数字，只能作为下限参考。

### A-2 AI Provider 实际上只有 OpenAI 兼容接口，#116 没有说明 Gateway 的落点
- 依据：`backend/services/ai/llm_client.py` 只支持 `openai`、`openrouter` 两个 URL。
  - 模型默认值 `gpt-4.1-mini` 硬编码，timeout 固定为 60 s。
  - 没有重试、预算、缓存和结构化输出校验。
  - 模块导入时就创建全局单例 `llm = LLMClient()`。
  - 另有 `OPENAI_REALTIME_*`、`GEMINI_LIVE_MODEL` 和 `AZURE_SPEECH_*`，各自独立读取环境变量。
- 问题：
  - 原始需求第八章要求覆盖多 Provider、路由、熔断、预算等。#116 的 ARCHITECTURE 只有“模型、语音适配器”一句话。
  - Codex 自报的 “AI Gateway” 文档未推送。
- 修正（同时防止过度设计，见 04 号 §3）：
  - 第一阶段只做一个 `OpenAICompatibleProvider`，参数为 `base_url`、`model`、`api_key_ref`。DeepSeek、阿里云百炼、火山方舟和 Ollama 都对外提供 OpenAI 兼容接口，兼容程度以 01/02 号核验为准。
  - 加一张按任务类型（`lesson_analysis`、`translation`、`chunk_explain`、`tutor`）选模型的路由表。
  - 加每日 token 和金额硬上限、超时与有限重试、JSON schema 校验。
  - 把全局单例改为应用启动时注入。
  - Realtime 和 Live 语音单独做 adapter，不要并入文本 Gateway。

### A-3 “海外免费版用 Always Free VM 加 PG 加持久卷”与“每月 0 元”需要账户级证据，#116 未给降级判定规则
- #116 ADR-07 和交付矩阵写了“待实核”，但没有规定什么证据算通过。
- 修正：给每个 profile 定义可执行的 **准入检查清单**：
  - 账户无绑定付款方式，或已证明可阻断超额；
  - 实例连续 48 小时未被回收；
  - 有快照或外部备份；
  - 有每日费用账单截图。
- 任一项未满足就自动降级到 static demo 或 private self-host，并在 capabilities 中报告 `profile_degraded`。证据格式见 06 号路线图中的 R-07/R-08。

### A-4 中国大陆版依赖若干海外服务，#116 没有列出
- 依据：
  - `edge-tts`：`/api/tts` 在 cloud 模式下可调用，访问的是 Microsoft 的在线 TTS 端点。
  - `yt-dlp`：YouTube 等来源。
  - Azure 区域默认 `eastasia` / `southeastasia`（`backend/app.py:408-430`）。
  - sentence-transformers 首次下载要访问 Hugging Face。
  - Gemini 和 OpenAI 的 Realtime 也是海外服务。
- 问题：原始需求 6.1 要求“核心学习流程不依赖无法稳定访问的海外服务”，#116 只写了“国内来源适配须授权”。
- 修正：逐项建立 CN 依赖清单，每项标明：是否核心、国内替代、关闭后如何降级。
  - 核心流程（文本或字幕导入 → 七步 → 词典 → SRS）只能依赖：本机 SQLite 词典、浏览器 `speechSynthesis`/`SpeechRecognition`（是否可用取决于浏览器，必须提供纯文本路径）和国内 AI API（可选）。
  - edge-tts 本身在法律和稳定性上存在不确定性（非官方接口），建议不要在任何公开 profile 中默认启用。

### B-1 缺少“学习引擎”设计，SRS 与需求 4.9 有结构性差距
- 依据：`backend/services/review/scheduler.py` 是 SM-2 风格的单一 ease/interval 调度（`again`/`hard`/`good`/`easy`），每张卡只有一个状态。
- 差距：需求要求区分识别、理解和主动输出三种能力，并有 D0/D1/D3/D7/D14 阶梯、FSRS 评估以及“禁止仅点完成就认定掌握”。#116 DELIVERY 没有对应任务，Codex 自报的 “Learning Engine” 也未推送。
- 修正（兼容现有数据）：
  - 保留 `ReviewState`，新增 `skill` 维度（recognition / comprehension / production），每个 skill 一行调度状态。
  - 旧数据迁移为 `recognition`，不重置 SRS。这与 Study Bank 重复保存不重置的约束一致。
  - 掌握判定必须来自评分事件（听辨正确率、产出评估），不能来自“完成”按钮。
  - FSRS 作为可切换调度器，用合成复习日志离线对比，这一步不需要真实数据。

### B-2 多设备同步与冲突策略只覆盖 Library revision
- #116 状态契约只写了 Library 进度用 revision。Study Bank、SRS 评分、Speaking 记录的多端写入没有定义。
- 修正：评分事件用 append-only 事件表加幂等键，调度状态由事件重放得到。这样两标签或两设备重复提交不会重复推进间隔（与 #85 两标签安全方向一致）。

### B-3 数据导入导出包缺少格式规格
- #116 已列出 manifest、哈希、dry run 等要素，方向正确，但缺少 schema。
- 修正：定义 `lap-export/v1` 的 JSON Schema，作为契约测试对象。至少要有 schema 版本、对象类型枚举和引用完整性规则，并保证本地导出可导入云端、云端导出可导入本地。

### B-4 Hybrid 架构（本地 AI Worker）没有安全模型
- 原始需求 6.4 要求设计本地 Worker 方案。#116 只写了“受限队列”。
- 修正（见 04 号 §2.4）：Worker 主动拉取任务，云端不连入用户内网。Worker 使用独立、可吊销、仅限 `jobs:pull`/`jobs:complete` 的令牌，任务载荷只含必要的媒体对象签名 URL，结果按 schema 校验后写回。

### C-1 文档粒度与原始第十四章约定的 20 个文件不一致
#116 合并成了 5 个文件。这本身可以接受，但需要一张“原始文件名 → 实际所在章节”的映射表，见 05 号覆盖率表。

### C-2 EVIDENCE 中的测试数字来自无 PG 环境
- #116 记录 backend 706 passed、356 skipped，这是本机未配置 PostgreSQL 的结果。
- #106 CI 带 PG 的 release venv 结果为 1053 passed、9 skipped。
- 两者都正确，但应在同一处说明 skipped 的原因，避免被误读为测试退化。

### C-3 “ENVIRONMENT-READINESS = PASS” 应注明覆盖范围
需注明该结论只覆盖 main 文档和测试基线，不覆盖任何免费 profile 的运行环境。

## 3. 架构一致性检查（原始需求第十七章的问题）

| 问题 | 结论 |
|---|---|
| 国内外版本能否共享代码 | **可以**，前提是先完成 A-1 依赖分层和 A-4 依赖清单。现有 `DeploymentMode` 加 capabilities 足以表达 profile，无需拆代码 |
| 免费资源是否真实可用 | **需要账户级实测**。以 01/02 号核验为准，未核实的一律 UNVERIFIED |
| 免费架构能否支撑目标负载 | 1–10 个用户的文本、字幕和 SRS 路径可以。Whisper/torch 路径在免费 VM 上要按内存实测，大陆免费版不可行（见 01 号） |
| AI 不可用能否降级 | 已具备基础：`AI_MODE=mock`、确定性训练、文本路径。还缺：capabilities 报告和每个 UI 页面的降级状态（UI.md 已列） |
| 是否存在重复开发 | #116 AUDIT 已对 23 个 PR 去重，方向正确。#79/#80/#72/#74/#70/#68 的 0 净差结论应在关闭前再用 `git cherry` 复核 |
| 后续 Agent 能否直接执行 | **还不能**。DELIVERY 的 16 个任务没有 Scope / Tests / Owner Approval Boundary 的完整字段。06 号路线图给出可执行任务格式 |
