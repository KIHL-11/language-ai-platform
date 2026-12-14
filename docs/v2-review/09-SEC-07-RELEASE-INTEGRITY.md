# 09 — SEC-07 专项审核：Release 来源、签名与 root 执行边界（#106）

- 对象：#106 `claude/phase9-deployment-engineering` @ `173c8c6b2624accaab6eb77301f9b2a4e570856d`。只读审核，**没有修改 #106**。
- 作者：Claude（独立审核，2026-12-14）。这不是 Codex 独立复核，原生 `security_review` 仍为 null。
- 方法：源码阅读。下文的复现步骤只能在一次性 VM 或 CI 中执行，**本轮没有执行**。

## 1. 源码证据

| # | 事实 | 位置 |
|---|---|---|
| E1 | 下面四个**以 root 运行**的 unit 都直接执行 `current` 指向的 release 中的脚本：`language-ai-media-check.service`（`lap-check-media`）、`language-ai-secrets.service`（`lap-fetch-secrets`，Group=lap，User 仍为 root）、`language-ai-healthcheck.service`（`lap-healthcheck --watchdog`）、`language-ai-backup-check.service`（`lap-recovery-point`）。这些 unit 都没有设置 `User=` | `deploy/host/systemd/*.service`（`ExecStart=/opt/language-ai/current/deploy/host/bin/...`） |
| E2 | 只有应用本身以 `User=lap` 运行 | `language-ai.service:21-22` |
| E3 | `MANIFEST.sha256` 只覆盖 `backend frontend deploy`，**不包含 `venv/`** | `deploy/scripts/build-release.sh:62` |
| E4 | `lap-activate` 以 root 执行**新 release 的** `venv/bin/python`：先做 Python 版本断言，再以新代码运行 `scripts/cloud_db.py preflight`，最后运行新 release 的 `lap-check-media`。这一切都发生在切换之前 | `deploy/host/bin/lap-activate:30,33-34,38` |
| E5 | manifest 和 `RELEASE.json`（含 `manifest_sha256`、`lockfile_sha256`）都**在包内**，同一通道还生成 `.tar.gz.sha256`。没有任何独立于包的信任锚 | `build-release.sh:62-79` |
| E6 | CI workflow 没有 `id-token: write`、artifact attestation 或签名步骤 | `.github/workflows/deploy-validate.yml` |
| E7 | release 通过 S3 bucket 分发。实例角色只有 `GetObject`（`releases/*`），写入者是有 S3 写权限的人或系统，不受包签名约束 | `deploy/terraform/iam.tf:69-79`、`compute.tf:76-110`；runbook 第 8 步 |
| E8 | 切换是原子的：`ln -sfn` 指向 `current.next` 后 `mv -T`。release 目录对 `lap` 不可写（CI 断言 “release directory is not writable by the service user” 通过） | `lap-activate:42`；validate 日志 |
| E9 | 回滚时切回 `previous`，**没有重新校验** `previous` 的 manifest | `lap-activate:67` |
| E10 | `lap-install-host` 从 release 中复制 systemd unit、Caddyfile 和 app.env 到 `/etc` | `lap-install-host:8-10` |

## 2. 风险是否成立

**成立**，严重级别 **Medium**。前提是攻击者已有以下任一能力：

1. 能写入 release bucket 的 `releases/*`。例如泄露的 CI 或运维 AWS 凭据，或者过宽的 IAM。
2. 能在 Owner 下载和上传之间替换包（运维工作站被入侵）。
3. 能写 `/opt/language-ai/releases/`。这要求已经是 root，所以不构成新增风险。

满足 1 或 2 时，下一次 `lap-activate` 就会让 root 执行攻击者的代码（E4），而且早于健康检查。即使发现异常后回滚，也已经执行过了。之后的每次服务启动（E1 media check）和每次 timer 触发（healthcheck、backup-check）还会持续以 root 执行。`MANIFEST.sha256` 是包内自带的，攻击者可以重新生成（E5），因此它只能防止意外损坏，防不了恶意替换。venv 完全不在 manifest 之内（E3），连意外损坏也检测不到。

**不成立的部分**：
- 应用进程（`lap`）无法篡改 release（E8）。
- 原子切换本身是安全的。
- 应用层漏洞不能直接提升到 root 代码执行，因为 release 目录不可写。

## 3. 最小修复方案（按收益排序）

| # | 修复 | 改动范围 |
|---|---|---|
| F1 | **来源签名**：CI 构建后执行 `actions/attest-build-provenance`，为 tar.gz 生成 GitHub artifact attestation（需要 `id-token: write` 和 `attestations: write`）。`lap-activate` 在解包前用 `gh attestation verify <tar.gz> --repo KIHL-11/language-ai-platform --signer-workflow .github/workflows/<release>.yml` 校验，并要求 `source-ref` 为 main 或 tag。无网络的主机可以由运维先在工作站校验，再把带 attestation bundle 的包传过去，主机侧用 `--bundle` 离线校验 | workflow、`lap-activate`、runbook |
| F2 | **把 root 执行面从 release 中移出**：`lap-check-media`、`lap-fetch-secrets`、`lap-healthcheck`、`lap-recovery-point` 和 `lap-activate` 在 `lap-install-host` 时安装到 `/usr/local/sbin/`（root:root 0755）。四个 root unit 的 `ExecStart` 改为这些路径。升级这些工具必须显式重跑 `lap-install-host`（它会校验来源），不再随 `current` 切换自动生效 | 4 个 unit、`lap-install-host` |
| F3 | **manifest 覆盖 venv**：在 manifest 中加入 `venv/` 的文件哈希（排除 `__pycache__`），或为 venv 单独生成 `VENV.sha256` 并纳入 `RELEASE.json`。`lap-activate` 先校验，再执行 `$new/venv/bin/python` | `build-release.sh`、`lap-activate` |
| F4 | **preflight 降权**：E4 中执行新代码的 preflight 改为 `runuser -u lap --`（或 `systemd-run --uid=lap` 加沙箱）。root 只负责符号链接切换和 `systemctl` | `lap-activate` |
| F5 | **回滚前重新校验** `previous` 的 manifest（和 F1 的 attestation），失败则停止并告警，不切换 | `lap-activate` |

F1 和 F2 合在一起就能关闭主要风险：签名阻止恶意包被激活，root 不再跟随 release 内容执行代码。F3–F5 是纵深防御。这五项都不改变 DEP-03 的 fail-closed 行为。

## 4. 回归测试（在 `validate-deployment.sh` 中增加，CI 一次性 VM 上运行）

| 测试 | 期望 |
|---|---|
| 未带 attestation 的包 | `lap-activate` 退出 1，`current` 不变，**新 release 中的任何文件都没有被执行**（用会写入哨兵文件的 `venv/bin/python` 验证：哨兵文件不存在） |
| attestation 的 signer workflow 或 repo 不匹配 | 同上 |
| 篡改 `venv/lib/.../site-packages` 中的一个文件（F3） | 退出 1，哨兵文件不存在 |
| 4 个 root unit 的 `ExecStart` | `systemctl show -p ExecStart` 不包含 `/opt/language-ai/` |
| 切换 `current` 到另一个 release 后 | 媒体检查执行的仍是 `/usr/local/sbin/lap-check-media` |
| preflight 运行身份（F4） | preflight 写入的哨兵文件 owner 为 `lap` |
| 篡改 `previous` 后触发回滚（F5） | 拒绝回滚，日志写明原因，并由告警报出 |
| 现有 63 项（含 DEP-03 和失败重启回滚） | 全部仍然通过，双架构 |

## 5. 对 #106 的建议

- 把 SEC-07（E1–E10、F1–F5）加入 #106 的 Codex 安全复核清单，与 “Root media-check service 与 Release Integrity” 一起审查。
- 实施时机：在 #106 的下一次基线刷新时一起提交（Owner 已要求避免反复触发双架构 CI）。实施前需要 Owner 批准对 #106 的修改。
- 在这些修复落地之前，不建议在任何真实环境中执行 `lap-activate`。#106 本来就禁止 AWS apply，这一点与现状一致。
