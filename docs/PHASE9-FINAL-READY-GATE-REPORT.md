# PHASE9-FINAL-READY-GATE 报告

- PR：#106（**保持 Draft，未合并**）
- 分支：`claude/phase9-deployment-engineering`
- 基线：main `5bb2614`，评审基线 `a6d9fdd`
- 最终代码 HEAD（CI 验证对象）：`d8a4a28`（Phase 9.1 修复后；之后只有本报告的 docs-only 提交，CI 完成后才推送）
- 本轮**没有**：执行 AWS apply、创建付费资源、发送真实邮件、接触真实学习数据、合并任何 PR。

## 0. 结论

| 项目 | 状态 |
|---|---|
| 1. Required Checks 阻断验证 | **完成**：失败的 PR 和过期的 PR 都被阻断；两个测试 PR 已关闭、未合并 |
| 2. DEP-01 / DEP-02 / DEP-03 | **已修复并有回归测试**；真实 AWS 上的执行效果 **UNVERIFIED**（只能在首次 staging 上核对，清单 17a） |
| 3. Codex 独立安全复核 | **阻塞，需要 Owner 操作**：Codex 要求先在 chatgpt.com 为本仓库创建 Codex 环境（§3）。Agent 自审**不能**替代 |
| 4. 最终 HEAD 双架构部署测试和完整 CI | **通过**：`d8a4a28` 上 15/15 个检查成功，含 5 个 Required Checks；x86_64 和 aarch64 的真实 systemd 部署各 63/63（§4） |
| Phase 9.1 部署失败根因 | **已确认并修复**（§4a）：不是缺少环境文件，而是 `PrivateDevices=true` 的 cgroup 设备策略让 `ExecStartPre=+` 的 `blkid` 读不到媒体卷 UUID |
| 5. DQ-02 词典兼容性（只读） | **完成盘点**：没有经过验证的真实候选；Mac 上的词典无法访问，标为 UNVERIFIED；合成数据兼容性已验证；staging 导入计划已准备好（§5） |
| 原生 `security_review` | **null**（未运行，不报告为 PASS） |

额外发现并修复的问题（会影响 DEP-02 告警）：SNS 告警主题原先使用 AWS 托管的 `aws/sns` key。按照 SNS 文档，CloudWatch 告警和 EventBridge **无法**向这种主题发布，所以原有的 4 个告警邮件实际上发不出来。现在改为专用的客户托管 key（只授权这两个服务），并加了主题策略。严重级别建议为 Medium，属于 #106 之前就有的缺陷。

## 1. Required Checks 阻断证据（Ruleset 27840424）

Agent 独立读取的 Ruleset：active；`~DEFAULT_BRANCH`；`bypass_actors=[]`；`non_fast_forward`、`pull_request`（只允许 merge，0 个审批）、`deletion`；`required_status_checks` 共 5 项，strict=true，`do_not_enforce_on_create=false`，来源全部为 `integration_id` 15368。

| 测试 PR | 情况 | 证据 | 处理 |
|---|---|---|---|
| #107 `test/ruleset-probe-failing`（`4070402`，基于 main） | 最终：E2E gate **failure**，其余 4 项 success | `mergeable_state=blocked`；检查进行中调用 `PUT /merge` 返回 HTTP 405 "Repository rule violations found — 4 of 5 required status checks have not succeeded" | **已关闭，merged=false** |
| #108 `test/ruleset-probe-stale`（`7528a62`，基于旧提交 `f28621a`） | 最终：5 项全部 success | `mergeable_state=behind`（strict）；检查进行中调用 `PUT /merge` 返回 HTTP 405 "5 of 5 required status checks are expected" | **已关闭，merged=false** |

main 始终保持 `5bb2614`。合并 API 只在预期会被拒绝的状态下调用过；两次都被拒绝，没有产生任何合并。

## 2. DEP 修复

### DEP-03 — 媒体卷 fail-closed（提交 `54b5f67`）

**复现**（`a6d9fdd`）：
- cloud-init 以 `nofail` 挂载，unit 没有任何挂载依赖；
- 卷缺失时应用照常启动；
- `/srv/media` 是根盘上属于 `lap` 的 0750 目录，媒体会写进根盘。

**修复**：
- `deploy/host/bin/lap-prepare-media`（cloud-init 通过 Terraform `file()` 原样嵌入，已核对渲染结果逐字节一致；恢复时手动调用）：
  - 只格式化**没有任何签名**的设备，并且仅限本机从未记录过媒体卷；
  - 拒绝其他文件系统、非 `lapmedia` 标签、其他环境的卷（`.lap-media` 标记）、UUID 与记录不符的卷，以及已有媒体的主机上出现的空白卷；
  - 快照恢复出的卷 UUID 相同、设备名不同，予以接受；
  - 空挂载点为 root:root 0000；
  - 写入 `/etc/language-ai/media.env`。
- `deploy/host/bin/lap-check-media`：检查挂载点、设备、ext4/`lapmedia`/UUID、读写挂载和环境标记。调用方：
  - `language-ai-media-check.service`（独立 root oneshot，`language-ai.service` 以 `Requires=`/`After=` 依赖它，每次启动重新运行），另加 `RequiresMountsFor=/srv/media`；
  - `lap-activate`（切换前，拒绝时 current 不变）；
  - `lap-healthcheck`（新增检查项）。

**测试**：
- `deploy/scripts/test-media-volume.sh`：本地 **31/31**（x86_64，真实 loop 设备 ext4），CI 中两种架构都运行；
- `validate-deployment.sh`：应用运行在 loop 设备上的真实 ext4 媒体卷上，新增以下场景：
  - 运行中被卸载 → 健康检查失败；
  - 重启 → 先自动挂回记录的卷；
  - 停止 mount unit → 应用随之停止；
  - 冷启动 → 先挂载再启动（模拟开机顺序）；
  - 设备缺失 → 拒绝启动、拒绝激活，根盘保持封闭；
  - 错误的卷 → 拒绝启动、拒绝激活，健康检查失败；
  - 空白卷 → 不格式化；
  - 原卷重新接上 → 接受，内容完整。
- direct 模式本地 **54/54**（x86_64）；systemd 模式由 CI 在两种架构上运行（§4）。

**UNVERIFIED**：真实 EC2 重启、nvme by-id 设备名、真实 EBS 快照恢复后的 UUID 行为（首次 staging 时核对）。

### DEP-01 — SES staging 收件人隔离（提交 `d3a487e`）

**复现**：
- 策略只有 `ses:FromAddress` 一个条件；
- SES 的 sandbox 状态按账户 + Region 生效（AWS 文档），production 获得生产访问后，staging 就没有任何收件人限制。

**修复**（`deploy/terraform/iam.tf`、`variables.tf`）：
- Allow 的条件：From = 本环境地址，**每个**收件人（`ses:Recipients`，包括 To/Cc/Bcc）在白名单中（`ForAllValues:StringLike`），并且这个键必须存在（`Null: false`，按 IAM 文档避免空集合时条件恒真）；
- 显式 Deny：任一收件人不在名单中（`ForAnyValue:StringNotLike`，覆盖混合收件人），或者没有收件人；显式 Deny 也压过日后附加的任何更宽的策略；
- `mail_recipient_allowlist` 的校验：
  - `nullable=false`；
  - staging 必须非空，production 必须为空；
  - 只能是精确的小写地址（不允许 `*` 和 `?`）；
  - 不可重复。
- staging 首发仍保持 sandbox（双重限制）。

**测试**（不发邮件，不调用 AWS）：
- `terraform test`（模拟 provider）中 DEP-01 的 **8 个 run** 全部通过：staging 策略内容、production 只有 From 限制，以及空、null、`*`、`?`、大写、production 带名单 → 都被拒绝；
- `deploy/scripts/test_ses_policy.py`：对 Terraform 实际渲染的策略按 AWS 文档的 IAM 语义建模，**18/18**：
  - 正向：单个收件人、全部在名单中；
  - 反向：未授权收件人、混合收件人、Bcc、无收件人、空列表、大小写变体、相似域名、错误 From、缺少 From、SendEmail；
  - 名单为空时全部拒绝；
  - production 正反各一项；
  - 另有 3 个 AWS 文档示例，用于自检模型本身。
- Checkov：0 个失败。

**UNVERIFIED**：AWS 的真实执行效果。首次 staging 时用 IAM Policy Simulator 核对（不发信）。账户隔离作为替代方案，由 Owner 决定。

### DEP-02 — DLM 调度与 RPO（提交 `792b024`）

**复现**：
- AWS 文档：DLM "subsequent snapshot creation operations start **within one hour** of their scheduled time"；
- 两个计划每小时各一次、相差 30 分钟，最坏情况下相邻两次快照的开始时间相隔约 90 分钟；
- 因此 runbook 中"最坏约 32 min"的说法**没有依据，已撤回**，改为 UNVERIFIED。

**修复**：
- 保留 DLM 的计划和长期保留。评估过精确调度（EventBridge Scheduler 直接调用 `CreateSnapshot`），但它需要另行实现保留和清理，交由 Owner 决定；
- `deploy/host/bin/lap-recovery-point`，由 `language-ai-backup-check.timer` 每 5 分钟运行：
  - 只把状态为 completed 的快照当作恢复点，按 StartTime 排序；
  - 与 RDS 恢复窗口配对（T_db = Ts − 2 min，数据库日志滞后时退回到更早的快照）；
  - 发布 `LAP/Backup` 指标。
- 告警（没有数据也算告警）：
  - 综合恢复点 > 1 h、数据库恢复点滞后 > 15 min、无有效配对、24 小时内有失败快照、pending 超过 2 h；
  - DLM `SnapshotsCreateFailed`，以及连续 2 小时 `SnapshotsCreateCompleted` < 1；
  - EventBridge：媒体卷 `createSnapshot` 失败。
- 实例角色新增权限：`ec2:DescribeSnapshots`、本环境数据库的 `Describe*`、只限 `LAP/Backup` 命名空间的 `PutMetricData`；
- 告警主题改为客户托管 key（见 §0）。

**一致性依据**（代码核实，`backend/services/library/postgres.py`）：
- 写入顺序：fsync 加原子 rename，然后才提交 READY；
- 替换使用新的 key，旧对象进入 outbox；
- 删除只写 outbox，从不 unlink；
- 物理删除只能由冻结中的 B1 worker 执行，启用它之前的前置条件已写入 runbook §4；
- 演练采用"静止窗口"内的源端基线（runbook §5 第 0 步）。

**测试**：
- `deploy/scripts/test_recovery_point.py`：**15/15**，覆盖准时、延迟（75 min → 告警）、边界值（3600 s 包含在内）、失败（告警，并退回上一个快照配对）、24 小时前的失败、缺失、乱序（5 种随机顺序）、长时间 pending、数据库滞后（改用更早的快照）、恢复窗口外、没有数据库恢复点、其他环境的快照、未来时间的快照、时间格式和 CLI 退出码；
- `terraform test` 中 `backup_monitoring` 1 个 run：告警阈值、没有数据也算告警、事件规则针对本环境的卷、主题使用客户托管 key、key 授权给 CloudWatch 和 EventBridge。已做变异测试：改回 `aws/sns` 后断言失败。

**明确不声称**：真实 AWS 的 RPO 或 RTO 已达标。合成测试只证明逻辑；真实数值只能来自 staging 恢复演练（清单 17）。

## 3. Codex 独立安全复核：阻塞

- 请求：#106 评论 7630206303（`@codex review` 和 `@codex security review`，基于 `a6d9fdd`）。
- 回复：`chatgpt-codex-connector[bot]`（7630210110）："To use Codex here, create an environment for this repo"，链接 `https://chatgpt.com/codex/cloud/settings/environments`。
- 这是 Owner 的 ChatGPT/Codex 账户里的 **Codex Cloud 环境**，不是 GitHub 仓库设置。Agent 没有这个账户的访问权限，因此**无法自行解决**。
- **需要 Owner 操作**：在 chatgpt.com → Codex → Settings → Environments 中为 `KIHL-11/language-ai-platform` 创建环境（不需要任何密钥：复核是只读的）。然后在 #106 上针对最终 HEAD 重新发起 `@codex review` 和 `@codex security review`（Agent 可以代发，评论文本见 §7）。
- 在此之前，Codex 复核 = **未完成**；原生 `security_review` = **null**。Agent 自审不能替代。

## 4. 最终 HEAD 的 CI

提交 `d8a4a28c287c946be326915cad98c2f6366b6578`（GitHub 签名验证：`verified=true`，`reason=valid`）。CI 运行期间没有推送任何提交。

| 检查 | 结果 |
|---|---|
| Required：`collection` | success |
| Required：`Backend and tenant isolation (merge)` | success |
| Required：`Frontend regression (merge)` | success |
| Required：`Browser E2E gate (0009 + 0014)` | success |
| Required：`Backup, restore and 0014 rollback drill` | success |
| `Release + deployment (x86_64)` | success：backend 1053 passed / 9 skipped；`test-media-volume` 31/0；`validate-deployment`（systemd）63/0 |
| `Release + deployment (aarch64)` | success：backend 1053 passed / 9 skipped；`test-media-volume` 31/0；`validate-deployment`（systemd）63/0 |
| `Terraform validate + Checkov` | success：`terraform test` 9/0（DEP-01、DEP-02）；`test_ses_policy` 18/0；`test_recovery_point` 15 OK；Checkov 178 通过 / 0 失败 / 0 跳过 |
| 其余（head 变体、chromium 0009/0014、lockfiles、候选解析） | success |

五个 workflow 的运行：Deployment validation 48981090642、Phase 8 cloud foundation 48981090594、Browser E2E gate 48981090713、Chromium E2E 48981090738、backup drill 48981090588（均为 success）。

## 4a. Phase 9.1：部署失败的根因和修复

**现象**（`618a4f9`，两种架构）：`language-ai.service` 从未启动；被截断的 journal 只显示重启循环中的 `Failed to load environment files`。

**诊断**（`9b54e0f`，只输出路径、元数据和存在性，不输出内容）：

- 三个 EnvironmentFile 在首次启动时都存在：`common.env` root:root 0644（release 符号链接解析正常）、`app.env` root:root 0644、`secrets.env` root:lap 0640；`/run/language-ai` root:lap 0750。
- 首次启动的第一条错误是 `lap-check-media: FAIL: /srv/media filesystem UUID ? is not the recorded … (wrong volume)`。
- 同一检查在 unit 之外（`lap-activate`）通过：`media ok`。

**根因**：`PrivateDevices=true` 除了命名空间外，还给**整个 unit 的 cgroup** 设置设备策略（`DevicePolicy=closed`）。`ExecStartPre=+` 只取消单个进程的沙箱，取消不了 cgroup 策略，所以 `blkid -p` 打不开块设备，UUID 为空，检查每次都 fail-closed。

**次生问题**：

1. `lap-activate` 在 `set -e` 下，`systemctl restart` 失败会直接退出，跳过回滚，`current` 留在新 release 上。测试随后删除了这个 release，于是出现后续的 `Failed to load environment files`，这就是重启循环里那些消息的来源。环境文件本身没有缺失。
2. `test-media-volume.sh` 创建的 `lap` 用户的 home 与 cloud-init 不一致（一致性问题，不是根因）。

**修复**（保持 DEP-03 fail-closed，环境文件仍然是必需的）：

- 新增 `language-ai-media-check.service`：root oneshot，不设 `RemainAfterExit`，只运行 `lap-check-media`。`language-ai.service` 通过 `Requires=`/`After=` 依赖它，所以每次启动和每次自动重启前都会重新检查；检查失败时应用以 `dependency` 结果拒绝启动（CI 已验证）。
- 该 unit 不使用挂载命名空间选项：`ProtectSystem=strict` 会让 `/srv/media` 显示为只读，读写检查因此失败（`da5fa66` 上发现，`7507b24` 修复）。保留 `NoNewPrivileges` 和 `PrivateNetwork`。
- 应用 unit 的 `PrivateDevices=true` 和全部沙箱保持不变。
- `lap-activate`：重启失败时记录日志后继续执行健康检查和回滚。新增测试“failed restart is rolled back to the previous release”，两种架构均通过。
- 测试脚本自身的三个缺陷已修复：回滚的健康超时、`bash -c` 内 `pgrep -f` 匹配到自身、缺少 runtime DSN。

**环境恢复**：上一轮在共享会话文件系统上把 systemd 作为 PID 1 运行，清空了 `/tmp`（包括签名辅助程序）。容器重启后签名恢复。所有提交都是签名提交，GitHub 验证结果为 `verified`。

- 因为重启发生在指令之前，所以“重启前导出补丁”的顺序无法执行。
- 重启后导出了补丁和 SHA-256，扫描无密钥，并在 `618a4f9` 的干净 worktree 上 `git apply --check` 后得到相同的 diff。
- 之后的 systemd 测试只在 GitHub 托管的一次性 VM 上运行。

## 5. DQ-02 词典迁移准备度（只读）

| 来源 | 状态 | 内容 | 真实候选与证据 |
|---|---|---|---|
| #49 Phase 7A（`76bd3da`，Draft，基于 main 较早的提交） | 开放、未合并 | 迁移自动化：release 准备、READY 校验、遗留回滚 release、macOS cutover 工具、学习数据哈希保护；33 个文件 | PR 正文：云端合成测试报告通过（agent 报告，**没有 GitHub CI**）；**真实 Mac 验证：NOT DONE；cutover：NOT DONE** |
| #60 Phase 7B（`7ca7c7e`，基于 #49） | 开放、未合并 | importer 恢复规则、`translation_provenance` 表、`--withhold-ready` 评估构建、四方对比 | 云端合成测试；**不写 READY，不做 cutover** |
| #50（`9e43233`，基于 #49） | 开放、未合并 | 数据质量与上下文选义分离的分析工具 | 只有分析工具 |

- 三个分支都基于 main 较早的提交（7B 与 main 的合并基为 `234f058`，之后 main 又有 143 个提交）。三个 PR 都没有评论、没有构建产物。
- **没有已验证的真实候选**：仓库里只有 `DICTIONARY-BUILD-MANIFEST-v1.example.json`，其中 `example_only=true`、哈希是占位符、`license.verified=false`。
- **许可证**：示例中写的是 CC BY-SA 4.0（Wiktionary/Kaikki），但标注为**未核实**。必须按版本逐一核实，不能沿用历史标签。
- **Mac 上的现有词典**：不可访问（本会话连接的 Mac 没有重新连上；也不应访问个人数据）→ 大小、哈希、完整性、许可证全部 **UNVERIFIED**。

**合成数据兼容性**（只用 #49/#60 测试中的 fixture 和临时文件，不修改仓库、不联网）：

| 构建者 | integrity_check | 外键违例 | schema_version | 表 | main 运行时经 `DICTIONARY_DB_PATH` 查询 |
|---|---|---|---|---|---|
| main 的 importer | ok | 0 | 1 | 6 张 | en get/bank/houses→house，de kommen/Haus：都命中；不同版本的行被拒绝（0） |
| #60（7B）的 importer | ok | 0 | 1 | 7 张（多一张 `translation_provenance`） | 结果相同：**main 的读取方兼容** |

用 main 的 builder 建立的 forms Sidecar 在两个库上都可用。

**发现**：Sidecar 记录词典的绝对路径。经 bind mount 访问同一文件时，forms 查询结果为 `index_stale`（已复现；核心查词不受影响）。Cloud 的默认路径 `backend/storage/` 在服务里正是 BindPaths 绑定路径，所以 staging **必须**把词典放到宿主机和服务路径相同的位置（runbook 步骤 9 已更新）。

**Staging 导入计划**（合成或经批准的数据；不复制生产词典，不做真实 Mac cutover，不做新的 importer 功能）：
1. Owner 决定数据来源，二选一：
   - (a) 合成 fixture，只用于验证流水线；
   - (b) 经 Owner 批准，下载 Kaikki 的 EN/DE 数据，并逐版核实许可证。
2. 在 staging 实例上，以 main 的 importer 构建到 `/var/lib/language-ai/dictionary/releases/<build_id>/dictionary.sqlite3`（目录名先定好，之后永不改名），再用 main 的 builder 构建同目录下的 `forms.sqlite3`。
3. 校验：`integrity_check`、`foreign_key_check`、`schema_version=1`、条目数；记录 SHA-256 和大小。
4. 在 `app.env` 中把 `DICTIONARY_DB_PATH` 和 `DICTIONARY_FORMS_INDEX_PATH` 指向 `/var/lib/language-ai/dictionary/current/…`（`current` 为指向该 release 的符号链接）；重启服务（查词有缓存）。
5. 冒烟：EN/DE 查词，forms 状态为 `available`，缺少词典时返回 503。
6. #49/#60 的 READY 和 cutover 工具链在评审和真实 Mac 验收前**不使用**。

## 6. 验证汇总（本轮）

| 测试 | 环境 | 结果 |
|---|---|---|
| `test-media-volume.sh` | 本地 x86_64（root，loop 设备） | 31/31 |
| `validate-deployment.sh direct` | 本地 x86_64，PostgreSQL 16 | 54/54（应用 RSS 112 MB） |
| `terraform test` | 本地 Terraform 1.17.3，模拟 provider | 9/9 |
| `test_ses_policy.py` | 本地 | 18/18 |
| `test_recovery_point.py` | 本地 | 15/15 |
| `terraform fmt -check`、`validate` | 本地 | 通过 |
| Checkov | 本地 | 178 通过 / 0 失败 |
| actionlint | 本地 | 通过 |
| shellcheck（`-S warning`，新增和修改的脚本） | 本地 | 只有一条既有的 SC2034（未使用的循环变量） |
| CI（双架构 systemd 等） | GitHub Actions | 见 §4 |

本轮没有修改任何应用代码（`backend/`、`frontend/` 未改动），所以没有重新运行 backend 的完整测试；CI 中的完整套件见 §4。

## 7. 下一步

1. **Owner**：创建 Codex 环境（§3）。之后 Agent 在 #106 上针对最终 HEAD 发送：

   ```
   @codex review
   @codex security review
   Delta since a6d9fdd: DEP-01 (iam.tf SES recipients), DEP-02 (lap-recovery-point, monitoring.tf, kms.tf alerts key), DEP-03 (lap-prepare-media, lap-check-media, language-ai-media-check.service, language-ai.service, lap-activate rollback on failed restart). Final HEAD d8a4a28. Report High/Medium only.
   ```

2. Owner 已决定（Phase 9.1）：DEP-01 保留 staging IAM 收件人白名单；DEP-02 保留现有 DLM 调度，并依靠恢复点监控。
3. 首次 staging（需授权）：执行清单 17、17a，记录实测的 RPO/RTO，以及 DEP-01/03 在真实 AWS 上的结果。
4. DQ-02：Owner 选择数据来源（§5 第 1 步）；在 #49 和 #60 完成评审和真实 Mac 验收之前，保持 Draft。
5. 测试分支 `test/ruleset-probe-failing` 和 `test/ruleset-probe-stale` 仍然存在，可以由 Owner 授权后删除。
