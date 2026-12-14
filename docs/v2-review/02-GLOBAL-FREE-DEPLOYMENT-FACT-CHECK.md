# 02 · International 版 0 EUR 部署事实核查（欧洲优先）

- 核验日期：2026-12-13
- 范围：只看文档。没有注册账号、没有创建资源、没有付费调用、没有运行 git。
- 目标：International 版每月固定服务器支出 = 0 EUR；关注欧洲访问延迟、GDPR、EU 区域可用性。
- 被评估的栈：React/Vite 静态前端 + FastAPI 单进程 + PostgreSQL 16（Row-Level Security）+ 私有媒体文件（约 32 MiB/次上传）+ 邮箱验证码登录 + 可选 Whisper/PyTorch ASR（需数 GB 内存）。

## 0. 核验方法与重要限制（先读）

1. 本次运行在出站网络受限的云会话里。WebFetch 官方页面时，以下域名 **DNS 无法解析（被会话网络白名单拦截）**，**没有任何官方页面被实际抓取**：
   - `docs.oracle.com`（ENOTFOUND）
   - `neon.com`（ENOTFOUND）
   - `supabase.com`（ENOTFOUND）
   - `docs.cloud.google.com`（ENOTFOUND；`cloud.google.com` 只返回 301 跳转到该域名，未拿到正文）
   按工具提示，在多个域名失败后停止尝试抓取其他站点。
2. 下文事实只来自 **WebSearch 返回的搜索摘要**，且每次搜索都用 `allowed_domains` 限定在供应商官方域名。摘要是搜索工具的二手概括，**不等于读过原页**。
3. 核验状态图例：
   - **UNVERIFIED-S**：官方域名搜索摘要给出了说法，但原页未抓取。可作为下一轮核验入口，**不能当作已核实结论引用**。
   - **UNVERIFIED**：连搜索摘要都没有给出（或摘要明确说找不到），字段写“?”。
   - **VERIFIED**：本次 **0 条**（没有任何页面被抓取）。
4. 没有从记忆补写任何价格或配额。限时额度（AWS 新免费计划 credits、GCP $300、Oracle $300 / 30 天试用、Azure 等）一律标为 **TT（限时）**，不算永久免费。
5. 要升级为 VERIFIED：在会话网络里放行 `docs.oracle.com`、`www.oracle.com`、`neon.com`、`supabase.com`、`docs.cloud.google.com`、`cloud.google.com`、`developers.cloudflare.com`、`www.koyeb.com`、`render.com`、`fly.io`、`docs.fly.io`、`aws.amazon.com`、`docs.aws.amazon.com`、`aiven.io`、`www.backblaze.com`、`resend.com`、`www.brevo.com`、`www.mailjet.com`、`documentation.mailjet.com`、`postmarkapp.com`、`grafana.com`、`betterstack.com`、`uptimerobot.com`、`sentry.io`、`letsencrypt.org`、`huggingface.co`、`deno.com`、`docs.github.com`、`vercel.com`、`docs.netlify.com`、`github.com`，然后重跑本核查。

图例：PF = 永久免费层；TT = 限时试用 / 新用户额度；PAYG = 按量付费；? = 未知。

## 1. 候选清单

### 1.1 静态前端

| 候选 | 类型 | 摘要线索（未读原页） | 卡 | 超额 / 封顶 | 商用 | EU | 来源 URL | 抓取 | 状态 |
|---|---|---|---|---|---|---|---|---|---|
| Cloudflare Pages | PF | 500 builds/月、1 并发、20 分钟超时；站点与带宽“unlimited”；每站 20,000 文件；每账号 100 项目；Pages Functions 计入 Workers 免费 100,000 请求/天 | ? | ? | ? | 全球 CDN，EU 数据驻留未查 | https://developers.cloudflare.com/pages/platform/limits/ | 否 | UNVERIFIED-S |
| GitHub Pages | PF | 软带宽 100 GB/月、站点 1 GB、10 builds/小时软限；**不得用作运营在线业务 / 电商 / SaaS 的免费主机**（允许捐赠按钮） | ? | 软限 | **限制商用 SaaS** | ? | https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits | 否 | UNVERIFIED-S |
| Netlify Free | PF（credit 制） | 300 credits/月，**硬上限，不能加购**；用完后账号下**所有项目暂停**到下个计费周期 | ? | 硬封顶（暂停） | ? | ? | https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/billing-faq-for-credit-based-plans/ | 否 | UNVERIFIED-S |
| Vercel Hobby | PF | ToS 要求 Hobby 仅限 **personal or non-commercial**；商用是部署被暂停的常见原因；可随时变更或停止 Hobby | ? | ? | **禁止商用** | ? | https://vercel.com/legal/terms | 否 | UNVERIFIED-S |

### 1.2 计算（Serverless / 容器 / VM）

| 候选 | 类型 | 摘要线索（未读原页） | 卡 | 超额 / 封顶 | 休眠 / 回收 | EU 区域 | 来源 URL | 抓取 | 状态 |
|---|---|---|---|---|---|---|---|---|---|
| Oracle Cloud Always Free – Ampere A1 | PF | 摘要称当前文档写 Always Free 租户 = **2 OCPU + 12 GB 内存**（可 1 台或 2 台 1 OCPU）；社区帖称 2026-08-18 由 4 OCPU/24 GB 下调，部分实例被 disabled（社区说法，非官方）；A1 仅在 **home region** 提供 | **需要**（多数用户；用于身份验证，可能有授权冻结） | 不升级 PAYG 则不扣费（摘要）；升级后 Always Free 资源不计费 | **空闲回收**：7 天内 95 分位 CPU <20%、网络 <20%、（A1）内存 <20% 视为空闲，可能被回收 | 摘要列出 Frankfurt、Amsterdam、Paris、Madrid、Milan、Stockholm、Zurich 均有 Always Free Compute/Object/Block（该表可能过时） | https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm ；https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm ；https://www.oracle.com/cloud/public-cloud-regions/ | 否（ENOTFOUND） | UNVERIFIED-S |
| Oracle – A1 容量可用性（“Out of capacity”） | — | 搜索未给出官方说法 | — | — | — | — | — | 否 | UNVERIFIED |
| Oracle – Block Volume 200 GB、出站流量配额 | — | 摘要明确说**没找到** 200 GB 与 10 TB 出站的来源 | — | — | — | — | 同上 | 否 | UNVERIFIED |
| Google Cloud e2-micro | PF | 1 台 e2-micro/月，**仅 us-west1、us-central1、us-east1**；30 GB 标准 PD；1 GB 北美出站；超额按标准价计费 | 需 billing account（摘要） | **自动按价计费** | ? | **无 EU 区域合格** | https://docs.cloud.google.com/free/docs/free-cloud-features | 否（ENOTFOUND） | UNVERIFIED-S |
| Google Cloud Run | PF | 请求计费：180,000 vCPU-s、360,000 GiB-s、2M 请求/月；实例计费数字不同；按 billing account 汇总；1 GiB 北美出站 | 需 billing account | 自动计费 | scale-to-zero（冷启动） | 免费额度是否覆盖 EU 区域：? | https://cloud.google.com/run/pricing | 否 | UNVERIFIED-S（EU 部分 UNVERIFIED） |
| AWS Free Tier（2025-07-15 之后的新账号） | **TT** | 注册 $100 credits，最多再赚 $100；Free 计划 **6 个月或 credits 用完即止**（另有页面写 12 个月，自相矛盾）；另有 “30+ 服务 always free” | ? | Free 计划下不能超过免费额度（摘要） | 到期后需升级 | 有 EU 区域（未查细节） | https://aws.amazon.com/free/free-tier-faqs/ ；https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan/ | 否 | UNVERIFIED-S |
| Fly.io | **TT** + 有卡后 $5/月额度 | 无卡：一次性 $1、7 天，Trial Machine 运行 5 分钟自动停；加卡：每月 $5 使用额度，**用完自动转 PAYG** 继续计费；仅个人组织可用 Free | 有卡才有月额度 | **自动转 PAYG，无硬封顶** | ? | ? | https://docs.fly.io/about/free-plan ；https://fly.io/docs/about/free-trial/ | 否 | UNVERIFIED-S |
| Render Free Web Service | PF | 15 分钟无流量休眠，唤醒约 1 分钟；750 实例小时/月/工作区，用完暂停到下月；**免费 Postgres 30 天后过期**，再 14 天宽限后删除，1 GB | ? | 用完暂停 | 休眠 | ? | https://render.com/articles/do-render-apps-sleep-or-have-cold-starts （营销文章，非正式文档） | 否 | UNVERIFIED-S |
| Koyeb Free Instance | PF | 512 MB RAM、0.1 vCPU、2 GB SSD；每组织 1 个；**仅 Frankfurt 或 Washington D.C.**；1 小时无流量 scale-to-zero；免费 Postgres 1 个，5 小时活跃时间、1 GB | ? | ? | scale-to-zero | **Frankfurt** | https://www.koyeb.com/docs/reference/instances ；https://www.koyeb.com/docs/faqs/pricing | 否 | UNVERIFIED-S |
| Cloudflare Workers Free | PF | 10 ms CPU/请求、100,000 请求/天（UTC 零点重置，超出报 1027）、128 MB 内存、3 MB Worker；Python Workers（Pyodide）文档称支持 FastAPI（ASGI），是否脱离 beta 未确认 | ? | 超出即报错（不计费） | 无状态 | 全球边缘 | https://developers.cloudflare.com/workers/platform/limits/ ；https://developers.cloudflare.com/workers/languages/python/packages/fastapi/ | 否 | UNVERIFIED-S |
| Deno Deploy Free | PF | 1M 请求/月、10 h Active CPU、20 GiB 出站（GA 博文写 15 h / 100 GB，矛盾）；超额**暂停**不计费；需绑卡验证才解除受限额度；Sandbox 页面称 Deno Deploy **2027-04 停服**（未核实）；不跑 Python | 绑卡解除限制 | 暂停 | ? | ? | https://deno.com/deploy/pricing ；https://deno.com/deploy/sandbox | 否 | UNVERIFIED-S |
| Hugging Face Spaces CPU Basic | 曾为 PF | 2 vCPU / 16 GB / 50 GB **非持久**磁盘；48 h 无访问休眠；**当前文档称 Gradio/Docker Space 在 cpu-basic 需要 PRO 订阅**（免费账号 402），社区报告新账号配额为 0 | ? | ? | 休眠 + 非持久磁盘 | ? | https://huggingface.co/docs/hub/en/spaces-overview ；https://huggingface.co/docs/huggingface_hub/main/en/guides/manage-spaces | 否 | UNVERIFIED-S |

### 1.3 PostgreSQL / 数据库

| 候选 | 类型 | 摘要线索（未读原页） | 卡 | 休眠 / 删除 | PG 版本 | EU 区域 | 来源 URL | 抓取 | 状态 |
|---|---|---|---|---|---|---|---|---|---|
| Neon Free | PF | 每项目 100 CU-hours/月（用完该项目 compute 暂停到下周期）、最大 2 CU；每项目 1 GB、账号合计 20 GB；100 项目；5 GB 公网传输/项目/月；**5 分钟无活动 scale-to-zero 且不可关闭**；有博文写 0.5 GB（矛盾） | ? | scale-to-zero（数据保留） | 14–19，新项目默认 18；**可选 16**；不做原地大版本升级 | **AWS Frankfurt（aws-eu-central-1）**，建后不可改区域 | https://neon.com/docs/introduction/plans ；https://neon.com/faqs/free-plan-limits-and-quotas ；https://neon.com/docs/introduction/regions ；https://neon.com/docs/reference/compatibility | 否（ENOTFOUND） | UNVERIFIED-S |
| Supabase Free | PF | 每项目 500 MB DB、1 GB 文件存储；**2 个活跃免费项目**；**约 1 周低活动即暂停**（提前 1 周邮件），暂停期请求返回 540，数据保留；内置 Auth 邮件 **2 封/小时**（所有套餐），自定义 SMTP 后 Dashboard 默认 30/小时 | ? | 1 周暂停 | ? | Frankfurt、Ireland、Paris（EU 成员国）；London/Zurich 非 EU | https://supabase.com/kb/faqs/platform/free-project-pausing ；https://supabase.com/docs/guides/platform/regions ；https://supabase.com/docs/guides/auth/rate-limits | 否（ENOTFOUND） | UNVERIFIED-S |
| Aiven Free PostgreSQL | PF | 单节点、1 CPU、1 GB RAM、1 GB 磁盘、max_connections 20、无连接池；无持续活动会**关机**（提前通知，可再开机）；无卡、无期限；**免费层不能指定云/区域**（页面间矛盾） | 不需要 | 空闲关机 | ? | 不能选区域 → EU 不保证 | https://aiven.io/docs/products/postgresql/concepts/pg-free-tier ；https://aiven.io/pricing/postgresql | 否 | UNVERIFIED-S |
| Koyeb Postgres Free | PF | 1 个库，5 小时活跃时间、1 GB；5 分钟无活动 scale-to-zero；有 Frankfurt | ? | scale-to-zero | ? | Frankfurt | https://www.koyeb.com/docs/faqs/pricing | 否 | UNVERIFIED-S |
| Render Postgres Free | **实质 TT** | 30 天过期 + 14 天宽限后删除 | ? | **删除** | ? | ? | 同 1.2 Render | 否 | UNVERIFIED-S |
| Oracle Autonomous DB Always Free | PF | **不是 PostgreSQL**（Oracle DB）；90 天不活动可能被回收删除 | 同 Oracle | 90 天回收 | 不适用 | 同 Oracle | https://docs.oracle.com/en/cloud/paas/autonomous-database/adbsa/autonomous-always-free.html | 否 | UNVERIFIED-S |
| Cloudflare D1 | PF | **SQLite，不是 PG**，无 RLS；Free 每账号 5 GB、单库 500 MB、每次调用 50 查询；日读行数未查到 | ? | ? | 不适用 | ? | https://developers.cloudflare.com/d1/platform/limits/ | 否 | UNVERIFIED-S |
| 自托管 PG 16（在 Oracle A1 上） | PF（依赖 A1） | 完整 PG，可启用 RLS；备份、升级、安全补丁全部自理 | 同 Oracle | 同 A1 回收风险 | 自选 16 | 同 Oracle | — | — | 推断（非供应商事实） |
| Xata / Prisma Postgres | ? | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |

### 1.4 对象存储 / 媒体

| 候选 | 类型 | 摘要线索（未读原页） | 卡 | 超额 | EU | 来源 URL | 抓取 | 状态 |
|---|---|---|---|---|---|---|---|---|
| Cloudflare R2 | PF | 10 GB-月 Standard、1M Class A、10M Class B/月；**出站免费**；IA 存储不享免费层；失败请求也可能计 Class A | ? | 超出按量计费（$4.50/百万 Class A） | EU jurisdiction 选项：? | https://developers.cloudflare.com/r2/pricing/ | 否 | UNVERIFIED-S |
| Backblaze B2 | PF（10 GB） | “first 10GB storage is always free”；出站免费至平均存储量 3 倍，超出 $0.01/GB；**EU Central = Amsterdam**，区域在开户时选定 | ? | 超出自动计费 | Amsterdam | https://www.backblaze.com/cloud-storage/pricing ；https://www.backblaze.com/docs/cloud-storage-data-regions | 否 | UNVERIFIED-S |
| Oracle Object Storage Always Free | PF | Object + Archive 合计 20 GB、50,000 API 请求/月；试用结束时超过 20 GB **全部对象删除** | 同 Oracle | 同 Oracle | 同 Oracle home region | https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm | 否 | UNVERIFIED-S |

容量估算（算术，非供应商事实）：32 MiB/次上传，10 GB ≈ 320 次上传，20 GB ≈ 640 次。

### 1.5 邮件 / Auth / 监控 / CDN

| 候选 | 类型 | 摘要线索（未读原页） | EU / 数据 | 来源 URL | 抓取 | 状态 |
|---|---|---|---|---|---|---|
| Resend Free | PF | 100 封/天、3,000 封/月（收发都计）；域名 3 个（旧博文写 1 个，矛盾） | 可从 Ireland 发信，但**账号数据（含元数据、日志）存于美国**，无 EU 存储选项；SCC + DPF | https://resend.com/docs/knowledge-base/account-quotas-and-limits ；https://resend.com/docs/dashboard/domains/regions ；https://resend.com/security/gdpr | 否 | UNVERIFIED-S |
| Brevo Free | PF | 300 封/天、无期限、无卡；账号需**审批后**才能发信；SMTP relay 不支持模板/webhook | EU 数据驻留：? | https://www.brevo.com/free-smtp-server/ | 否 | UNVERIFIED-S（EU 部分 UNVERIFIED） |
| Mailjet Free | PF | 6,000 封/月且 200 封/天；超日限排队，最多保留 3 天后丢弃；1,000 联系人；无卡 | EU 数据驻留：? | https://documentation.mailjet.com/hc/en-us/articles/19154256993051-Understanding-Mailjet-Free-Plan-Limits | 否 | UNVERIFIED-S（EU 部分 UNVERIFIED） |
| Postmark Developer | PF（测试用途） | 100 封/月、不过期、**无超额**；定位为测试集成；发给外部地址可能需账号审批（旧文） | ? | https://postmarkapp.com/pricing | 否 | UNVERIFIED-S |
| Amazon SES | 非免费 | 未检索价格 | ? | — | 否 | UNVERIFIED |
| Supabase Auth | PF（随 Supabase） | 内置邮件 2 封/小时，生产需自定义 SMTP；与现有“服务端自有邮箱验证码”重叠，迁移意味着改 auth 边界 | 同 Supabase | https://supabase.com/docs/guides/auth/rate-limits | 否 | UNVERIFIED-S |
| Cloudflare Zero Trust / Access | PF | 最多 50 用户（社区称硬上限）；面向内部访问控制，不适合替代面向公众学习者的登录 | ? | https://www.cloudflare.com/teams-pricing/ （摘要所示为 en-us 子域） | 否 | UNVERIFIED-S |
| Grafana Cloud Free | PF | 10k active series、50 GB logs、14 天保留、3 用户 | ? | https://grafana.com/pricing/ | 否 | UNVERIFIED-S |
| Better Stack Free | PF | 10 monitors、10 heartbeats、1 status page、3 分钟检查、无卡；日志额度页面间矛盾 | ? | https://betterstack.com/docs/uptime/monitoring-start/ | 否 | UNVERIFIED-S |
| UptimeRobot Free | PF | 50 monitors、5 分钟间隔；摘要称**允许商用** | ? | https://uptimerobot.com/ | 否 | UNVERIFIED-S |
| Sentry Developer | PF | 5,000 errors/月、1 用户、不可超额；30 天保留；**可选德国/EU 存储**（建组织后不可改） | EU 可选 | https://sentry.io/pricing/ ；https://sentry.io/changelog/data-storage-location-in-germany-is-generally-available/ | 否 | UNVERIFIED-S |
| Cloudflare Free（代理/CDN） | PF | Free 计划请求体上限 **100 MB**（>32 MiB 上传可通过）；WAF 托管规则只检查前 1 MB | — | https://developers.cloudflare.com/support/troubleshooting/http-status-codes/4xx-client-error/error-413/ | 否 | UNVERIFIED-S |
| Let's Encrypt | PF | 只搜到社区帖：50 证书/注册域/周、续期另有重复证书限制；官方 rate-limits 页未返回 | — | https://letsencrypt.org/docs/rate-limits/ （未返回）；community.letsencrypt.org 帖子 | 否 | UNVERIFIED |

数据导出：Neon / Supabase / Aiven / 自托管均为 PostgreSQL，技术上可用 `pg_dump` 导出（推断）；各供应商“服务终止后导出窗口”政策本次**均未查到 → UNVERIFIED**。

## 2. 永久免费组合能否跑完整栈（欧洲）

**结论：理论上可以，但只有一条路线能同时满足“真 PostgreSQL + RLS + 持久媒体 + 常驻 FastAPI”，而且它建立在一个未完全核实、且条件正在收紧的免费层上。**

### 方案 A（推荐的 0 EUR 组合）：Oracle A1 单机 + Cloudflare 前置

| 组件 | 选择 | 依据状态 |
|---|---|---|
| 前端 | Cloudflare Pages | UNVERIFIED-S |
| CDN / HTTPS | Cloudflare Free 代理（100 MB 请求体上限）+ Cloudflare 边缘证书或 Let's Encrypt 到源站 | UNVERIFIED-S / UNVERIFIED |
| FastAPI | Oracle A1，EU home region（如 Frankfurt / Amsterdam / Paris） | UNVERIFIED-S |
| PostgreSQL 16 + RLS | 同机自托管（RLS 是 PG 原生能力） | 推断 |
| 媒体 | A1 Block Volume（容量 UNVERIFIED）或 Oracle Object Storage 20 GB | UNVERIFIED / UNVERIFIED-S |
| 邮件验证码 | Brevo（300/天）或 Mailjet（200/天）；Resend（100/天，数据存美国） | UNVERIFIED-S |
| 监控 | UptimeRobot / Better Stack + Sentry（EU 存储） | UNVERIFIED-S |

硬限制：
1. **A1 额度**：摘要称已降为 2 OCPU / 12 GB（社区称 2026-08 下调并出现实例被 disabled）。必须在抓取原页后再定规格。
2. **空闲回收**：低流量个人应用在 7 天窗口内 CPU/网络/内存 95 分位 很可能都 <20%，**正好落入回收条件**。摘要提示 PAYG 账号的 Always Free 资源不计费，但“PAYG 账号是否免于空闲回收”**UNVERIFIED**。升级 PAYG 会打开自动计费的口子，需要 Owner 决定。
3. **A1 容量可用性**（“Out of capacity”）：**UNVERIFIED**，没有官方来源。
4. **需要信用卡** 做身份验证。
5. **A1 只在 home region**，开户时选定；选错不可后改（home region 规则细节 UNVERIFIED）。
6. 单机 = 单点故障；备份需另找免费目标（如 B2 10 GB，UNVERIFIED-S）。
7. 邮件日上限：Brevo 300/天、Mailjet 200/天、Resend 100/天 —— 决定每天最多能发出的登录码数量。

### 方案 B（无 VM 的托管组合）：Koyeb Frankfurt + Neon Frankfurt + R2 + Brevo

> **审核者补充（源码核对，2026-12-13）**：
> - main 的媒体只有文件系统实现（`CLOUD_MEDIA_ROOT`，见 `backend/services/cloud/composition.py`），没有 S3 或 R2 适配器。
> - 方案 B 需要先实现 StorageAdapter，而且不能使用本地持久盘。
> - Koyeb 实例 512 MB，装不下当前包含 torch 的依赖集（03 号 A-1）。必须先完成 V2-R1 依赖分层。
> - Neon 是否支持 RLS 未核实，但 RLS 是 PostgreSQL 核心特性，风险较低；仍需实测 0014 迁移和 runtime 角色。

- FastAPI 放 Koyeb Free（512 MB / 0.1 vCPU，1 小时无流量 scale-to-zero，磁盘非持久 → 媒体必须外置到 R2）。
- PG 用 Neon Frankfurt（可选 PG 16；1 GB/项目；5 分钟 scale-to-zero 不可关；100 CU-h/项目/月）。RLS 依赖 Neon 对 `CREATE POLICY` 与角色的支持 —— **UNVERIFIED**（未查到 Neon 关于 RLS 的页面）。
- 媒体用 R2（10 GB，出站免费；EU jurisdiction **UNVERIFIED**）。
- 代价：两层冷启动（Koyeb 唤醒 + Neon 唤醒），首个请求延迟高；512 MB 跑 FastAPI + 依赖可能很紧（未实测）。
- Supabase 替代 Neon：500 MB、**1 周暂停**，对低频个人应用风险更高；Aiven 不能选区域，EU 不保证。

### 不可用于完整栈的候选

- GCP e2-micro：免费区域全部在美国，**无 EU 区域**。
- Render：免费 Postgres 30 天过期删除。
- Fly.io / AWS 新免费计划：TT 或自动转 PAYG，不是永久 0。
- Vercel Hobby（禁止商用）、GitHub Pages（禁止 SaaS 主机）：仅当项目永远非商用时才可作前端。
- Cloudflare Workers：10 ms CPU、128 MB，D1 不是 PG，不适合当前 FastAPI + PG 栈（需重写）。
- HF Spaces：CPU Basic 的 Docker Space 现需 PRO（摘要），磁盘非持久。
- Deno Deploy：不跑 Python，且有停服说法。

## 3. Whisper / PyTorch 能否在免费方案运行

- Whisper 官方 README 给出的是 **GPU VRAM** 估算：tiny/base ~1 GB、small ~2 GB、medium ~5 GB、large ~10 GB、turbo ~6 GB（https://github.com/openai/whisper ，UNVERIFIED-S）。**CPU 推理的 RAM 占用没有官方数字 → UNVERIFIED。**
- 唯一内存够的永久免费候选是 Oracle A1（12 GB，若下调属实）。但 ARM64 上 PyTorch/Whisper 的安装与速度 **UNVERIFIED**；且 ASR 与 FastAPI + PG 共享 2 OCPU，转写期间会挤压在线请求。
- Koyeb（512 MB）、Workers（128 MB）、Render/Neon 层：**不可能**。
- HF Spaces 16 GB 曾是免费选项，但当前文档称 cpu-basic 上的 Docker/Gradio Space 需 PRO，**不再算免费**（UNVERIFIED-S）。

降级混合方案（按推荐顺序）：
1. **默认关闭服务端 Whisper**，保留字幕优先路径（项目已有 subtitles / Whisper fallback 分层）。
2. **本地 AI worker**：Owner 自己的电脑跑 Whisper，主动从服务器拉取待转写任务、回写结果（服务器只开出站可达的任务 API，worker 不暴露端口）。0 EUR，但可用性取决于 Owner 机器是否在线。
3. **浏览器端 ASR**（WebAssembly/WebGPU 版 Whisper）：可行性、模型下载体积、移动端性能均 **UNVERIFIED**，需单独 spike。
4. **外部付费 API 按需调用**：每次需 Owner 明确授权（AGENTS.md 禁止未授权付费调用），价格本次未查 → UNVERIFIED。

## 4. 部署 Profile

| Profile | 组成 | 月固定支出 | 价格依据 |
|---|---|---|---|
| **Zero-cost** | 方案 A（Oracle A1 EU + Cloudflare Pages/Free + Brevo/Mailjet + UptimeRobot + Sentry EU）；Whisper 关闭或本地 worker | 0 EUR（前提：不升级 PAYG、不超免费层） | 全部 UNVERIFIED-S |
| **Low-cost** | 方案 A 升级 Oracle PAYG（Always Free 资源不计费，但打开超额计费）以降低回收风险；或换成付费小 VM / 付费托管 PG（如 Aiven Developer，摘要称 $5/月、8 GB、不自动关机）；邮件换付费档（Brevo 摘要称 $9/月起） | 未定 | Aiven $5、Brevo $9 为 UNVERIFIED-S；其余价格 **UNVERIFIED** |
| **Scalable Production** | 现有 AWS 设计：EC2（FastAPI）+ RDS PostgreSQL（RLS）+ EBS（媒体/本地盘）+ SES（邮件），选 EU 区域 | 非 0；具体价格 **UNVERIFIED**（本次未检索 EC2/RDS/EBS/SES 价格页） | — |

AWS 设计映射：
- 它就是 Scalable Production 档，**不能**通过 AWS 免费层变成 0 EUR：2025-07-15 后的新账号是 credit 制 Free 计划，6 个月或 credits 用完即止（另一页写 12 个月，矛盾）（UNVERIFIED-S）；旧账号的 12 个月免费也是限时。
- 组件可一一对应迁移：Oracle 自托管 PG 16 → RDS PG 16（`pg_dump`/`pg_restore`）；本地/Block 媒体 → EBS 或 S3；Brevo/Mailjet → SES；Cloudflare 前置可保留。
- 为保证可迁移，Zero-cost 档应坚持：标准 PG 16（不用供应商专有扩展）、媒体走 S3 兼容接口抽象（R2 / B2 / Oracle Object Storage 都声称 S3 兼容 —— Oracle 的 S3 兼容性 UNVERIFIED）、邮件走 SMTP 抽象。

## 5. 风险与 Owner 决策

风险：
1. **核验风险**：本文 0 条 VERIFIED；关键数字（Oracle A1 额度与回收、Neon/Supabase 限额）都只来自搜索摘要，且多处出现页面间矛盾（Neon 0.5 vs 1 GB、AWS 6 vs 12 个月、Resend 1 vs 3 域名、Deno 10 h vs 15 h）。
2. **Oracle 免费层收紧**：2026 年社区报告额度下调与实例被禁用；空闲回收规则与“低流量个人应用”天然冲突。
3. **冷启动 / 暂停**：Neon 5 分钟、Koyeb 1 小时、Supabase 1 周、Aiven 空闲关机 —— 登录码类请求首包延迟或失败。
4. **邮件上限**：100–300 封/天；Resend 数据存美国（GDPR 需依赖 SCC/DPF）；Brevo/Mailjet 的 EU 数据驻留 UNVERIFIED。
5. **商用条款**：Vercel Hobby 与 GitHub Pages 禁止商用/SaaS；若 International 版未来收费，必须避开。
6. **单机单点 + 自管安全**：方案 A 的 PG 备份、补丁、TLS、媒体加密全部由 Owner 负责。
7. **超额自动计费**：GCP、Fly.io、R2、B2、Oracle PAYG 均可能自动计费；Netlify、Deno、Postmark、Workers 是“暂停/拒绝”型硬封顶。

Owner 需要决定：
1. 是否接受 Oracle 作为 0 EUR 主路线（需信用卡、home region 一次选定、回收风险）？选哪个 EU home region？
2. 是否允许升级 Oracle PAYG 以换取稳定性（打开计费口子，需设预算告警）？
3. International 版是否会商用（决定 Vercel/GitHub Pages 是否可用）？
4. 邮件供应商与日上限：Brevo / Mailjet（EU 公司，驻留未核实）还是 Resend（数据在美国）？
5. Whisper 策略：关闭 / 本地 worker / 浏览器端 spike / 按需付费 API（逐次授权）？
6. 是否在会话网络中放行第 0 节列出的域名，重跑本核查把关键条目升级为 VERIFIED？

## 6. Phase III 更新（2026-12-14）

- **Render：VERIFIED（本会话直接读取 https://render.com/docs/free）**
  - 15 分钟无入站流量即休眠。
  - 本地文件在重部署、重启或休眠后丢失，免费实例不能挂持久盘。
  - 免费 PG 1 GB，**创建 30 天后过期**，每个 workspace 只能有 1 个。
  - 免费 Web Service **禁止出站 25/465/587**（SMTP）。
  - 每月 750 实例小时。
  - 超出带宽后：有付款方式则计费；没有付款方式则暂停到月底。
  - 结论：不能作为持久化应用或邮件登录的主机，只能用于演示。
- **Oracle Always Free：ChatGPT 外部读取官方页面**
  - 1,500 OCPU-hours 和 9,000 GB-hours，约等于 2 OCPU + 12 GB；200 GB 块存储；5 个卷备份；存在闲置回收。
  - 另一份 ARM 文档写的是 3,000 / 18,000，**口径不一致**，设计按保守值处理。详见 07 号。
- **定向放行建议（交给 Owner，不自动执行，不开放全部公网）**：只放行 `docs.oracle.com`、`neon.com`、`supabase.com`、`developers.cloudflare.com`、`www.cloudflare.com`、`koyeb.com`、`www.brevo.com`、`www.mailjet.com`、`resend.com`、`aws.amazon.com`（已允许）。其余事实由 ChatGPT 外部核验，问题清单见 07 号 §6。
