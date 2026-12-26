# AWS Staging 部署操作手册 — Frankfurt（eu-central-1）

状态：**操作手册，尚未执行**。本轮没有创建资源、没有购买、没有部署。每一步都标明执行人和所需授权（汇总见 `OWNER-LAUNCH-CHECKLIST.md`）。

Owner 决策：
- 首发：单实例 EC2、RDS PostgreSQL 16、EBS 媒体卷、SES；
- 不开发 0015；数据库依赖平台物理备份和 PITR；
- 数据库 RPO ≤ 15 min，数据库 + 媒体综合 RPO ≤ 1 h，RTO ≤ 4 h；
- RDS 备份保留 **35 天**。

基础设施代码：`deploy/terraform`（`env/staging.tfvars`）。主机层：`deploy/host`。

价格来源：AWS 官方价格数据（`b0.p.awsstatic.com/pricing/2.0`，发布于 2026-11-27）和官方定价页（2026-12-07 抓取）。未核实的数字标为"估算"。

---

## 0. 前置（Owner）

1. **AWS 账户**：开启 MFA；root 不日常使用；建立一个管理员 IAM 身份（IAM Identity Center），用于执行 Terraform。
2. **Terraform 状态**：
   - 建一个 S3 bucket `lap-tfstate-<account>-euc1`：开启版本控制、SSE-KMS、Block Public Access；
   - 在 `deploy/terraform/versions.tf` 中添加 `backend "s3" { use_lockfile = true }`；
   - **状态文件不得提交到 Git**。
3. **域名**：使用 Owner 已有的域名，**不购买**。决定 `staging.<domain>`，以及 staging 专用的发信域 `staging-mail.<domain>`。
4. **成本分配标签**：在 Billing → Cost allocation tags 中激活 `Env` 和 `Project`，预算才能按环境过滤。

## 1. 架构（staging）

```
Internet ─443/80─> EIP ─> EC2 t4g.medium (Ubuntu 24.04 ARM64, public subnet, IMDSv2)
                          ├─ Caddy :443 (Let's Encrypt) ─> uvicorn 127.0.0.1:8000 (--workers 1, user lap)
                          ├─ EBS gp3 30 GiB root (KMS)   ├─ EBS gp3 20 GiB /srv/media (KMS, DLM snapshots)
                          └─5432 (sg-app → sg-db only)─> RDS PostgreSQL 16 db.t4g.micro, private subnets, KMS,
                                                          rds.force_ssl=1, PITR 35 days
Egress: 443 (SSM/S3/apt/ACME/AI APIs), 80 (apt/ACME), 587 (SES SMTP), 5432 (sg-db only). No SSH: SSM Session Manager.
```

| 组件 | 设置（`terraform/`） |
|---|---|
| 网络 | 每个环境一个 VPC，`10.20.0.0/16`。EC2 在公有子网；RDS 在两个私有子网（只有本地路由，不通公网）。不使用 NAT Gateway。默认安全组拒绝一切 |
| 安全组 | `sg-app`：入站 443/80，出站 443/80/587，以及到 `sg-db` 的 5432。`sg-db`：入站只接受来自 `sg-app` 的 5432。**不开放 22** |
| EC2 | `t4g.medium`（4 GiB；CI 实测：CPU 版 torch，导入全部 ML 库后的峰值 RSS 在 aarch64 上为 533 MB、在 x86_64 上为 550 MB，尚未加载模型；完成部署验证后应用进程约 115 MB）、Ubuntu 24.04、只允许 IMDSv2、EBS 优化、根卷 30 GiB（KMS）、2 GiB swap |
| 媒体 | 独立 EBS gp3 20 GiB（KMS）挂载到 `/srv/media`（`CLOUD_MEDIA_ROOT`），由 `lap-prepare-media` 准备（见 §4a，DEP-03）：只格式化**没有任何签名**的设备，并且仅限本机从未记录过媒体卷的情况；按 UUID 挂载（`nofail`，便于诊断）；记录卷标识。服务 `RequiresMountsFor=/srv/media`，`ExecStartPre` 执行 `lap-check-media`，卷缺失或不对时**拒绝启动**，不会写入根盘 |
| RDS | PostgreSQL 16、`db.t4g.micro`、单 AZ、gp3 20 GiB（自动扩容到 100）、KMS、`rds.force_ssl=1`、不可公网访问、主用户密码由 RDS 托管（Secrets Manager）、保留 **35 天**、开启日志导出（KMS 加密，保留 30 天） |
| KMS | 每个环境一把 CMK，开启轮换。用于 RDS、EBS 和快照、SSM SecureString、release bucket、RDS 日志组 |
| IAM | 实例角色：SSM Core、CloudWatch Agent；只能读 `/lap/staging/app/*`；只能经由 SSM 和 S3 使用本环境 key 的 `kms:Decrypt`；只读 release bucket；恢复点监控所需的只读调用（`ec2:DescribeSnapshots`，本环境 RDS 的 `Describe*`）和只限 `LAP/Backup` 命名空间的 `cloudwatch:PutMetricData`。**不能读取 `/lap/staging/owner/*`**，不能管理 RDS、IAM 或 EC2 |
| SES | staging 专用身份 `staging-mail.<domain>`（Easy DKIM）；账户**保持 sandbox**（只能发给已验证地址，每 24 小时 200 封）。SMTP 用户 `lap-staging-ses-smtp` 只能 `ses:SendRawEmail`，只能以 `ses:FromAddress` = staging 发件地址发信，并且**每个收件人**都必须在 `mail_recipient_allowlist` 中（IAM `ses:Recipients`，不依赖 sandbox，见 §6，DEP-01） |
| 监控 | SNS（发到 Owner 邮箱，主题使用专用 CMK：CloudWatch 告警和 EventBridge 无法向 `aws/sns` 托管 key 加密的主题发布）告警：EC2 系统检查失败时自动 recover，实例检查失败时自动 reboot；RDS 剩余存储 < 2 GiB；内存 > 85%（CloudWatch Agent，没有数据也算告警）；**备份**（§4，DEP-02）：综合恢复点 > 1 h、数据库恢复点滞后 > 15 min、无有效配对、快照失败或长时间 pending（没有数据也算告警），DLM 失败和 2 小时无完成快照，媒体卷快照失败事件 |
| 预算 | `lap-staging-monthly` $70：实际花费达到 50/80/100% 以及预测超过 100% 时发邮件 |

## 2. 月度成本明细（USD，按 730 小时，不含税）

| 资源 | 单价（官方） | Staging |
|---|---|---|
| EC2 t4g.medium | $0.0384/h | 28.03 |
| EBS gp3 根卷 30 GiB | $0.0952/GB-月 | 2.86 |
| EBS gp3 媒体卷 20 GiB | $0.0952/GB-月 | 1.90 |
| EBS 快照（增量，估算 5 GiB） | $0.054/GB-月 | 0.27 |
| 公网 IPv4（EIP） | $0.005/h | 3.65 |
| RDS db.t4g.micro 单 AZ | $0.019/h | 13.87 |
| RDS gp3 20 GiB | $0.137/GB-月 | 2.74 |
| RDS 备份存储（35 天） | 不超过数据库存储 100% 的部分免费 | 0（超出时估算 $0–3） |
| KMS CMK（数据 key + 告警主题 key） | $1/key-月 | 2.00 |
| RDS 主用户密码（Secrets Manager） | $0.40/secret-月 | 0.40 |
| SSM Parameter Store（standard） | 不额外收费 | 0 |
| Route 53 hosted zone（如果使用） | $0.50/zone-月 | 0.50 |
| SES Essentials | $0.16 / 1000 封 | 约 0（sandbox） |
| CloudWatch（约 11 个告警、6 个 `LAP/Backup` 自定义指标、RDS 日志、Agent 指标） | 按量（**估算**，本轮未重新核价） | 3–6 |
| S3 release bucket（约 1–2 GB） | $0.0245/GB-月 | 约 0.05 |
| 数据出站 | **未核实**（小流量估算） | 0–2 |
| **合计** | | **约 $59–65/月**（估算） |

staging 不使用时可以停止 EC2 和 RDS（RDS 最多停 7 天后会自动启动），只保留存储和 EIP 的费用，约 $10–12/月。

## 3. 执行步骤（staging）

| # | 步骤 | 执行人 | 费用 | 凭据 |
|---|---|---|---|---|
| 1 | 填写 `env/staging.tfvars`（域名、发信地址、**`mail_recipient_allowlist`**：staging 测试收件箱，必填、精确地址、不可为空；告警邮箱），`terraform plan`，由 Owner 审阅 | Agent 准备，Owner 执行 plan | 否 | Owner 的 AWS 管理员身份 |
| 2 | `terraform apply -var-file=env/staging.tfvars` | **Owner** | **是** | 同上 |
| 3 | 确认 SNS 订阅邮件；配置 DNS 记录：如果设置了 `route53_zone_id` 则自动创建，否则按 output `dns_records_to_create` 手动添加（A、DKIM 的 3 个 CNAME、DMARC） | Owner | 否 | 域名 DNS |
| 4 | **SES**：DKIM 验证通过后，在 sandbox 中验证 1–2 个 Owner 自己的收件地址（与 `mail_recipient_allowlist` 相同）；**不申请生产访问** | Owner | 否 | — |
| 5 | **SMTP 凭据**：为 `lap-staging-ses-smtp` 创建 access key，按 AWS 文档派生 SMTP 密码，然后 `aws ssm put-parameter --type SecureString --key-id alias/lap-staging --name /lap/staging/app/smtp_password` 和 `.../smtp_username`。**access key 的 secret 不落地保存** | **Owner** | 否 | **真实凭据** |
| 6 | **数据库角色**：通过 SSM Session Manager 登录实例，从 Secrets Manager 取出主用户密码，用 `psql`（`sslmode=verify-full`，配合 RDS CA bundle）执行 `deploy/host/sql/create-roles.sql`，再交互式执行 `\password lap_owner`，以及 `ALTER ROLE lap_app LOGIN` 加 `\password lap_app` | Owner（或经 Owner 授权的操作员） | 否 | **真实凭据** |
| 7 | 把 owner DSN 写入 `/lap/staging/owner/database_url`，runtime DSN 写入 `/lap/staging/app/runtime_database_url`，`auth_code_key`（`openssl rand -hex 32`）写入 `/lap/staging/app/auth_code_key` | Owner | 否 | **真实凭据** |
| 8 | 构建 release（CI 或实例上运行 `build-release.sh`），上传到 release bucket，在实例上解压，执行 `lap-install-host <release> staging`；编辑 `/etc/language-ai/app.env`，填入真实域名和 `LAP_TLS=<Owner 邮箱>` | Agent 准备，Owner 授权执行 | 存储费用极少 | — |
| 9 | **词典数据**（DQ-02，计划见 `PHASE9-FINAL-READY-GATE-REPORT.md` §5）：Cloud 模式下的点词查词需要 `DICTIONARY_DB_PATH` 指向的 SQLite。**不要使用默认路径**（`backend/storage/`，服务里是 BindPaths 绑定路径）：forms Sidecar 记录词典的绝对路径，经绑定路径访问时会判定为 `index_stale`（已复现）。应在 `/etc/language-ai/app.env` 中设置 `DICTIONARY_DB_PATH=/var/lib/language-ai/dictionary/current/dictionary.sqlite3` 和 `DICTIONARY_FORMS_INDEX_PATH=/var/lib/language-ai/dictionary/current/forms.sqlite3`（宿主机和服务看到的路径相同）。数据由 Owner 提供或授权导入，许可证需逐版核实。缺少数据时接口返回 503，界面降级 | Owner | 否 | — |
| 10 | **迁移**：记录 RDS `LatestRestorableTime` → `lap-migrate plan --target 0014` → `apply --target 0014 --yes` → 以 owner 身份执行 `grant-runtime` | 操作员，需 **Owner 授权**（staging 迁移） | 否 | owner DSN |
| 11 | `systemctl start language-ai-secrets language-ai caddy` → `lap-healthcheck --full` | 操作员 | 否 | — |
| 12 | 冒烟：Owner 用自己已验证的地址做 **1 次**真实登录（这是**真实邮件**，需要单独授权）；之后访问 Library、Study Bank、重启后会话保持 | **Owner** | 否 | 真实邮件 |
| 13 | 首次恢复演练（§5），记录实测 RPO 和 RTO | 操作员，需 Owner 授权 | 演练期间有少量临时实例费用 | — |

## 4. 备份与 RPO（DEP-02）

目标（Owner 决策，是**目标而不是实测结果**）：数据库 RPO ≤ 15 min，综合 RPO ≤ 1 h，RTO ≤ 4 h。

| 对象 | 机制 | RPO |
|---|---|---|
| 数据库 | RDS 自动备份与 PITR，保留 **35 天**；事务日志每 **5 分钟**上传到 S3（AWS 文档）；production 额外把自动备份复制到 `eu-west-1` | 目标 ≤ 15 min，**UNVERIFIED**（由 `DbRestoreLagSeconds` 告警监控） |
| 媒体 | DLM 计划：`half-hourly-a`（每小时 :00）和 `half-hourly-b`（每小时 :30），保留 48 份；`daily` 保留 35 天（production 额外复制到 DR Region）。快照沿用卷的 KMS 加密 | **UNVERIFIED**：AWS 文档说明 DLM 每次运行只保证在计划时间后**一小时内**开始，所以这是"每 30 分钟一次的计划"，不是保证。两次运行都延迟时，相邻快照最多可相隔约 1.5 h |
| 综合（数据库 + 媒体） | 选定**已完成**的媒体快照 S（开始时间 Ts），数据库 PITR 到 **Ts − 2 min** | 目标 ≤ 1 h，**UNVERIFIED**。之前"最坏约 32 min"的说法没有依据，已撤回 |

**评估：精确调度**。DLM 和 AWS Backup 都只有"一小时内开始"这样的窗口。要做到分钟级的精确调度，可以改用 EventBridge Scheduler 在固定时间直接调用 `ec2:CreateSnapshot`（不需要写代码），但这样快照的保留和清理要另外实现，也不再由 DLM 管理。本轮**不改变**调度方式（保留 DLM 的长期保留），改为**测量并告警实际存在的恢复点**。是否改用精确调度由 Owner 决定。

**测量与告警**：实例上的 `language-ai-backup-check.timer` 每 5 分钟运行一次 `lap-recovery-point --collect --publish`：
- 读取本环境 `SnapshotGroup` 标签的快照，以及 RDS 的 `LatestRestorableTime` 和恢复窗口；
- 只把状态为 `completed` 的快照当作恢复点，按 **StartTime** 排序，与列出顺序和完成顺序无关；
- 配对：取最新的、满足 `Ts − 2 min` 落在 RDS 恢复窗口内的快照。数据库日志滞后时，自动改用更早的快照；
- 发布到 CloudWatch `LAP/Backup`（维度 `Env`）：`CombinedRecoveryPointAgeSeconds`、`MediaRecoveryPointAgeSeconds`、`DbRestoreLagSeconds`、`RecoveryPairValid`、`FailedSnapshots24h`、`StalePendingSnapshots`。

告警（`monitoring.tf`，**没有数据也算告警**，所以监控自身停止也会报警）：
- 综合恢复点 > 3600 s；
- 数据库恢复点滞后 > 900 s；
- 没有有效配对；
- 24 小时内有失败的快照；
- 有快照 pending 超过 2 h；
- 另有 DLM 指标告警：`SnapshotsCreateFailed` ≥ 1，以及连续 2 小时 `SnapshotsCreateCompleted` < 1；
- 另有 EventBridge 规则：本环境媒体卷的 `createSnapshot` 结果为 `failed` 时直接告警。

配对和告警逻辑由 `deploy/scripts/test_recovery_point.py` 用合成数据验证（准时、延迟、失败、缺失、乱序、长时间 pending、数据库滞后、恢复窗口边界）。这只证明逻辑，**不证明真实 AWS 的 RPO/RTO**；真实数值只能来自 §5 的演练。

**一致性依据**（代码：`backend/services/library/postgres.py`）：
1. **写入**：`put_audio_for_owner` 先写对象、fsync、原子 rename 并 fsync 目录，然后才提交标记 READY 的事务。所以在 T_db 之前提交的每条 READY 行，它引用的对象在 Ts 时一定已经落盘；EBS 快照是开始时刻的崩溃一致视图。
2. **替换**：替换音频时使用**新的** object key；旧对象在同一事务中写入 `cloud_media_cleanup_outbox`（pending），**不删除**。
3. **删除**：删除条目只写 outbox 行，请求路径**从不 unlink**。物理删除只能由清理 worker 执行，而 B1 worker **保持禁用**（冻结）。
4. 因此，只要 worker 保持禁用，T_db（≤ Ts）时任何 READY 行引用的对象在快照中都存在。快照中多出来的未引用对象（例如 T_db 之后才提交的上传，或已退役的对象）允许存在，只计数，不删除。
5. **启用 worker 前的前置条件**（需 Owner 单独批准）：worker 只能删除退役时间早于"当前时间 − 最长配对距离 − 时钟误差"的对象（建议宽限 ≥ 24 h），否则恢复出的数据库可能引用快照中已被删除的对象。启用前必须重新评审这一节。
6. 媒体卷本身由 §4a 保证是正确的卷；应用不会在缺卷时写入根盘，所以快照里不会缺少写到别处的文件。

## 4a. 媒体卷防护（DEP-03）

- `lap-prepare-media <device> <env>`（cloud-init 调用，恢复时手动调用）：
  - 只在设备**没有任何签名**、并且本机从未记录过媒体卷（不存在 `/etc/language-ai/media.env`）时才执行 `mkfs.ext4 -L lapmedia`；
  - 拒绝以下情况，**永不格式化**：其他文件系统、非 `lapmedia` 标签、其他环境的卷（标记 `.lap-media`）、与记录不符的 UUID、在已有媒体的主机上出现的空白卷；
  - 快照恢复出的卷 UUID 不变、设备名会变，这种情况可以接受；
  - 挂载前的空目录 `/srv/media` 为 root:root 0000，服务用户无法写入根盘。
- `lap-check-media`：检查挂载点、设备、ext4、`lapmedia` 标签、UUID、读写挂载和环境标记。由以下三处调用：`language-ai-media-check.service`（`language-ai.service` 通过 `Requires=`/`After=` 在每次启动和自动重启前运行它，加上 `RequiresMountsFor=/srv/media`；它是独立 root oneshot，因为 `PrivateDevices=true` 的 cgroup 设备策略会让同一 unit 内的 `ExecStartPre=+` 也无法读取块设备）、`lap-activate`（切换前）和 `lap-healthcheck`（卷缺失或错误时健康检查失败）。
- **不要手动执行 `mkfs`**。更换或恢复卷时，挂上卷后运行 `lap-prepare-media`。如果确实需要一块全新的空卷（例如有意放弃旧媒体），需要 Owner 批准，先删除 `/etc/language-ai/media.env` 再准备。
- 验证（CI，两种架构，真实 systemd + loop 设备上的 ext4）：`test-media-volume.sh` 覆盖 31 个场景；`validate-deployment.sh systemd` 覆盖卸载、设备缺失、错误卷、重新挂回原卷，以及依赖链冷启动（模拟重启）。**真实 EC2 重启和 nvme 设备名 UNVERIFIED**，在 staging 首次部署时验证。

## 5. 恢复流程与实际验证（不依赖 BYPASSRLS）

0. **源端基线（只在演练时）**：PITR 恢复的是过去某个时刻，之后线上数据库还在变化，所以只有静止的窗口才能拿来做逐行对比。演练步骤：
   - 在 T0 停止应用（`systemctl stop language-ai`），记录逐 Owner 的行数和 md5 基线，以及 READY 媒体清单；
   - 保持停止，直到出现一个 StartTime ≥ T0 + 2 min 并且已完成的 DLM 快照（用 `lap-recovery-point --collect` 查看）；
   - 再启动应用。
   这样 T_db = Ts − 2 min ≥ T0，恢复出的状态应与基线完全一致。真实事故中没有基线：只校验不变量（下面的第 1、3、4、5、6 项）。
1. 用 `lap-recovery-point --collect` 选定**已完成**的媒体快照 S 及配对的 T_db = Ts − 2 min（必须落在恢复窗口内）；把数据库 **PITR 恢复到一个新实例** `lap-staging-restore-<date>`，时间点为 T_db，挂上临时安全组，保持加密。
2. 从 S 创建新的 EBS 卷，挂到演练实例，运行 `lap-prepare-media <设备> staging`：快照恢复出的卷 UUID 不变，会被接受，并且**不会格式化**。
3. **逐 Owner 校验**：
   - 依据：14 张 FORCE-RLS 表都通过外键链接到 `cloud_users`，而 `cloud_users` 没有 RLS，所以逐个 owner 求和就等于全量。
   - 在**恢复出的实例上**由 master 临时创建 `lap_verify`（`NOSUPERUSER NOBYPASSRLS NOINHERIT`，只有 SELECT）。
   - PASS 标准：
     1. 不设 owner 上下文时，所有 RLS 表的行数为 0；
     2. 逐个 owner 执行 `set_config('app.current_owner', o, true)`，每张表的行数和整行 md5 摘要与源端基线**差异为 0**；
     3. 交叉查询（在 A 的上下文中查 B 的主键）返回 0 行；
     4. 每条 READY 媒体行的对象存在，并且大小和 SHA-256 一致，**不一致数为 0**（任何一条不一致都是 NO-GO）；
     5. `preflight --minimum 0014` 通过；
     6. ledger 为 0014。
4. **RPO 和 RTO**：
   - 数据库：最新一次提交时间与基准时间之差 ≤ 15 min；
   - 综合：基准时间 − T_db ≤ 60 min；
   - 从开始恢复到冒烟通过 ≤ 4 h（预算 1–2 h，以实测为准）。
5. 切换（只在真实事故中）或清理：删除临时实例、临时卷和 `lap_verify`。

频率：staging 每月一次；production 上线前一次，之后每季度一次，每次大版本迁移前加做一次。

## 6. 发信隔离（staging 与 production）

- 两个环境使用不同的发信域、不同的 DKIM、不同的 SMTP IAM 用户（`ses:FromAddress` 条件各不相同）和不同的 KMS key。
- staging 实例**无法解密**生产参数。即使把生产凭据误放到 staging，也无法以 staging 的发件人发信。
- **收件人白名单（DEP-01）**：SES 的 sandbox 状态按**账户 + Region** 生效。production 在同一账户和 Region 获得生产访问后，staging 也会随之失去 sandbox 的收件人限制。因此 staging 的 SMTP 用户在 IAM 中单独限制收件人，不依赖 sandbox：
  - Allow 的条件：From = staging 地址，**每个**收件人（To/Cc/Bcc，`ses:Recipients`）都在 `mail_recipient_allowlist` 中（`ForAllValues:StringLike`），并且这个键必须存在（`Null: false`）；
  - 显式 Deny：任何一个收件人不在名单中（因此混合收件人也会被拒），或者没有收件人；
  - Terraform 校验：staging 的名单必填、不可为空、只能是精确的小写地址（不允许 `*` 和 `?`）、不可重复；production 的名单必须为空。
  - 验证：`terraform test`（模拟 provider）和 `test_ses_policy.py`（按 AWS 文档语义建模，18 个案例：允许、未授权、混合、Bcc、无收件人、大小写、相似域名、错误 From）。**AWS 真实执行 UNVERIFIED**：首次 staging 冒烟时（步骤 12，真实邮件，需授权）发 1 封给名单内地址应成功；可选：用 IAM Policy Simulator（不发信）模拟一个名单外的收件人，应为 explicit deny。
  - 应用在 SES 拒绝时返回发送失败，不影响已有会话。
- staging 首次部署仍保持 sandbox（双重限制）。另一种方案是 staging 和 production 使用不同的 AWS 账户；本轮采用 IAM 白名单，账户隔离留给 Owner 决定。
- 单进程限流：`CLOUD_EMAIL_MAX_PER_MINUTE=30` 就是全局上限，SES 账户自身的发送速率是第二道上限。扩容到多 worker 之前必须先改为共享计数（见 `docs/CLOUD-EMAIL-DELIVERY.md` §4a）。

## 7. 资源清理（staging 拆除）

1. 先做一次最终的恢复演练，或者确认不再需要任何数据。
2. `terraform destroy -var-file=env/staging.tfvars`（staging 的 `db_deletion_protection = false`，并且 `skip_final_snapshot`）。
3. 手动检查：
   - DLM 创建的快照：保留期内需要手动删除，或者等待到期；
   - 跨 Region 副本（staging 默认关闭）；
   - Secrets Manager 的恢复期；
   - KMS key 的删除等待期（30 天，等待期内仍计费）；
   - SES 身份；
   - SSM 参数 `/lap/staging/*`；
   - IAM access key。
4. 用 Cost Explorer 按 `Env=staging` 过滤，确认之后费用为 0；闲置的 EIP 仍会按 $0.005/h 计费，必须释放。

## 8. Production（需要独立批准）

使用同一套代码和 `env/production.tfvars`。区别：
- `db.t4g.small`；
- 删除保护开启；
- 跨 Region 备份开启；
- 媒体卷 50 GiB；
- 预算 $110；
- SES 生产访问需要单独申请；
- **按 G-DEPLOYMENT 单独批准**。本手册不授权任何 production 步骤。
