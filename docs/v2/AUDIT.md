# main 现状、分支审计与 Phase 9

## main 功能

| 功能 | 当前实现与入口 | 边界与后续 |
| --- | --- | --- |
| Today / 跨模块推荐 | `frontend/src/pages/TodayPage.tsx`、`services/integration` 汇集证据并生成入口建议 | 区分真实已完成、无证据和无法读取 |
| Learn / 七步 Guided | Lesson schema、URL/文本提取与分析、Active Recall → Blind Listening → Comprehension → Mini Dictation → Shadowing → Retell → Live Dialogue | 本地工作流保留。云端受身份和能力门控，跨浏览器续学接 #82 |
| 素材 / 发音 | `backend/app.py` 和 `services/media` 提供提取、ASR、TTS、PDF/Word、音标与可选 Azure 评测 | 远程来源受网络、版权、资源与供应商约束。以嵌入合成素材和文本作为云端免费基线 |
| Library / Listening | `library_api`、本地持久化、PG owner repository、音频、进度、Listening 界面和上下文查词 | 云绑定要求预检与独立媒体根。清理/修复/进度以实际分支与租户用例为准，接 #81–#83 |
| Dictionary | `dictionary_api`、本地 SQLite 与 forms 索引、EN/DE 上下文释义 | DQ-02 发布与来源许可单独验收。词典不可用有 503 路径 |
| Study Bank / Daily Review | `study_bank_api`、`review_api`、本地及 PG 适配、SRS；候选批次、人工采纳及 provenance | 保存上下文词、跨标签评分与本地日配额接 #84/#85，验证复用及 SRS 保持 |
| AI Chunk / 检索 | `ai_chunks`、`retrieval`、`chunk_api`、本地语义检索与 PG 候选闭环 | 免费默认文本/确定性/mock，真实 embeddings 权重及外部模型按能力启用 |
| Sync Shadowing | `services/shadowing` 与训练页面，使用已保存字幕和音频 | 云端端到端和移动播放未验收 |
| Speaking / Topics | `topic_api` PG owner-scoped attempts 与 EN/DE mock；`speaking_api` 另有会话、工具和 provider 路径 | PG Topic Mock 与智能 Speaking 会话是两个范围。云组合未接智能会话/实时令牌 |
| Identity / Cloud | `auth/browser.py`、email challenge、账户 identity、模拟 WeChat、增改验证邮件、会话清理，React 会话和 CSRF 客户端 | 真实邮件与 WeChat 未验收；需代理来源和多进程配额决策。禁止 demo 获得真实账户访问 |
| Schema / recovery | `cloud/composition.py` 四个 PG repo 一次性装配，失败时存储端点保持 503。迁移 manifest 当前含 0001–0009 与 0014，备份/还原/0014 回滚 CI | Health OK 只证明服务应答。0009/0014 两路径需保留证据，#81–#85 的版本/迁移清单要对齐后再接 |
| Desktop / Frontend Reliability | macOS launch/update/status/uninstall、同源静态托管，React/Vite 主页面、#109 matrix、#112 T5 audit | 真机系统与签名安装待验证；移动 Speaking 溢出与词典弹层结合 #114/#110 |

## 全部开放 PR（23 个）

GitHub API 查询 `pulls?state=open&per_page=100` 与各 PR files，全部 Draft。用原始 PR base 与 main 分开，比对 `git rev-list --left-right --cherry-pick --count main...HEAD`。右侧 0 表示没有额外非合并提交或 patch 等价，功能仍须以 main 实现为准。非零也不等于代码全新，叠加分支须只取每层净变更。

| PR | HEAD 前缀 | 右侧 | 范围和去重决定 |
| --- | --- | ---: | --- |
| [#114](https://github.com/KIHL-11/language-ai-platform/pull/114) | c246f033 | 4 | T7 响应式修复，沿现 PR 基于 #112 后 main 验收，F4 与 #110 协调 |
| [#113](https://github.com/KIHL-11/language-ai-platform/pull/113) | 96700113 | 23 | T6 集成候选，禁止整支合并。提取尚缺的 probes、报告与真机指南 |
| [#110](https://github.com/KIHL-11/language-ai-platform/pull/110) | 22421d34 | 9 | Popover scrollend/clamp 和触屏修复。真 Mac/iPhone Safari 与新候选重验 |
| [#106](https://github.com/KIHL-11/language-ai-platform/pull/106) | 173c8c6b | 20 | AWS 部署、双架构和安全工程。保留原分支 |
| [#88](https://github.com/KIHL-11/language-ai-platform/pull/88) | 04273c8f | 5 | 本地备份、校验、独立恢复。升级路径复用 |
| [#85](https://github.com/KIHL-11/language-ai-platform/pull/85) | 9dc60ece | 23 | B5 并发复习/本地日配额，在 B4 后审净差 |
| [#84](https://github.com/KIHL-11/language-ai-platform/pull/84) | 91ee9661 | 20 | B4 查词入库和复习，在 B3 后审 |
| [#83](https://github.com/KIHL-11/language-ai-platform/pull/83) | c89b94bf | 17 | B3 合成词典与从 Library 生成候选，在 B2 后审 |
| [#82](https://github.com/KIHL-11/language-ai-platform/pull/82) | 6082c9ce | 13 | B2 revision 检查、Guided/Listening，在 B1 后审 |
| [#81](https://github.com/KIHL-11/language-ai-platform/pull/81) | dfd243be | 3 | B1 媒体一致性与 outbox worker。运行门控独立审批 |
| #80 / #79 | fe83e4e9 / 584283ed | 0 / 0 | 邮件维护、模拟 WeChat 和账户身份已在 main 有等价实现 |
| [#77](https://github.com/KIHL-11/language-ai-platform/pull/77) | 5f1ebbff | 2 | 多 AI 交接设计。遵循 #115，取文档净差须单独评审工作流影响 |
| #74 / #72 | 3b6c5dc0 / 11a16a2e | 0 / 0 | 浏览器会话、CSRF、账号状态隔离已有等价实现 |
| #70 / #68 | a0742f03 / fd139e9c | 0 / 0 | PG Topic Mock 与双语课程已有等价实现 |
| #61 / #55 | 192acd01 / 059decce | 1 / 1 | 候选审核/SRS、身份与租户底座已有 main 能力。评审残差，禁止重做 |
| [#60](https://github.com/KIHL-11/language-ai-platform/pull/60) | 7ca7c7eb | 9 | DQ-02 7B 导入恢复、provenance、hold READY |
| [#51](https://github.com/KIHL-11/language-ai-platform/pull/51) | b7b69083 | 9 | #49 叠加词典 CI；与当前 foundation workflows 去重 |
| [#50](https://github.com/KIHL-11/language-ai-platform/pull/50) | 9e432339 | 5 | #49 叠加数据质量与选义诊断 |
| [#49](https://github.com/KIHL-11/language-ai-platform/pull/49) | 76bd3dab | 5 | DQ-02 7A 发布准备、READY、遗留回滚与 Mac cutover |

#112 已进入 main。#107/#108 已关闭且未合并（#115 协调记录）。本轮读取了 #115 正文及 #106/#110/#112/#113/#114/#115 评论。未验证自动唤醒，协调用显式刷新。

## #106 单独阅读

`173c8c6b2624accaab6eb77301f9b2a4e570856d` 与 main 分叉点为 `5bb2614b1b92d42dbccd9c25d3066154dc84b820`。分支增加 58 个文件，范围为部署、验证 CI 和文档。应用仍沿用 FastAPI 与 Vite 静态产物。目标是 Caddy 同源 TLS → loopback 单 worker Uvicorn → 私有 RDS 16；媒体用加密 EBS，EC2 ARM64 优先、x86_64 回退，配套 SSM、KMS、SES、DLM 与监控。该 AWS 组合不能作为零费用承诺。

- 信任边界。Uvicorn 仅接受 loopback 代理转发，单 worker 维持进程内邮件限额语义。Caddy 限请求体并加安全响应头。systemd 以专用账户运行、限制能力、仅开放状态和媒体路径写入；root 媒体验证服务逐次检查挂载身份，应用保留 `PrivateDevices`。
- 身份与 secrets。RDS master、迁移 owner、runtime app 分离，预检角色/grant/schema，runtime 不得绕过 RLS。实例角色限本环境 App 参数，SSM SecureString 由 KMS 约束，白名单配置写入 `/run`。维护与日志保留需要 staging 复查。
- 发布与恢复。架构专用 hash locks、RELEASE.json、SHA256 manifest、原子切换，健康失败回退。迁移由 operator 执行并独立恢复演练。二进制回退无法保证数据库兼容，激活前要求旧版本兼容迁移或经验证的恢复计划。
- DEP-01 staging SES IAM 收件人及发件人边界、DEP-02 DB/PITR 与 EBS 共同恢复点监控、DEP-03 缺失/错误媒体卷 fail closed 均有代码与合成测试路径。历史报告记录 cgroup 阻止 `blkid` 和 restart 出错跳过回滚的根因及修复。真实 IAM/SES、挂载和 RPO/RTO 留待授权验证。
- GitHub 对 173c8c6 的 15 个 check runs 均为 success，含双架构和 Terraform/Checkov。与已通过的旧 base 绑定。刷新 base 后重跑。此处是 Codex 架构与安全控制阅读，完整独立安全复核及原生审查状态仍待单独记录。

### 补充安全复核范围

- `network.tf` 仅公开 HTTP/HTTPS，无 SSH。DB ingress 源为 app SG，RDS 禁止公开访问，EC2 要求 IMDSv2。应用实例出站 80/443/587 当前可达任意 IPv4；地区 profile 应逐项列出出站目的，并以关闭网络提取时的合成用例验证边界。该记录属于配置收敛建议。
- `lap-activate` 校验包内 manifest、架构和运行预检。候选发布还需运营侧独立校对可信发布 SHA、制品摘要与 CI run，明确下载和上传的权限边界。包完整性与发布来源分别取证。
- #55 和 #61 的右侧 1 各来自叠加分支的 merge commit（#57 和 #64），去掉 merge commits 后均为 0。比对实际 API/schema 和需要保留的材料后，再由协调者决定 PR 处置。
