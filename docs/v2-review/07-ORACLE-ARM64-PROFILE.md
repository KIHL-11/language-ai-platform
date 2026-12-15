# 07 — 海外零成本 Profile：Oracle ARM64 单机（复用 #106）

- 日期：2026-12-14，Phase IV 更新 2026-12-15。只做设计，**没有创建任何资源，没有注册账号，没有绑定付款方式。**
- 状态：**设计草案**。所有容量数字取保守值。账户资格、地区容量和回收行为一律为 **UNVERIFIED-ACCOUNT**（只能在 Owner 账户中实测）。

## 1. 事实来源与核验状态

更新于 2026-12-15。下表的 Oracle 行来自 ChatGPT 对四个官方页面的独立核验（Phase IV 指令转述）：

- [Always Free Resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
- [Arm-based compute](https://docs.oracle.com/en-us/iaas/Content/Compute/References/arm.htm)
- [Free Tier FAQ](https://www.oracle.com/cloud/free/faq/)
- [Email Delivery troubleshooting](https://docs.oracle.com/en-us/iaas/Content/Email/Concepts/troubleshooting.htm)

本会话仍无法直接访问 docs.oracle.com（proxy 403），因此状态记为 **VERIFIED-EXTERNAL**：由第二个独立 Agent 读取官方原文。实际账户资源一律为 **UNVERIFIED-ACCOUNT**。

| 事实 | 设计采用值 | 状态 |
|---|---|---|
| Ampere A1 计算 | **2 OCPU / 12 GB**（1,500 OCPU-h、9,000 GB-h/月）。arm.htm 的 3,000 / 18,000 口径**不采用** | VERIFIED-EXTERNAL；口径冲突，按保守值 |
| 块存储 | **合计 200 GB，引导卷计入** | VERIFIED-EXTERNAL |
| 卷备份 | **5 个** | VERIFIED-EXTERNAL |
| 对象存储（免费账户） | **20 GB**；**每月 50,000 次 API 请求** | VERIFIED-EXTERNAL |
| 出站流量 | **每月 10 TB** | VERIFIED-EXTERNAL |
| Email Delivery | **每月 3,000 封** | VERIFIED-EXTERNAL |
| SMTP 端口 | **25 默认受限**；**587 是官方支持的候选**（STARTTLS） | VERIFIED-EXTERNAL；实例上的实际连通性 UNVERIFIED-ACCOUNT |
| 闲置回收 | 连续 **7 天**内 CPU、网络利用率，以及（A1）内存利用率**低于 20%** 时判定为闲置，可能被回收 | VERIFIED-EXTERNAL |
| 升级为 PAYG | 仍享有 Always Free 额度，但**存在计费风险**，并且**不能降回**免费账户 | VERIFIED-EXTERNAL |
| PAYG 是否免于回收 | **不默认免于回收**（设计按“仍可能被回收”处理） | 保守假设 |
| 商业使用资格 | **不假定允许** | UNVERIFIED（Owner 读条款后决定） |
| Render 免费 Web Service | 15 分钟休眠；文件系统临时；免费 PG 30 天过期、1 GB；封禁出站 25/465/587 | VERIFIED（本会话直接读取，2026-12-14） |

结论：Render 免费方案**不满足**持久化、邮件 SMTP 和数据库长期保存的要求，排除。Oracle A1 是目前唯一候选，但属于单一供应商的单点方案。

## 2. 拓扑（单机，全部在一台 A1 实例中）

```text
Internet ──443──> Caddy（TLS、请求体限制、安全头）
                    │ 127.0.0.1:8000
                    ▼
              uvicorn（单 worker，User=lap，systemd 沙箱）── core runtime（见 10 号）
                    │ unix socket / 127.0.0.1:5432
                    ▼
              PostgreSQL 16（本机，0001–0009+0014，RLS，owner/runtime 角色分离）
                    │
   /srv/media（独立块卷，ext4，lap-prepare-media）   /var/lib/postgresql（同一块卷或独立卷）
                    │
   备份：pg_dump/pg_basebackup + 媒体 tar → age 加密 → ① OCI 对象存储（20 GB / 5 万次请求，同账号，**不算异地**）
                                                    ② Owner 本机拉取（**必需**，账号终止后唯一可靠副本）
```

- 只开放 22（建议改用 OCI Bastion 或仅限 Owner IP）、80 和 443。PG 只监听 loopback。
- 资源预算（保守 2 OCPU / 12 GB）：
  - PG：`shared_buffers` 1 GB，`max_connections` 30。
  - 应用 core：实测值见 10 号，设计预留 ≤ 1 GB。
  - Caddy：≤ 100 MB。
  - 余量留给本地 ASR，默认关闭（§5）。

## 3. #106 组件复用矩阵

| #106 组件 | Oracle profile | 说明 |
|---|---|---|
| `deploy/scripts/build-release.sh`、`requirements/linux-aarch64.lock.txt` | **复用** | 已有 aarch64 release 和双架构 CI。需要新增 core-only lock（10 号） |
| `lap-activate`（manifest、架构、Python 校验，原子切换，回滚） | **复用** | 需要同时修复 SEC-07（09 号） |
| `lap-install-host`、`language-ai.service`、Caddyfile、`lap-healthcheck` | **复用** | Caddy 的 ACME 改用 Let's Encrypt，域名由 Owner 提供 |
| `lap-prepare-media`、`lap-check-media`、`language-ai-media-check.service`（DEP-03） | **复用，需改参数** | 设备路径从 AWS 的 by-id 改为 OCI 的 paravirtualized/iSCSI 设备路径（待在实例上确认） |
| `lap-fetch-secrets`（SSM） | **复用其 `LAP_SECRETS_JSON` 文件源** | secrets 文件放在 `/etc/language-ai/secrets.json`（root 0600），由 Owner 手工放置；allowlist 逻辑不变。OCI Vault 是否免费未核实，暂不使用 |
| `lap-migrate`、`create-roles.sql` | **复用** | 目标库改为本机 PG16；owner/runtime 角色分离保持不变 |
| `validate-deployment.sh` | **复用** | 它本来就在本机一次性 PG16 上验证，最接近 Oracle 形态。可加一个 `--profile oracle` 场景 |
| Terraform（AWS：VPC、RDS、EBS、SES、DLM、KMS、CloudWatch） | **不复用** | 保留为 Scalable Production Profile。Oracle 版第一阶段用手工 runbook 加 cloud-init，不写 OCI Terraform（避免过度设计） |
| `lap-recovery-point`、DEP-02（RDS PITR + DLM） | **替换** | 改为本机 `pg_basebackup` + WAL 归档，或每小时 `pg_dump`，加媒体快照、异地复制和恢复演练。RPO 目标需要 Owner 重新设定（建议 DB ≤ 1 小时，媒体 ≤ 24 小时） |
| DEP-01（SES 收件人白名单） | **替换** | 改用 OCI Email Delivery（3,000 封/月，SMTP 587 STARTTLS）。**保留 DEP-01 收件人白名单语义**（只发给 allowlist 中的地址，直到 Owner 批准开放）；应用侧日上限设为 ≤ 90 封/天（3,000/月的保守折算），超出后 fail-closed 进入 outbox，而不是改用其他通道。批准投递前保持 sandbox outbox |

## 4. 准入检查清单（全部满足才算“海外零成本版可用”）

1. 账户为 Always Free，**没有升级为 PAYG**。PAYG 不能降级而且有计费风险，升级属于 Owner 单独审批的付费决策，不在零成本版范围内。
2. 账户控制台的费用页为 0，并保留截图。没有绑定会自动扣费的付款方式之外的额外服务。
3. A1 实例在所选 home region 创建成功（≤ 2 OCPU / 12 GB），有 “Out of capacity” 重试记录。
4. 引导卷加数据卷合计 ≤ 200 GB；卷备份 ≤ 5 个；对象存储 ≤ 20 GB，API 请求预计 ≤ 50,000 次/月（备份按大对象分片计算，见 §7.3）。
5. 连续 7 天正常使用后没有被回收。**不得用制造 CPU、网络或内存负载的方式规避闲置判定**；被回收时按 §7 恢复。
6. 异地备份（Owner 本机）完成一次恢复演练：DB 和媒体恢复到独立环境，记录 RPO 和 RTO。
7. 与 #106 相同的验证：`validate-deployment.sh` 场景全部通过，DEP-03 fail-closed，回滚正常；SEC-07 的 F1–F5 已实施（09 号；真实环境 Release Activation 的阻塞项）。
8. SMTP 587 在实例上连通；收件人白名单生效；日上限生效。
9. Owner 已阅读服务条款，并书面确认用途（个人学习还是公开服务）合规。

任一项不满足就降级：转为 Owner 本机自托管（CN-LOCAL 同构）或静态 demo，并在 capabilities 中报告 `profile_degraded`。

## 5. AI 与语音

- 默认关闭本地 Whisper（2 OCPU 上 small 模型的转写速度未实测）。字幕优先，其次浏览器识别，然后本地 Worker（Owner 的电脑，V2-R6），最后是需要逐次授权的外部 API。
- 如需在实例上试运行 ASR：只能使用 `requirements-ml` 的 aarch64 CPU 构建（#106 已在 aarch64 CI 中导入 torch）。转写任务串行执行，每次最长 10 分钟，并实测内存峰值后再开放。

## 6. 外部核验状态

| 原问题 | 结果 |
|---|---|
| 闲置阈值和观察期 | 已核验：7 天；CPU、网络、A1 内存 < 20% |
| 引导卷是否计入 200 GB | 已核验：计入 |
| 对象存储容量和请求数 | 已核验：20 GB；50,000 次/月 |
| 出站流量 | 已核验：10 TB/月 |
| 1,500 与 3,000 口径 | 未消解：设计采用 1,500 / 9,000 |
| Email Delivery 免费额度和端口 | 已核验：3,000 封/月；25 受限，587 支持 |
| PAYG 后 Always Free 是否保留 | 已核验：保留但有计费风险，不可降级；是否仍会被回收：按“会”处理 |
| **仍待核验** | 商业使用条款；账户终止或降级后的数据保留期和导出窗口；对象存储是否需要 PAYG 才能使用 20 GB 之外的功能 |

## 7. 故障与恢复方案

核心原则：**Oracle 账号本身就是单点**。所以必须保证在没有 Oracle 的情况下也能恢复完整数据。

### 7.1 三类事件

| 事件 | 典型原因 | 数据状态 | 恢复目标 | 恢复路径 |
|---|---|---|---|---|
| E1 单机故障 | 内核或磁盘错误、误操作、release 损坏 | 块卷大概率可用 | RTO ≤ 2 h，RPO ≤ 1 h | ① `lap-activate` 回滚到 `previous`（先重新验证）；② 不行就在同一账号重建实例，挂回数据卷，执行 `lap-install-host` 加最近一次已验证的 release；③ 数据卷损坏时用卷备份恢复 |
| E2 实例被回收（闲置） | 7 天低利用率 | 实例消失；**引导卷和数据卷是否保留：UNVERIFIED，按“丢失”处理** | RTO ≤ 8 h（含容量重试），RPO ≤ 24 h | ① 有卷就挂回；② 没有卷就用 OCI 卷备份（同账号）；③ 没有备份就用 Owner 本机的加密异地备份恢复到新实例 |
| E3 账号终止、冻结或降级 | 政策、资格审核、Owner 主动注销 | 账号内一切不可访问（**包括对象存储和卷备份**） | RTO ≤ 72 h（转到替代主机），RPO ≤ 24 h | 只依赖 Owner 本机的异地副本，恢复到 CN-LOCAL 同构的本机运行，或任意同形态 Linux 主机。release 来自 GitHub（已签名）而不是 OCI |

### 7.2 备份制度（零成本约束内）

| 层 | 内容 | 频率 | 位置 | 保留 |
|---|---|---|---|---|
| L1 | PG `pg_dump -Fc`（逻辑），加媒体增量 tar | 每小时（DB）/ 每日（媒体） | 本机第二目录（只用于防误操作） | 24 份 |
| L2 | 卷备份 | 每周 1 次 | OCI（5 个上限：保留 4 个，留 1 个给手动） | 4 周 |
| L3 | L1 产物用 `age` 加密，私钥**不放在实例上** | 每日 | OCI 对象存储 ≤ 20 GB | 7 天 |
| L4 | Owner 本机从实例**拉取** L3 的加密文件（实例上没有 Owner 机器的凭据） | 每日（Owner 机器开机时） | Owner 本机或外接盘 | 30 天 |

- 加密密钥的保存与恢复演练属于 Owner 的操作项。私钥丢失等于备份不可用。
- 拉取方向（Owner 主动拉）可以避免实例被入侵时同时删除异地副本。

### 7.3 配额约束下的备份成本

- 对象存储每月 50,000 次请求：每日一个大文件（分片 ≤ 100 片）约 3,000 次/月，加上列目录和删除，远低于上限。**禁止**按小文件逐个上传媒体，必须先打包。
- 20 GB 上限：媒体总量超过 ~6 GB 时（7 天保留 × 增量 + 全量），L3 改为只存 DB 和媒体清单，媒体只走 L4。
- 出站：L4 拉取消耗出站流量，在 10 TB/月内可以忽略。

### 7.4 回收预防（不作弊）

- 不运行无意义的负载。正常学习流量低于 20% 是预期结果，所以 **E2 被视为正常可能发生的事件**，而不是异常。
- 每周一次 Owner 检查：实例状态、最近备份时间、L4 文件哈希与 L1 清单一致。
- 应用 readiness 增加“最近一次 L3 成功时间”。超过 48 小时就在管理页面告警（不发邮件，以免消耗配额）。

### 7.5 恢复验收（准入第 6 项的具体内容）

1. 只用 L4 的文件，在一台**不属于该 Oracle 账号**的机器上恢复（模拟 E3）。
2. 验证：迁移版本（0001–0009 + 0014）、RLS 策略存在、owner 与 runtime 角色分离、合成租户 A/B 数据计数和哈希一致、媒体 Range 读取通过、跨租户访问被拒绝。
3. 记录实际 RPO（最后一个可用备份时间与模拟故障时间的差）和 RTO。
4. 只使用合成数据演练，不触碰真实学习数据。
