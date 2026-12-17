# PHASE9-DEPLOYMENT-READINESS-REPORT

日期：2026-12-10　执行：Claude（实施方）　审批：Owner　复核：Codex
基线：main `5bb2614b1b92d42dbccd9c25d3066154dc84b820`（tree `33088ef`），本轮未变。
交付：Draft PR **[KIHL-11/language-ai-platform#106](https://github.com/KIHL-11/language-ai-platform/pull/106)**（分支 `claude/phase9-deployment-engineering`，head `06c7774`）。**未合并。**

> 说明：本会话中途换了一个新的云端容器。上一轮只保存在临时目录里的报告、AWS 蓝图和矩阵没有保留下来；本轮的全部交付物都提交在仓库里（`deploy/`、`docs/`）。

## 0. 结论

| 任务 | 状态 | 要点 |
|---|---|---|
| A — Required Checks | **阻塞，未修改** | 写入 Ruleset 27840424 时，本会话的 GitHub 代理返回 HTTP 403（"Write access to this GitHub API path is not permitted through this proxy"）。现有保护保持不变，没有 bypass actor。精确的手动步骤和 JSON 见 `docs/OWNER-LAUNCH-CHECKLIST.md` 与 `deploy/github/ruleset-27840424-required-checks.json` |
| B — 部署工程 | **完成（Draft PR #106），CI 全绿** | Terraform；可复现的 ARM64 和 x86_64 release；加固的 systemd 加 Caddy；角色隔离；secret 管理；健康检查、看门狗和自动回滚。在真实 systemd 下 **x86_64 和 ARM64 各 39/39 项检查通过** |
| C — AWS Staging 手册 | **完成** | `docs/DEPLOYMENT-AWS-STAGING-RUNBOOK.md` |
| D — 浏览器验收矩阵 | **完成** | `docs/BROWSER-ACCEPTANCE-MATRIX.md`：40 行（P0 25、P1 15），覆盖要求的 10 个分类；历史证据记为 ORIGINAL_EVIDENCE_UNAVAILABLE |
| E — Owner 启动清单 | **完成** | `docs/OWNER-LAUNCH-CHECKLIST.md`：每项都标明 Agent 能否完成，以及是否需要 Owner 授权、产生费用、涉及真实凭据、需要生产批准 |

本轮没有创建 AWS 资源、没有购买、没有部署、没有使用真实凭据、没有发送真实邮件、没有执行生产迁移、没有启用 Worker、没有合并任何 PR。

## 1. Task A — Required Checks（阻塞）

**当前状态**（读取于 2026-12-10）：Ruleset `main-protection-phase1` 只有三条规则：`non_fast_forward`、`pull_request`（只允许 merge）、`deletion`。`bypass_actors` 为空。

**尝试修改**：`PUT /rulesets/27840424` → HTTP 403（代理策略），Ruleset 没有任何变化。

**准备好的变更**：保留三条现有规则，只新增 `required_status_checks`：五个检查（GitHub Actions，app id 15368）加 `strict=true`。网页和终端两种操作方式见清单。

**仍然有效的前期核实**：
- 五个检查名称都与实际 check-run 一致；
- 它们所在的工作流在 main 上对所有指向 main 的 PR 都会触发，没有路径过滤，因此 docs-only PR 也会得到这五个检查；
- **在本 PR #106 上五个检查全部通过**。

## 2. Task B — 部署工程（Draft PR #106）

### 2.1 审查结论（实现前）

| 方面 | 结论 |
|---|---|
| 入口 | `uvicorn app:app`（在 `backend/` 下），一个进程同时提供 `/api/*` 和 `frontend/dist`（SPA），所以部署形态是"反向代理 → 单个 FastAPI 进程" |
| 会话边界 | 要求 `request.url.scheme == https` 并且与 origin 完全一致。因此 uvicorn 只信任来自 127.0.0.1 的 `X-Forwarded-Proto`，Caddy 保留 Host |
| 就绪状态 | Cloud 存储在第一个请求时惰性完成接线（preflight 通过后），拒绝后 30 秒内不重试。因此部署的健康检查额外直接执行 runtime preflight |
| 写路径 | 应用在 import 时会写 `backend/storage` 和 `backend/media`；Cloud 媒体写在 `CLOUD_MEDIA_ROOT` |
| 迁移 | `cloud_db.py`：`plan`、`apply`、`grant-runtime`、`preflight`。只由操作员执行，部署不会自动迁移 |
| Cloud 模式功能 | 词典需要 `DICTIONARY_DB_PATH` 指向的数据（否则返回 503）；媒体提取和 Realtime 只在个人模式下可用，Cloud 模式下关闭（符合设计） |

### 2.2 交付内容

| 分类 | 内容 |
|---|---|
| IaC | `deploy/terraform`：VPC、安全组（无 SSH，数据库只接受来自应用安全组的连接）、EC2（ARM64 默认、x86_64 备选，只允许 IMDSv2）、EBS 媒体卷、RDS PG16（35 天 PITR、强制 SSL、托管主密码、KMS、日志导出）、每环境一把 KMS key、最小权限 IAM、DLM 媒体快照（每 30 分钟一次的**计划**，不是保证，见 DEP-02 和 `PHASE9-FINAL-READY-GATE-REPORT.md`；另有每日快照保留 35 天）、每环境一个 SES 身份、SNS 告警、Budget |
| 可复现构建 | 两个锁文件：85 个包，全部按 hash 锁定，CPU 版 torch，**没有 CUDA 包**；`build-release.sh` 生成 `RELEASE.json` 和 `MANIFEST.sha256` |
| Linux 主机 | systemd：单个 worker、以 `lap` 用户运行、release 目录只读、`BindPaths`、`Restart=always`、启动次数限制（StartLimit）、内存上限 3G；加上 secrets 服务、健康检查 timer、Caddy（HSTS、安全头）、`lap-activate`（原子切换和自动回滚）、`lap-migrate`（只给操作员用，拒绝与 runtime 相同的 DSN）、`create-roles.sql` |
| Secret | 使用 SSM SecureString（每环境一把 KMS key）；只接受白名单内的名称；文件写在 `/run` 下；实例角色读不到 owner 的 DSN |
| 验证 | `validate-deployment.sh`（systemd 和 direct 两种模式），以及 `deploy-validate.yml`（CI，不连接 AWS） |

### 2.3 验证结果（全部是精确数字）

| 检查 | 环境 | 结果 |
|---|---|---|
| Terraform `fmt -check`、`init -backend=false`、`validate` | 本地 Terraform 1.17.3（AWS provider 6.75.0）；CI | 通过 |
| Checkov | 本地；CI | **0 项失败**（`.checkov.yaml` 中有 13 个经过审阅的例外，每个都写明理由） |
| 锁文件是否最新 | CI | 通过 |
| 可复现性：同一提交独立构建两次 | 本地 x86_64 | 302 个应用、前端和部署文件的 `MANIFEST` **完全相同**；venv 中 26,968 个文件除带路径的文件（`bin/*`、`pyvenv.cfg`、`RECORD`）外**完全相同**；venv 大小 1.5 GB（带 CUDA 时约 6 GB） |
| 导入全部重型 ML 库 | CI | aarch64 峰值 **533 MB**，x86_64 **550 MB**；CPU 版 torch，不可用 CUDA |
| **后端全量测试（使用 release 的 venv）** | CI | **aarch64：1053 通过、9 个允许的跳过；x86_64：1053/9** |
| **部署验证（真实 systemd）** | CI ubuntu-24.04 与 ubuntu-24.04-arm | **x86_64 39/39，aarch64 39/39**（run 48614192420） |
| 部署验证（direct 模式） | 本地 x86_64，PG 16.15，Caddy 2.6.2 | 36/36 |
| 永久门禁、Phase 8、Drill、collection | CI（PR #106） | 全部成功 |

**39 项检查**覆盖：
- **数据库角色**：模拟 RDS 的 master（不是超级用户，没有 BYPASSRLS）执行建角色脚本；以 `lap_owner` 执行 0001–0014 迁移，所有表都归它所有；runtime preflight 0014 通过；`lap-migrate` 的两种拒绝情况都生效。
- **Secret**：未知名称被拒绝；文件权限 0640 和 0400；`lap` 用户能读取 SMTP 密码文件。
- **服务**：单个 worker、以 `lap` 运行；release 目录不可写；8000 端口只在回环地址监听，从外部地址连接被拒绝；systemd 单元通过校验。
- **HTTPS**：经 Caddy 访问健康；直接用明文 http 访问被拒绝。
- **登录与数据**：邮件验证码（sandbox outbox）、`/me`、经 runtime 角色访问 Library。
- **持久化**：服务重启后会话仍然有效。
- **恢复**：`kill -9` 后 systemd 自动重启；看门狗在连续 3 次失败后重启服务。
- **部署**：被篡改的 release 被拒绝；故意制造的坏 release **自动回滚**，会话保持。
- **日志**：不包含验证码或密码。

### 2.4 验证中发现并修复的缺陷（都没有改动应用代码）

| # | 缺陷 | 后果 | 修复 |
|---|---|---|---|
| 1 | 后端在 import 时写入 `backend/storage` | release 只读时应用启动即崩溃 | systemd `BindPaths` 挂载到 `/var/lib/language-ai/{storage,media}` |
| 2 | Caddy 主动健康检查不带公开的 Host 和 X-Forwarded-Proto | 会话边界按设计拒绝这些探测，Caddy 把唯一的上游判为不可用，对所有请求返回 503 | 去掉主动检查，改由 systemd 和 timer 负责健康 |
| 3 | venv 的解释器是指向 /usr/bin 的绝对符号链接 | release 能否运行取决于解压工具 | 使用 `venv --copies` |
| 4 | 锁文件里没有 CPU 版 torch 的索引 | 无法安装 | 显式声明 extra index；所有包都受 hash 保护（pin 和 hash 不变） |
| 5 | `/run/language-ai` 属于 root:root 0750 | **真实 SMTP 读不到密码文件** | secrets 服务设置 `Group=lap` |
| 6 | `StartLimit*` 写在 `[Service]` 段 | systemd 静默忽略崩溃循环保护 | 移到 `[Unit]`（由 `systemd-analyze verify` 发现） |
| 7 | 坏 release 崩溃循环会耗尽启动次数限制 | **回滚时的 restart 被 systemd 拒绝，好的版本起不来** | `lap-activate` 和看门狗在重启前先执行 `reset-failed` |

另有几处只影响验证工具本身的问题，也已修复：
- 健康检查的 Origin 没带端口；
- 一个检查把 runuser 包装进程也计成了 worker；
- 端口检查依赖 `ss`；
- CI 中用 `setsid` 加 `timeout` 运行，防止 `kill -9 0` 误伤 runner；
- 验证环境补上 cloud-init 会写入的 `instance.env`。

### 2.5 ARM64 与 x86_64

- **ARM64**：依赖可以解析，全部有 aarch64 构件；导入重型库成功；后端全量 1053/9；部署 39/39。**已在 GitHub 的 ARM64 VM 上实测通过。**
- **x86_64 备选**：同样 1053/9 和 39/39。切换方法：在 tfvars 中设置 `cpu_architecture = "x86_64"`、`instance_type = "t3.medium"`，使用 x86_64 锁文件。
- **仍需在真实 EC2 上确认**：Graviton 实例上的 Whisper 模型首次下载和实际转写，以及加载模型后的内存峰值（runbook 第 3 节）。

### 2.6 CORE 部署 profile（V2-R1 第 7 步，**待 Owner / 独立审核**）

- 默认 release 仍是 FULL（`backend/requirements.txt`，`linux-<arch>.lock.txt`），运行时依赖的版本和哈希不变。FULL release 的变化：两项元数据（`RELEASE.json` 的 `profile`/`requirements`，以及列在 `MANIFEST.v2` 中的 `deploy/PROFILE`）；随 release 发布的 `deploy/requirements/` 目录现在还包含 `linux-*.core.lock.txt`、`build-tools.in` 和 `build-tools.lock.txt`；唯一的 sdist（eng-to-ipa）的构建方式（见下文「构建工具」）。
- CORE：`LAP_PROFILE=core build-release.sh`，lock 为 `linux-<arch>.core.lock.txt`（由 `requirements-core.txt` 生成，以 FULL lock 为约束；`lockfile-tool.py subset` 证明版本和哈希与 FULL 完全一致），tarball 为 `language-ai-<sha>-<arch>-core.tar.gz`，由同一个 `release-build.yml` 构建和签名，SEC-07 验证路径与 FULL 相同。
- 生产 CORE venv 的构建方式（详见 `deploy/README.md`「How the production CORE venv is built」）：**不含 pip**（`venv --without-pip`）；用 release 之外的独立工具 venv 中按哈希锁定的 pip 26.3.1，`--require-hashes --no-deps --only-binary :all:` 按 CORE lock 安装（eng-to-ipa 除外，见下条）；**保留字节码**（构建时 `compileall --invalidation-mode checked-hash`）；解释器为指向 `/usr/bin/python3.12` 的符号链接（信任策略允许的唯一绝对链接）。
- 构建工具（A2-2，两个 profile 相同，详见 `deploy/README.md`「Build tools」）：所有构建或编译 lock 的 workflow 都把 uv 固定为 0.13.17，并按架构固定其发布包的 sha256（setup-uv `checksum`，取自官方 release 发布的校验和；`deploy/scripts/check-uv-pins.py` 逐一检查版本和校验和）；签名构建 job 不使用任何缓存（`enable-cache: false`、`UV_NO_CACHE=1`）；pip 和 setuptools 由 `deploy/requirements/build-tools.lock.txt` 按哈希锁定；唯一只有 sdist 的包 eng-to-ipa 0.0.2 用锁定的 setuptools 84.2.1 以 `--no-build-isolation` 从按哈希校验的 sdist 构建一次，其余全部只装 wheel（FULL `uv --no-build`，CORE `--only-binary :all:`），因此构建期不会下载任何未锁定的构建依赖。安装在隔离的空 `HOME`、无 pip/uv 配置、无缓存的环境中进行，所以「无缓存」现在也覆盖构建依赖。根因：uv 为 `--copies` venv 构建 sdist 时使用 `/usr/bin/python` 而不是 venv 的 python3.12，冷缓存时会报 `No module named 'setuptools'`（本地 uv 0.13.17 已复现），CI 中被缓存的 wheel 掩盖。
- 这**不等同于** A4 的测量方法（A4 不带哈希、重新解析、由 pip 写 timestamp 字节码）。Owner 规则：A4 的无 pip 测量不得自动等同于生产方案；本方案需经审核。
- 每种架构的实测大小由 `deploy-validate.yml` 的 `CORE release (<arch>)` job 输出，写入 PR #106。
- CORE tarball 现在也在两种架构上完整运行 `validate-deployment.sh systemd`（systemd + Caddy + PostgreSQL，`Release + deployment (<arch>, core)`，使用 CORE 自己签名的 harness 变体），健康检查从经过验证、属主为 root 的 release 运行，不再使用可写副本。
- 主机期望哪个 profile 尚未固定（A2-1，延后，由 Owner 决定）。

## 3. Task C — AWS Staging 操作手册

`docs/DEPLOYMENT-AWS-STAGING-RUNBOOK.md`，内容包括：
- 架构图；
- 每一步的执行人、费用和凭据；
- 资源级月度成本，**staging 约 $56–61**（官方单价）；
- Budget 告警，$70；
- staging 专用的 SES 身份和凭据（`ses:FromAddress` 限定、保持 sandbox）；
- RDS 保留 35 天；
- RPO：数据库约 5 分钟（≤ 15 min），综合最坏约 32 分钟（≤ 1 h）；
- RTO 预算 1–2 小时（≤ 4 h，以演练实测为准）；
- 一致性快照（媒体快照时间 Ts 加数据库 PITR 到 Ts − 2 分钟）；
- 不依赖 BYPASSRLS 的逐 Owner 恢复校验，加上 PASS 标准；
- 资源清理清单；
- production 的不同之处，以及需要独立批准的说明。

## 4. Task D — 浏览器验收矩阵

`docs/BROWSER-ACCEPTANCE-MATRIX.md`：
- 历史证据：**ORIGINAL_EVIDENCE_UNAVAILABLE**，不认定任何历史 PASS；
- 覆盖 10 个分类：Authentication、Library、Listening、Dictionary、AI Chunk、Study Bank、Daily Review、Topic Mock、Persistence、Tenant Isolation；
- 共 40 行，P0 25、P1 15；
- 每行写明：现有自动覆盖（浏览器 E2E、后端、前端测试文件）、缺失的覆盖、真实浏览器操作步骤、客观验收标准；
- 当前已有真实浏览器覆盖：12 行完整、1 行部分（LI-01）；另外 AU-09 由部署验证覆盖。

## 5. Task E — Owner 启动清单

`docs/OWNER-LAUNCH-CHECKLIST.md`：共 22 步，每步标出 A（Agent）、O（Owner）、$（费用）、K（真实凭据）、P（生产批准）。

**需要 Owner 亲自完成的关键项**：
- Required Checks（第 0 步）；
- 合并 #106；
- AWS 账户和 Terraform 状态 bucket；
- 激活成本分配标签；
- `terraform apply`（产生费用）；
- DNS；
- SES 验证；
- SMTP、数据库和 auth 凭据（真实凭据）；
- 词典数据；
- staging 迁移授权；
- 一次真实登录测试邮件；
- 恢复演练授权。

**Production 的任何一步都需要独立批准。**

## 6. 环境变更

为了得到可复现的锁文件并完成 Terraform 校验，本会话的 Default 环境新增了三个允许的主机：
- `download.pytorch.org` 和 `download-r2.pytorch.org`：CPU 版 torch；
- `registry.terraform.io`：AWS provider。

可以在 Settings 中删除；CI 不依赖它们。

## 7. 剩余风险

1. Required Checks 尚未启用（Task A 阻塞）：在 Owner 完成配置前，main 只受现有的三条规则保护。
2. 真实 AWS 上尚未验证的部分：
   - Graviton 上的模型加载和实际内存峰值；
   - ACME 证书签发；
   - SES 的 DKIM；
   - RDS 的 `rds.force_ssl` 与 CA bundle；
   - 实测的 PITR 耗时（RTO）。

   这些都在 runbook 第 3 和第 5 节中列为 staging 首次执行时的验收步骤。
3. 词典数据的来源和导入需要 Owner 决定。没有数据时点词查词返回 503 并降级。
4. 若将来扩容到多 worker，必须先改造 SMTP 限流（`docs/CLOUD-EMAIL-DELIVERY.md` §4a）。

## 8. 建议的下一步

1. Owner 按清单第 0 步启用五个 Required Checks 和 strict，然后由 Agent 验证阻断效果。
2. Owner 审阅并授权合并 #106。
3. Owner 授权 staging 的 `terraform plan` 和 `apply`，再按 runbook 执行。

## 9. 最终 CI 确认（PR #106 head `adea76a`）

| Run | 工作流 | 结果 |
|---|---|---|
| 48615948068 | Deployment validation（isolated, no AWS） | **success**：Terraform 与 Checkov、锁文件，以及两种架构的 release 与部署：**x86_64 39/39、aarch64 39/39**（真实 systemd）；后端测试（release 的 venv）**1053 通过 / 9 跳过**，两种架构相同；两种架构上 `lap-activate` 都执行了 **ROLLED BACK** |
| 48615948047 | Disposable Cloud Chromium E2E（永久门禁） | success |
| 48615948302 | Phase 8 cloud foundation | success |
| 48615948078 | Backup, restore and 0014 rollback drill | success |
| 48615948077 | Browser E2E dependency and collection gate | success |

本节之后的提交只修改文档，不改变以上结论。
