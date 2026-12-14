# 07 — 海外零成本 Profile：Oracle ARM64 单机（复用 #106）

- 日期：2026-12-14。只做设计，**没有创建任何资源，没有注册账号，没有绑定付款方式。**
- 状态：**设计草案**。所有容量数字取保守值。账户资格、地区容量和回收行为一律为 **UNVERIFIED-ACCOUNT**（只能在 Owner 账户中实测）。

## 1. 事实来源与核验状态

| 事实 | 值（设计采用） | 来源 | 状态 |
|---|---|---|---|
| Always Free Ampere A1 计算 | **1,500 OCPU-hours/月、9,000 GB-hours/月，约等于 2 OCPU + 12 GB RAM** | docs.oracle.com `freetier_topic-Always_Free_Resources.htm` | ChatGPT 外部读取（Owner 转述，2026-12-14）；本会话无法访问（proxy 403） |
| 另一份 ARM 文档的数字 | 3,000 OCPU-hours、18,000 GB-hours（约等于 4 OCPU + 24 GB） | docs.oracle.com `Compute/References/arm.htm` | ChatGPT 外部读取；**两份官方文档口径不一致**，设计按较小值 |
| 块存储 | 合计 200 GB（**引导卷也计入**，见 §4 的待核验项） | Always Free 页面 | ChatGPT 外部读取 |
| 免费卷备份 | 5 个 | 同上 | ChatGPT 外部读取 |
| 闲置回收 | 存在回收风险（判定阈值以官方页面为准） | 同上 | ChatGPT 外部读取；阈值本会话未核实 |
| Render 免费 Web Service | 15 分钟无流量休眠；文件系统在重部署、重启或休眠后丢失；免费 PG **30 天后过期**、1 GB；**免费服务禁止出站 25/465/587**；超出带宽后，有付款方式则计费，无付款方式则暂停服务 | https://render.com/docs/free | **VERIFIED（本会话直接读取，2026-12-14）** |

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
   备份：pg_dump/pg_basebackup + 媒体 tar → age 加密 → 异地（Owner 本机拉取；或另一免费对象存储，待核验）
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
| DEP-01（SES 收件人白名单） | **替换** | 邮件改用支持 HTTP API 的免费服务，或暂时只发 sandbox outbox。注意：Render 的事实显示部分平台封 587；OCI 的出站端口政策**待核验** |

## 4. 准入检查清单（全部满足才算“海外零成本版可用”）

1. 账户为 Always Free，**没有升级为 Pay As You Go**。如果 Owner 选择升级以避免回收，这一项改为“已设预算告警和硬限额”，属于 Owner 决策。
2. 账户控制台的费用页为 0，并保留截图。
3. A1 实例在所选 EU home region 创建成功，有 “Out of capacity” 重试记录。
4. 引导卷加数据卷合计 ≤ 200 GB，备份数 ≤ 5。
5. 连续 7 天正常使用后没有被回收。**不得用制造 CPU 负载的方式规避闲置判定。**
6. 异地备份完成一次恢复演练，DB 和媒体到独立环境，记录 RPO 和 RTO。
7. 与 #106 相同的验证：`validate-deployment.sh` 场景全部通过，DEP-03 fail-closed，回滚正常。

任一项不满足就降级：转为 Owner 本机自托管（CN-LOCAL 同构）或静态 demo，并在 capabilities 中报告 `profile_degraded`。

## 5. AI 与语音

- 默认关闭本地 Whisper（2 OCPU 上 small 模型的转写速度未实测）。字幕优先，其次浏览器识别，然后本地 Worker（Owner 的电脑，V2-R6），最后是需要逐次授权的外部 API。
- 如需在实例上试运行 ASR：只能使用 `requirements-ml` 的 aarch64 CPU 构建（#106 已在 aarch64 CI 中导入 torch）。转写任务串行执行，每次最长 10 分钟，并实测内存峰值后再开放。

## 6. 交给外部核验（ChatGPT）的问题

本会话无法访问以下页面，需要逐项确认：

| URL | 需要确认的字段 |
|---|---|
| docs.oracle.com `…/FreeTier/freetier_topic-Always_Free_Resources.htm` | 闲置回收的具体阈值和观察期；引导卷是否计入 200 GB；Always Free 对象存储的容量和请求数；出站流量免费额度；是否允许公开商用服务 |
| docs.oracle.com `…/Compute/References/arm.htm` | 3,000 / 18,000 与 Always Free 页面的 1,500 / 9,000 哪个适用于 Always Free 账户（是否为 PAYG 账户的免费额度） |
| Oracle Email Delivery 定价页 | 是否有永久免费额度；SMTP 端口是否受限 |
| OCI 网络文档 | 出站 25/587 是否默认封禁 |
| docs.oracle.com Always Free 页面 | 升级为 PAYG 后 Always Free 资源是否仍然免费、是否仍会被闲置回收 |
| Oracle 账户终止或降级政策 | 数据保留期、可否导出 |
