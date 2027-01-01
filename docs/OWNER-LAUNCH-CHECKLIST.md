# Owner Launch Checklist — Staging（Phase 9）

图例：

| 列 | 含义 |
|---|---|
| **A** | Agent 可以完成（写代码或文档、隔离环境验证、准备命令） |
| **O** | 需要 Owner 登录或授权 |
| **$** | 会产生费用 |
| **K** | 涉及真实凭据 |
| **P** | 需要独立的生产批准（本清单的 staging 授权**不**覆盖） |

| # | 操作 | A | O | $ | K | P | 说明 |
|---|---|:-:|:-:|:-:|:-:|:-:|---|
| **0** | **Phase 9.0：五个 Required Checks 加 strict**（见文末） | | ✓ | | | | **已完成**（2026-12-11 Owner 配置，ChatGPT 和 Agent 独立核验；阻断已用测试 PR 验证，见文末） |
| 1 | 审阅并合并 Phase 9 Draft PR（deploy/、docs/、deploy-validate.yml） | ✓ 准备 | ✓ 合并授权 | | | | 合并前 CI 必须全绿：IaC、锁文件、x86_64 与 ARM64 的 release 加部署验证 |
| 2 | AWS 账户：MFA、管理员身份、Terraform 状态 bucket | | ✓ | 少量 | ✓ | | 状态 bucket 每月约几美分 |
| 3 | 激活成本分配标签 `Env`、`Project` | | ✓ | | | | 预算按环境过滤依赖它 |
| 4 | 选定 staging 域名（使用已有域名，**不购买**），填写 `env/staging.tfvars` | ✓ 模板 | ✓ 决定 | | | | 包括 `staging.<domain>`、`staging-mail.<domain>`，以及 **`mail_recipient_allowlist`**（staging 测试收件箱，必填，DEP-01） |
| 5 | `terraform plan`（staging） | ✓ 准备 | ✓ 执行 | | ✓ | | 需要 Owner 的 AWS 身份；Agent 审阅 plan 输出 |
| 6 | **`terraform apply`（staging）** | | ✓ | **✓ 约 $59–65/月（估算）** | ✓ | | 创建 EC2、RDS、EBS、KMS、SES 身份、预算、告警 |
| 7 | 确认 SNS 告警订阅；配置 DNS（A、DKIM 的 3 个 CNAME、DMARC） | | ✓ | | | | 如果不使用 Route 53，按 output 手动添加 |
| 8 | SES：DKIM 验证；在 sandbox 中验证 Owner 自己的收件地址（与 `mail_recipient_allowlist` 相同） | | ✓ | | | | **不**申请生产访问；staging 的收件人另由 IAM 白名单限制（runbook §6） |
| 9 | 为 `lap-staging-ses-smtp` 创建 access key → 派生 SMTP 密码 → 写入 SSM | | ✓ | | **✓** | | secret 只进入 SSM，不进入聊天、仓库或日志 |
| 10 | 执行 `create-roles.sql`，交互式设置 `lap_owner`、`lap_app` 的密码 | ✓ 脚本 | ✓ | | **✓** | | 通过 SSM Session Manager 操作；主用户密码从 Secrets Manager 读取 |
| 11 | 把 owner DSN、runtime DSN、`auth_code_key` 写入 SSM | | ✓ | | **✓** | | owner DSN 放在 `/lap/staging/owner/`，实例角色读不到 |
| 12 | 提供或授权导入词典数据（`DICTIONARY_DB_PATH`） | ✓ 导入脚本 | ✓ 数据来源 | 少量存储 | | | 缺少数据时点词查词返回 503 并降级 |
| 13 | 构建 release，上传，`lap-install-host`，编辑 `app.env`（真实域名、`LAP_TLS`） | ✓ | ✓ 授权在 AWS 上执行 | 少量 | | | release 已经过 x86_64 和 ARM64 两种架构的验证 |
| 14 | **staging 迁移到 0014**（`lap-migrate`），先记录 PITR 时间点 | ✓ 命令 | **✓ 授权** | | ✓ owner DSN | | 这是 staging 迁移，**不是**生产迁移 |
| 15 | 启动服务，执行 `lap-healthcheck --full` | ✓ | ✓ 授权 | | | | |
| 16 | **一次真实登录测试**（Owner 自己的已验证地址） | | **✓** | | | | 这是真实邮件，需要单独授权；staging 处于 SES sandbox |
| 17 | 首次恢复演练：静止窗口内的源端基线 → 用 `lap-recovery-point` 选定已完成快照及 T_db → PITR 加 EBS 快照（`lap-prepare-media`）→ 逐 Owner 校验，记录**实测** RPO 和 RTO | ✓ 步骤和脚本 | ✓ 授权 | 少量（临时实例） | ✓ | | G-RESTORE 的证据。在此之前 RPO/RTO 都是 UNVERIFIED |
| 17a | 首次 staging 上的真实环境核对（DEP-01/02/03）：IAM Policy Simulator 中名单外收件人为 explicit deny（不发信）；`LAP/Backup` 指标出现且告警为 OK；EC2 重启后 `/srv/media` 自动挂载、`lap-check-media` 通过 | ✓ 步骤 | ✓ 授权 | | | | 这些项目在 CI 中只能模拟，真实 AWS 结果目前 UNVERIFIED |
| 18 | 在 staging 上执行浏览器验收矩阵（mock AI） | ✓ | ✓ 授权访问 staging | | | | G-BROWSER，见 `docs/BROWSER-ACCEPTANCE-MATRIX.md` |
| 19 | 启用真实 AI 提供方（`AI_MODE` 不再是 mock、OpenAI key） | | ✓ | **✓ 按量** | **✓** | | Realtime 仍然不得自动启动 |
| 20 | Real-Mac 验证（G-REAL-MAC） | ✓ 步骤 | ✓ 设备 | | | | |
| 21 | **Production：apply、SES 生产访问、迁移 0014、上线** | ✓ 准备 | ✓ | ✓ 约 $77–84/月 | ✓ | **✓** | G-DEPLOYMENT，需要独立批准 |
| 22 | staging 拆除（不再需要时） | ✓ 清单 | ✓ 执行 destroy | 停止计费 | ✓ | | 见 runbook §7 |

## Phase 9.0：Required Checks 的手动配置步骤

**现状**（2026-12-10 读取）：Ruleset `main-protection-phase1`（id 27840424）仍然只有三条规则：

| 规则 | 设置 |
|---|---|
| `non_fast_forward` | — |
| `pull_request` | 只允许 merge 方式合并；0 个必需审批 |
| `deletion` | — |

`bypass_actors` 为空。**五个 Required Checks 和 strict 都尚未配置**：本会话执行 `PUT /rulesets/27840424` 返回 HTTP 403（"Write access to this GitHub API path is not permitted through this proxy"）。

**操作方式一：GitHub 网页**
1. 打开仓库 → Settings → Rules → Rulesets → `main-protection-phase1`。
2. 不修改现有的三条规则；Bypass list 保持为空。
3. 勾选 **Require status checks to pass**，然后：
   1. 勾选 **Require branches to be up to date before merging**（strict）；
   2. 点击 "Add checks"，依次添加下面五个名称（必须逐字一致），来源选择 **GitHub Actions**：
      - `Browser E2E gate (0009 + 0014)`
      - `Backup, restore and 0014 rollback drill`
      - `Backend and tenant isolation (merge)`
      - `Frontend regression (merge)`
      - `collection`
4. 保存。

**操作方式二：有管理员权限的终端**

```bash
gh api -X PUT repos/KIHL-11/language-ai-platform/rulesets/27840424 --input deploy/github/ruleset-27840424-required-checks.json
```

JSON：`deploy/github/ruleset-27840424-required-checks.json`：现有三条规则原样保留，只新增 `required_status_checks`，其中 `integration_id: 15368`（GitHub Actions），`strict_required_status_checks_policy: true`。

**2026-12-11 状态**：Owner 已配置，ChatGPT 和 Agent 独立核验（5 个检查、strict=true、全部来源为 GitHub Actions 15368、bypass 为空、原有规则保留）。阻断证据：
- 测试 PR #107（最终 E2E gate 失败，其余 4 项通过）：`mergeable_state=blocked`；检查进行中调用合并 API 返回 HTTP 405 "4 of 5 required status checks have not succeeded"；
- 测试 PR #108（基于旧的 main）：检查进行中调用合并 API 返回 HTTP 405 "5 of 5 required status checks are expected"；5 项全部通过后仍为 `mergeable_state=behind`（strict 要求先更新分支）；
- 两个测试 PR 均已**关闭、未合并**，main 保持 `5bb2614`。

**配置之后让 Agent 验证**：
1. 读取 `rules/branches/main`，确认 5 个检查都在、strict=true、bypass 仍为空。
2. Phase 9 Draft PR 上 5 个检查都出现并通过。
3. 用一个检查失败的测试 PR 验证 `mergeable_state=blocked`，并且合并 API 被拒绝。
4. docs-only PR 能得到全部 5 个检查（触发条件已在 main 上核实：没有路径过滤）。
