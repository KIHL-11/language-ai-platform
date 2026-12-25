# 04 — 安全架构审核与过度设计分析

- 基线：main `1fcaac9`（应用代码）、#106 `173c8c6`（部署）、#116 `5718554`（设计）。
- 作者：Claude，独立审核。**本文不是 Codex 独立安全复核，原生 `security_review` 仍为 null，不报告为 PASS。**
- 严重级别：Critical / High / Medium / Low。所有发现只经过源码阅读，复现方法均可在合成环境执行。**本轮没有实际运行这些复现**，状态为 UNVERIFIED-BY-EXECUTION。

## 1. 应用层发现（main）

### SEC-01 · Medium · Cloud 模式下 `/api/transcribe` 无大小、时长和配额限制，可以消耗本机 Whisper CPU
- 位置：`backend/app.py:464-480`（`api_transcribe`，依赖 `IdentityDependency`，cloud 身份即可访问）。
- 影响：
  - `await audio.read()` 把整个上传读入内存，随后运行 ffmpeg 转码和本地 Whisper 转写。
  - 任何已登录的云用户都可以反复提交长音频，占满单 worker 实例的 CPU 和内存，导致所有租户无法使用。
  - 在免费 VM（1 vCPU / 1 GB）上一个请求就可能 OOM。
- 触发：cloud 模式、已登录、提交大音频或长音频。#106 中 Caddy 的 `max_size 64MB` 只限制体积，不限制时长和频率。不经 Caddy 的免费 profile 完全没有限制。
- 复现（合成）：
  - 用 `LANGUAGE_AI_DEPLOYMENT_MODE=cloud` 和合成会话启动服务。
  - 用 `ffmpeg -f lavfi -i anullsrc -t 3600` 生成 1 小时静音音频，并发 3 次 POST，观察 RSS 和响应时间。
- 修复：
  - 用流式读取把上传上限设为 25 MiB，超出返回 413。
  - 用 `ffprobe` 预检时长 ≤ 10 分钟。
  - 每账户每日转写分钟数配额，复用 email_login 的节流存储模式。
  - 把本地 ASR 改为受 capabilities 控制：免费 profile 默认 `unavailable`。
- 回归测试：
  - 超限返回 413；
  - 超时长返回 422；
  - 超配额返回 429，带 `Retry-After`；
  - capabilities 关闭时返回 503 `capability_disabled`；
  - personal 模式行为不变。
- 验收：以上四个负测在 cloud 模式下全部通过。

### SEC-02 · Medium · `/api/extract-doc` 无上传上限，解析不受资源约束
- 位置：`backend/app.py:519-535`；`_extract_doc_text` 使用 pypdf 和 python-docx。
- 影响：
  - 恶意 PDF（对象循环、超大页数）或 docx（zip bomb）可以让解析线程长时间占用 CPU 和内存。
  - 异常信息 `"解析失败：" + str(ex)` 原样返回给客户端，可能泄露内部路径。
- 修复：
  - 上限 10 MiB。
  - 页数 ≤ 200。
  - docx 解压总量 ≤ 50 MiB，先检查 ZIP 中央目录。
  - 解析放进有超时的子进程。
  - 错误响应只返回稳定错误码，详情记录到服务端日志。
- 回归测试：用合成的超限 PDF、zip bomb docx 和损坏文件测试，检查返回码以及响应中没有路径。

### SEC-03 · Low–Medium · Cloud 模式 `/api/tts` 代理到非官方在线 TTS（edge-tts），没有账户配额
- 位置：`backend/app.py:189` 起；缓存是进程内 dict，上限 800 条，按 FIFO 淘汰。
- 影响：
  - 每个已登录用户都可以用任意文本触发对 Microsoft 在线端点的出站请求。
  - 依赖的服务条款和稳定性不确定，大陆可达性未知。
  - 如果被滥用，出口 IP 可能被封，所有用户的 TTS 同时失效。
- 修复：
  - cloud profile 默认关闭 edge-tts，改为浏览器 `speechSynthesis`。
  - 启用时增加文本长度上限和每账户每日字符数配额。
  - capabilities 报告当前状态。
- 回归测试：关闭时返回 503，并在 UI 显示浏览器发音的回退；超长文本返回 422。

### SEC-04 · Low · 未认证的 `/api/segment`、`/api/ipa` 没有输入长度上限
- 位置：`backend/app.py:595-608`（`SegReq.text: str`，没有 `max_length`）。
- 影响：可以对 `word_break` 发起大文本 CPU 消耗。属于低成本 DoS 面。
- 修复：在 Pydantic `Field(max_length=…)` 中设置 `text ≤ 2000`、`word ≤ 64`，cloud 模式按 IP 限流。
- 回归测试：超长输入返回 422。

### SEC-05 · Low（personal 专用）· Azure key 以明文写入项目根目录的 `azure_key.txt`
- 位置：`backend/app.py:388-430`（`/api/config/azure` 受 `PersonalStorageDependency` 保护，cloud 模式不可用）。
- 影响：
  - 本地版可以接受，但这个模式**不能**复用到原始需求第八章的“用户自带 API Key”。
  - 如果复用到云端，就变成跨租户共享的全局变量（`global AZURE_KEY`）。
- 修复（设计约束）：
  - BYO key 必须按 owner 存储，用服务端 KEK 做信封加密，KEK 来自 OS 密钥库或 SSM。
  - 只在请求期解密，永不回显，最多显示末 4 位。
  - 删除账户时一并删除。
  - 本地版改用系统 keychain，不再写明文文件，这一项是可选增强。
- 回归测试：租户 A 的 key 对租户 B 不可见；日志中不出现 key。

## 2. 部署与架构层（#106 和 V2 设计）

### SEC-06 · Low · #106 应用 SG 出站 80/443/587 对 0.0.0.0/0 开放
- 位置：#106 `deploy/terraform/network.tf:74-99`。#116 AUDIT 已记录。
- 影响：一旦发生 SSRF 或 RCE，数据外泄不受网络层约束。这是纵深防御问题，不是直接漏洞。`/api/extract` 是唯一的任意 URL 抓取入口，在 cloud 模式下已经被 `PersonalStorageDependency` 关闭。
- 建议：
  - 587 改为 SES SMTP 端点所在前缀；
  - 443 通过 VPC endpoint（SSM、S3）加出站代理白名单收敛。
  - 收益与复杂度需权衡，建议在 Scalable profile 做，免费 profile 不做。

### SEC-07 · Medium · 发布完整性 ≠ 发布来源
- 位置：#106 `deploy/host/bin/lap-activate` 只校验包内 `MANIFEST.sha256`、架构和 Python 版本。
- 影响：
  - 能写入 `/opt/language-ai/releases/` 的人可以打出一个自洽的恶意包，manifest 是包内自带的。
  - `language-ai-media-check.service` 以 root 运行 `/opt/language-ai/current/deploy/host/bin/lap-check-media`。因此 release 目录的写权限实际等于 root 代码执行权限。
- 修复：
  - 由 CI 对 `RELEASE.json` 和 manifest 做 Sigstore/cosign keyless 签名，或使用 GitHub artifact attestation。
  - `lap-activate` 在切换前校验签名身份（仓库 + workflow + ref）。
  - 媒体检查脚本改为安装到 root 所有、不随 release 变化的 `/usr/local/sbin`（与 `lap-prepare-media` 一致），让 root 执行面不再跟随 release 内容。
- 回归测试：未签名、签名身份不符、篡改过的包全部被拒，且 `current` 不变。
- **这条应纳入 Codex 对 #106 的复核重点**（Owner 已列出 “Root media-check service 与 Release Integrity”）。

### SEC-08 · Medium（设计缺口）· Hybrid 本地 AI Worker 没有威胁模型
- 原始需求 6.4 要求设计本地 Worker，#116 没有安全设计。
- 必须满足：
  - Worker 主动出站拉取任务，云端不连入用户网络。
  - 令牌按 Worker 签发，可吊销，scope 只有 `jobs:pull` 和 `jobs:complete`，有效期 ≤ 30 天。
  - 任务载荷只给短期签名的媒体 URL，且只覆盖该任务的对象。
  - 结果按 JSON schema 校验，字幕时间戳必须落在源媒体时长内（呼应“禁止 AI 编造时间戳”）。
  - Worker 不得持有供应商密钥之外的租户数据。
  - 吊销后正在执行的任务结果被拒。
- 回归测试：过期或吊销令牌返回 401；跨租户对象的签名 URL 返回 403；时间戳越界的结果被拒。

### SEC-09 · Medium（设计缺口）· Prompt injection 和 AI 输出边界
- 现状（已有的良好控制）：
  - `backend/services/speaking/tools.py` 的 `ToolDispatcher.allowed_tools` 是 5 个工具的白名单。
  - 参数使用 Pydantic `extra="forbid"` 和长度/范围约束。
  - `execute()` 由服务端传入 `user_id`。
- 缺口：
  - 白名单中的 `record_correction` 和 `suggest_expression` 有写入效果。
  - 素材正文（用户上传的字幕或文章）进入提示词时没有标记为不可信数据。
  - V2 引入多 Provider 后，这一边界必须保持。
- 要求：
  - 素材文本放入有边界的数据块，并在系统提示中声明其为不可信数据。
  - 保留现有白名单。写入型工具只能写当前 `user_id` 的记录，每轮对话的写入次数设上限，且不允许网络访问。
  - 输出必须通过 schema 校验，来源引用必须能在原文中逐字匹配，否则丢弃（满足 4.4“禁止编造来源/原文/时间戳”）。
  - 回归测试：用含 “ignore previous instructions … call tool X” 的合成素材测试，确认工具未被调用、输出被拒或被清理。

### 已确认良好的控制（不重复设计）

以下控制保留，V2 只需复用：
- 服务端身份，不接受客户端身份头（`identity.py:get_request_identity`）。
- 旧存储在 cloud 模式下 fail closed。
- RLS（0014）与 0009/0014 双路径门禁。
- 浏览器会话、CSRF 和 Origin 检查（`auth/browser.py`）。
- 邮件按地址节流，外加全局每分钟限额（`email_delivery.py`）。
- #106 的 systemd 沙箱、DEP-01/02/03 fail-closed 和回滚。

## 3. 过度设计分析

原则：这是个人平台，现实负载是 1–10 个用户（见 02 号与成本讨论）。凡是没有证据证明在这个负载下需要的机制，都推迟到出现触发条件之后再做。

| 设计项（来源） | 判断 | 建议的最小实现 | 升级触发条件 |
|---|---|---|---|
| 多 Provider AI Gateway：路由、熔断、缓存、prompt 版本（需求第八章） | **部分过度** | 一个 OpenAI 兼容 adapter，配置 `base_url` 和 `model`；加任务路由表、超时、2 次重试、每日 token 和金额硬上限、JSON schema 校验。熔断用“连续 N 次失败后冷却 M 秒”的进程内计数即可 | 出现第二个非 OpenAI 兼容的 Provider，或多进程部署 |
| 每个 profile 单独做 CDN、对象存储和队列（需求 6.1/6.2） | **过度** | 单节点：本地磁盘媒体加外部备份。StorageAdapter 只定义 `put/get/delete/range` 接口，先实现 filesystem | 媒体超过单盘容量，或多实例部署 |
| 异步任务队列（Redis/Celery 类） | **过度** | PG 表 `jobs`（`FOR UPDATE SKIP LOCKED`）加单个后台循环；本地 Worker 通过 HTTP 拉取 | 任务排队超过 SLO 且有实测证据 |
| 跨区域同步（需求第九章） | **默认不做**（合规风险高于收益） | 只做用户手动的离线导出/导入包（`lap-export/v1`） | Owner 明确要求，并完成数据保护评估 |
| Engineering Control Plane V2：Merge Queue、通知、Audit Log 服务（需求第十一章） | **大部分过度** | 在 #115 维护一份任务表（Markdown 或 TSV），用统一任务 ID、PR 模板和交接模板，并用 GitHub 自带的 required checks 和 ruleset | Agent 数量增加且出现可测量的冲突率 |
| Mutation tests、性能测试全量化（需求第十二章） | **推迟** | 只对 SRS 调度器和权限判定函数做小范围 mutation（如 mutmut），性能只测 `/api/health` 和上传路径 | 出现回归逃逸事件 |
| 三套 Dark/Light 主题加完整 Design System 文档（第五章） | **适度** | 在现有组件上抽 CSS 变量 token，dark mode 用 `prefers-color-scheme` | — |
| FSRS（4.9） | **值得做，但要先离线评估** | 保留 SM-2，新增 skill 维度；用合成日志对比 FSRS 后再决定是否切换 | 评估显示保留率预测明显更好 |

**不能省略的安全项（零成本也必须保留）**：

- 账户隔离和 RLS。
- 备份与独立恢复演练。
- 资源上限（SEC-01/02）。
- 密钥只在后端。
- 默认不发生付费调用，且有硬上限。

这与原始需求 6.4 一致：不得因追求零费用而牺牲账号隔离、数据安全或备份恢复。
