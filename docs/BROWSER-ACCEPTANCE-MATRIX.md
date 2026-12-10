# Browser Acceptance Matrix — 替代历史 G-BROWSER-61

状态：**历史 61 项证据 = ORIGINAL_EVIDENCE_UNAVAILABLE**（不认定为 PASS，也不以 61 为目标数量）
基线：main `5bb2614`（tree `33088ef`）　适用环境：Cloud 模式（`LANGUAGE_AI_DEPLOYMENT_MODE=cloud`）

## 0. 历史证据状态

- 仓库全部分支和提交中，"61/61" 只出现在 Gate 1 README（`e3248bd`，2026-11-24），原文是"*not proof that the historical 61/61 suite is reproduced*"。
- 没有找到测试清单、脚本、运行版本或结果。
- 历史 Codex 目录在 Owner 的 Mac 上，本环境无法访问；按 Owner 指示不再重复检索。

## 1. 统一方法与通过标准

**运行环境**
- 永久门禁 `Disposable Cloud Chromium E2E`（#105）：精确候选（main，或 PR 合并到最新 main）。
- 0009 与 0014 双配置；本机 HTTPS；一次性 PostgreSQL 16。
- 只用合成账户；`AI_MODE=mock`；邮件走 sandbox outbox。

**禁止**
- 真实 AI 调用；
- 真实 Realtime 或 WebRTC，请求麦克风权限；
- 真实邮件；
- 访问外网媒体；
- 使用真实用户数据。

**每一行的 PASS 标准**
- 两个配置都通过；
- 按 JSON 报告精确计数，0 skipped、0 flaky；
- 证据只含脱敏后的状态码和错误码，并且先扫描再上传。

**矩阵整体 PASS**
- 所有 P0 和 P1 行在最新 main 的**同一次**门禁运行中通过；
- P2 行只能由 Owner 书面延后，延后不计为通过。

**列说明**

| 列 | 含义 |
|---|---|
| 浏览器 | `e2e/tests/*.spec.ts` 中已有的真实 Chromium 测试（共 10 项 × 2 个配置） |
| 后端 | `backend/tests/` 中的测试文件 |
| 前端 | `frontend/src/**/*.test.ts(x)`（vitest，不是真实浏览器） |

## 2. 矩阵

### 2.1 Authentication
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| AU-01 | P0 | 邮箱验证码登录、登出、同账户重新登录 | 浏览器：#92 测试；后端：`test_email_login`、`test_browser_sessions`；前端：`EmailSignIn.test` | — | 打开首页 → 输入合成邮箱 → 从 sandbox outbox 读取验证码 → 输入 → 进入私有视图 → 登出 → 重新加载 | 登录后 `/api/account/me` 返回 200；登出返回 204；重新加载后私有视图消失 |
| AU-02 | P0 | 跨标签页登出 | 浏览器：已有 | — | 两个标签页登录 → 在 A 登出 → 在 B 操作 | B 的私有请求返回 401，并回到登录页 |
| AU-03 | P0 | 已撤销 cookie 的重放 | 浏览器：已有 | — | 登录 → 保存 cookie → 登出 → 用旧 cookie 请求 | 401 |
| AU-04 | P0 | 缺少 CSRF 的写请求 | 浏览器：已有 | — | 不带 `x-csrf-token` 发起写请求 | 403 `csrf_invalid`，数据未改变 |
| AU-05 | P0 | 验证码错误、过期、超过 5 次锁定 | 后端：`test_email_login` | 浏览器 | 输错 5 次 → 第 6 次输入正确的验证码 | 第 5 次后锁定；界面提示统一；不泄露账户是否存在 |
| AU-06 | P1 | 重发间隔 60 秒、每小时 5 次 | 后端 | 浏览器 | 连续点击"重发" | 60 秒内被拒绝；界面显示倒计时 |
| AU-07 | P1 | 邮箱管理（添加、确认、移除，claim 警告） | 后端：`test_email_management`；前端：`EmailAddresses.test` | 浏览器 | 设置 → 添加邮箱 → 从 outbox 读取验证码确认 → 移除 | 确认后出现在列表中；移除后该邮箱不能再登录 |
| AU-08 | P1 | 登出所有会话 | 后端：`test_browser_sessions` | 浏览器 | 两个浏览器上下文 → 在 A 执行"登出全部" | B 返回 401 |
| AU-09 | P0 | 绕过 HTTPS 代理的请求被拒绝 | 部署验证 `validate-deployment.sh` | — | 直接以 http 访问 127.0.0.1:8000（不经过 Caddy） | 403 `session_transport_invalid` |

### 2.2 Library
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| LI-01 | P0 | Library 列表、详情只含本人条目 | 浏览器：Library → Words & Chunks；后端：`test_owner_scoped_library`、`test_cloud_library_rls`；前端：`LibraryPage.test` | 列表与详情的全量断言 | 用合成数据登录 → 打开 Library → 打开一个条目 | 数量等于夹具；看不到其他 owner 的条目 |
| LI-02 | P0 | 音频播放：owner 200，他人 404 | 浏览器：`@upgrade` | — | 现有 | 音频 SHA-256 与夹具一致 |
| LI-03 | P0 | 删除条目：音频进入 outbox，字节保留 | 浏览器：`@upgrade` 加 outbox 检查 11 项 | — | 现有 | outbox 11/11；条目和音频都返回 404 |
| LI-04 | P1 | 新建条目（课程生成，mock）→ 出现在 Library | 后端：`test_lesson_routes`；前端：`LessonGenerator.library.test` | 浏览器 | 生成课程 → 保存 → 打开 Library | 新条目可见，内容与 mock 一致 |
| LI-05 | P1 | 并发编辑冲突（revision） | 后端 | 浏览器 | 两个标签页同时修改同一条目 | 后写者收到冲突提示，不覆盖先写者的结果 |

### 2.3 Listening
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| LS-01 | P0 | ListeningHome → Workspace 片段播放（Library 音频） | 前端：`ListeningHome.test`、`ListeningWorkspace.test`、`mediaController.test` | 浏览器 | 打开 Library 条目 → 听力 → 播放第 N 句 | 播放区间与句子时间戳一致（误差 ≤ 200 ms）；暂停和跳转正确 |
| LS-02 | P0 | blind_listening、mini_dictation 训练阶段 | 前端：`BlindListening.test`、`MiniDictation.test`、`dictation.test` | 浏览器 | 开始训练 → 完成两个阶段 | 提交后有评分，进度写回 Library 的 `listening_progress` |
| LS-03 | P1 | 听力进度在重新加载和重启后保持 | 后端：`test_learning_library` | 浏览器 | 播放到某句 → 重新加载 → 重启服务 | 恢复到同一位置 |
| LS-04 | P1 | 外部媒体提取（yt-dlp、Whisper）在 Cloud 模式下保持关闭 | 后端：身份依赖测试 | 浏览器 | 在 Cloud 中尝试"从链接导入" | 被拒绝（个人模式专属功能），不访问外网 |

### 2.4 Dictionary
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| DI-01 | P0 | 点词查词（ClickableText → DictionaryPanel） | 后端：`test_dictionary`（49 个测试函数）；前端：`ClickableText.test`、`DictionaryPanel.test` | 浏览器（需要合成词典夹具） | 打开课程 → 点击 "went" | 显示词形还原 "go" 和释义；弹层不超出视口 |
| DI-02 | P0 | 词典数据缺失时的降级 | 后端：返回 503 | 浏览器 | 不提供词典数据 → 点词 | 界面显示"词典不可用"，不白屏 |
| DI-03 | P1 | 从词典保存单词到 Study Bank | 后端：`test_contextual_word_save` | 浏览器 | 点词 → 保存 | Study Bank 中出现该词，且只出现一次 |

### 2.5 AI Chunk
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| AC-01 | P0 | 生成 chunk 候选（mock） | 后端：`test_ai_chunk_organizer`、`test_durable_ai_chunk_candidates`；前端：`AiChunkOrganizer.test` | 浏览器 | 打开条目 → "整理 chunk" | 候选数量与 mock 一致，不发出真实 AI 请求 |
| AC-02 | P0 | 接受或拒绝候选（幂等） | 后端 | 浏览器 | 接受 2 个、拒绝 1 个 → 再次提交 | 决定只写入一次；被接受的进入 Study Bank |
| AC-03 | P1 | 证据跳转到原句 | 后端：`test_transcript_features` | 浏览器 | 点击候选的证据 | 定位到原句 |

### 2.6 Study Bank
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| SB-01 | P0 | 从 Library 写入 Study Bank（幂等） | 浏览器：#91；后端：`test_owner_scoped_study_bank`、`test_study_bank` | — | 现有 | 重复写入不产生重复条目 |
| SB-02 | P0 | Words & Chunks 页面 | 浏览器：已有；前端：`StudyBankPage.test` | — | 现有 | 200，列表正常渲染 |
| SB-03 | P1 | 编辑、停用、恢复条目 | 后端 | 浏览器 | 编辑释义 → 停用 → 恢复 | 每一步都持久化，revision 递增 |

### 2.7 Daily Review
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| DR-01 | P0 | 到期条目复习，评分 again、hard、good、easy | 后端：`test_daily_review`；前端：`DailyReviewPage.test` | 浏览器 | 用合成到期条目 → 依次给四种评分 | `due_at`、`interval`、计数按算法变化；`review_count` 等于各评分计数之和 |
| DR-02 | P1 | Today 页汇总 | 前端：`TodayPage.test` | 浏览器 | 打开 Today | 数字与数据库一致 |

### 2.8 Topic Mock（话题口语，mock 提供方）
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| TM-01 | P0 | 话题课程，Local Text Practice 为默认模式 | 后端：`test_topic_speaking_curriculum`、`test_cloud_topic_attempts`；前端：`TopicSpeakingCurriculum.test`、`SpeakingPage.test` | 浏览器 | 打开 Speaking → 选择话题 → 用文本完成一轮 | 话题会话和尝试写入；**没有**任何 Realtime 凭据请求、WebRTC 或麦克风权限请求（网络拦截断言） |
| TM-02 | P0 | Realtime 不会自动启动；Cloud 下提供方路由关闭 | 前端：`realtime.test`、`liveDialogueProvider.test`；后端：`test_realtime_routes` | 浏览器 | 停留在页面 60 秒 | 零 Realtime 请求；`/api/realtime/*` 在 Cloud 下被拒绝 |
| TM-03 | P1 | live_dialogue 的文本对话（mock）与 DialogueReview | 前端：`LiveDialogue.test`、`liveDialogue.test` | 浏览器 | 完成 5 轮文本对话 → 回看 | 第 6 轮被限制；回看内容与对话一致 |

### 2.9 Persistence
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| PE-01 | P0 | 服务重启后会话和数据保持 | 浏览器：post-restart；部署验证 | — | 现有 | 同一 cookie 仍有效；数据不变 |
| PE-02 | P0 | 音频在重启后的状态 | 浏览器：`@upgrade-restart` | — | 现有 | 保留的音频为 200，已删除的为 404 |
| PE-03 | P1 | 训练进度（7 个阶段）在重新加载后恢复 | 前端：`TrainingSession.test`、`trainingMachine.test` | 浏览器 | 做到第 4 阶段 → 重新加载 | 回到第 4 阶段 |
| PE-04 | P1 | 回滚部署后数据保持 | 部署验证（会话） | 浏览器 | 部署失败版本 → 自动回滚 | 回滚后数据和会话都不变 |

### 2.10 Tenant Isolation
| ID | 优先级 | 场景 | 现有自动覆盖 | 缺失 | 真实浏览器操作步骤 | 验收标准 |
|---|---|---|---|---|---|---|
| TI-01 | P0 | 两个账户在私有端点上隔离 | 浏览器：已有；后端：`test_auth_tenant_boundary`、`test_cloud_library_rls` | — | 现有 | B 访问 A 的资源返回 404，A 的数据不变 |
| TI-02 | P0 | 0014 RLS 下跨 owner 访问 Study Bank、chunk 和话题 | 后端（RLS、owner-scoped） | 浏览器扩展 | 用 A 的资源 id 以 B 身份逐个请求 | 全部返回 404 |
| TI-03 | P0 | 媒体 URL 无法跨账户访问 | 浏览器：`@upgrade` | — | 现有 | 404 |
| TI-04 | P1 | 浏览器存储隔离（同一浏览器切换账户） | 前端：`learnerSession.test` | 浏览器 | A 登出 → B 登录 | 界面中不残留 A 的数据 |

## 3. 汇总

| 分类 | P0 | P1 | 已有真实浏览器覆盖 |
|---|---|---|---|
| Authentication | 6 | 3 | AU-01–04、AU-09（部署验证） |
| Library | 3 | 2 | LI-01（部分）、02、03 |
| Listening | 2 | 2 | — |
| Dictionary | 2 | 1 | — |
| AI Chunk | 2 | 1 | — |
| Study Bank | 2 | 1 | SB-01、02 |
| Daily Review | 1 | 1 | — |
| Topic Mock | 2 | 1 | — |
| Persistence | 2 | 2 | PE-01、02 |
| Tenant Isolation | 3 | 1 | TI-01、03 |
| **合计 40 行** | **25** | **15** | **12 行完整 + 1 行部分（LI-01）；AU-09 由部署验证覆盖** |

新增测试应按优先级分批提交 PR，每批同时更新门禁的精确计数（`require_test_counts` 的期望值和 collection 中的 `Total:`）。

**G-BROWSER 的 GO 条件**：所有 P0 和 P1 行在最新 main 的一次门禁运行中通过，并在发布报告中记录 run ID、精确计数和 Artifact 摘要。
