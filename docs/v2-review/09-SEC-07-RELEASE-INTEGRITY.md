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

## 6. Phase IV 细化（2026-12-15，Owner 决定 R3 之后）

Owner 决定：保留 #106 架构，SEC-07 作为**真实环境 Release Activation 的阻塞项**。另外明确：**只把脚本移到 root-owned 路径不等于信任链安全**，必须证明未经验证的 release 在安装、激活和更新三个阶段都无法执行高权限代码。本节仍是只读设计，**没有修改 #106**。

### 6.1 补充证据（#106 @ `173c8c6`）

| # | 事实 | 位置 | 含义 |
|---|---|---|---|
| E11 | 安装步骤只写“extract into `/opt/language-ai/releases/`”；验证脚本以 root 执行 `tar -xzf`，没有安全解包选项，也没有在解包前做任何校验 | `deploy/README.md:53`、`validate-deployment.sh:72-73` | root 下的 GNU tar 默认保留属主和权限位（含 setuid）；包内的符号链接、硬链接和设备文件在校验之前就已落盘 |
| E12 | `lap-activate` 和 `lap-install-host` **本身就在 release 包里**，由运维从包内路径执行 | `deploy/README.md:15,53,59` | **校验器来自被校验的对象**：被替换的包可以带一个“什么都不校验”的 `lap-activate`。F2 只迁移 4 个 unit 不够，必须先解决这个自举问题 |
| E13 | 切换后的健康检查以 root 执行 `$root/current/deploy/host/bin/lap-healthcheck`，即新 release 的代码 | `lap-activate:46` | 又一个 root 执行面（E4 之外） |
| E14 | `lap-install-host` 把 release 中的全部 `*.service` / `*.timer` 安装到 `/etc/systemd/system/` 并 enable | `lap-install-host:9,21` | 包内的 unit 可以定义任意 root `ExecStart`。即使工具已迁移到 `/usr/local/sbin`，unit 文件本身也是执行面 |
| E15 | `LAP_MEDIA_CHECK`、`LAP_RESTART_CMD`（后者不加引号直接执行）可以通过环境变量覆盖 | `lap-activate:20,38` | 测试钩子留在了生产路径。需要 root 环境才能利用，风险低，但会破坏“只执行已验证代码”的可证明性 |
| E16 | 回滚只对比 `previous` 符号链接；没有版本单调性检查 | `lap-activate:41,58,64-67` | 已签名的旧版本（含已知漏洞）可以被重新激活（降级攻击） |

### 6.2 目标信任链

```text
信任锚（T0，安装在包外，root:root）
  /usr/local/sbin/lap-verify-release   ← 唯一允许执行的校验器
  /etc/language-ai/trust-policy        ← repo、signer workflow、允许的 source-ref、OIDC issuer、最小版本
        │ 只接受 tar.gz + attestation bundle（下载到 /var/lib/language-ai/incoming，root 0700）
        ▼
① 校验 tar.gz 的 sha256 = attestation subject digest，签名身份符合 policy      ← 解包之前，零代码执行
② 安全解包到临时目录                                                         ← 只解包，不执行
③ 校验包内 MANIFEST（含 venv）、RELEASE.json 中的 commit = 目录名 = attestation 的 commit
④ 写入 /var/lib/language-ai/verified/<sha>（digest、时间、policy 版本），mv 到 releases/<sha>
        ▼
lap-activate（/usr/local/sbin）：只接受有 verified 记录的 release；全部 root 操作只用包外工具；
新 release 的代码只以 lap 身份运行
```

### 6.3 F1–F5 细化（加上新增的 F6–F8）

| # | 细化后的要求 | 对应证据 | 不做会怎样 |
|---|---|---|---|
| **F1 签名信任锚** | ① CI 用 `actions/attest-build-provenance` 为 tar.gz 生成 attestation（`id-token: write`、`attestations: write`），只在 main 或 `v*` tag 的 workflow 中运行。② 校验命令固定为 `gh attestation verify <tgz> --repo KIHL-11/language-ai-platform --signer-workflow KIHL-11/language-ai-platform/.github/workflows/<release>.yml --source-ref refs/heads/main`（或 tag 模式）`--deny-self-hosted-runners`。主机离线时改用 `--bundle` 加 `--custom-trusted-root`。③ policy 文件和校验器属于 T0，**只能**通过自举流程（6.4）安装或更新。④ 信任链的强度依赖 main 的保护规则：release workflow 文件的修改必须经过 PR 审查（现有 ruleset 需复核是否覆盖 `.github/workflows/`） | E5、E6、E7、E12 | 任何拥有 bucket 写权限的人都能投放可被激活的包 |
| **F2 root 执行面清零** | ① 所有 root 执行的程序（`lap-activate`、`lap-install-host`、`lap-check-media`、`lap-fetch-secrets`、`lap-healthcheck`、`lap-recovery-point`、`lap-verify-release`）都安装在 `/usr/local/sbin`，root:root 0755，所在目录同样不可被非 root 写入。② unit 文件**不再从 release 复制**，而是由 T0 工具渲染。或者在安装时执行 lint：没有 `User=` 的 unit，其 `ExecStart`/`ExecStartPre`/`ExecStartPost` 必须全部位于 `/usr/local/sbin`，否则拒绝安装。③ `lap-healthcheck` 的调用改为包外路径（E13）。④ 工具升级只能走 `lap-install-host --upgrade-tools <已验证 release>`，并且该命令执行的是**已安装的旧版** `lap-install-host`，由它校验后再替换自己 | E1、E10、E12、E13、E14 | 激活或重启时 root 执行包内代码 |
| **F3 完整制品校验** | ① 外层：tar.gz 的 digest 由 F1 的 attestation 绑定。② 内层：MANIFEST 覆盖 `backend/`、`frontend/`、`deploy/`、**`venv/`**（排除 `__pycache__`、`*.pyc`），并记录符号链接的目标（`venv/bin/python` → 系统 python3.12 的路径必须在白名单内）。③ `RELEASE.json` 中的 `manifest_sha256` 必须等于实际 MANIFEST 的哈希（外层已签名，所以内层可信）。④ 激活时再做一次完整 MANIFEST 校验，防止 verified 之后被改动（release 目录只有 root 可写，这是纵深防御） | E3、E5 | venv 中被替换的 site-packages 以 lap 身份运行，可以读取 secrets |
| **F4 preflight 降权** | ① 激活之前所有执行新代码的步骤（Python 版本检查、`cloud_db.py preflight`）都改为 `systemd-run --uid=lap --gid=lap --property=ProtectSystem=strict --property=NoNewPrivileges=yes --property=PrivateTmp=yes --wait --pipe`，或者至少 `runuser -u lap --`。② preflight 只拿到 runtime DSN（与应用相同的权限），不拿 owner DSN。③ 不把 root 的环境变量传给 preflight | E4 | 激活前 root 执行包内代码 |
| **F5 回滚校验** | ① 回滚目标必须有 verified 记录，并通过 MANIFEST 复检。② 失败时**不切换**，执行 `systemctl stop language-ai`（fail-closed，维护页由 Caddy 提供），并记录告警。③ 原则：**宁可停服，也不运行未验证代码** | E9 | 被篡改的 `previous` 在回滚时以 root（经 E13）或 lap 身份执行 |
| **F6 安全解包（新增）** | ① 只在 ① 签名校验通过后才解包。② 解包前用 `tar -tvzf` 列出条目并拒绝：绝对路径、含 `..` 的路径、不以 `<sha>/` 开头的路径、硬链接、设备文件、FIFO、setuid/setgid 位、world-writable 位、目标越出 release 根目录的符号链接。③ 解包选项为 `--no-same-owner --no-same-permissions --no-overwrite-dir --delay-directory-restore`，解到新建的空临时目录，然后执行 `chown -R root:root` 和 `chmod -R go-w`。④ 解包结果按 F3 复检之后，才 `mv` 到 `releases/<sha>`；目标已存在时拒绝 | E11 | 校验之前就有恶意条目落盘（例如通过符号链接覆盖 `/etc` 中的文件） |
| **F7 降级防护（新增）** | `RELEASE.json` 增加单调递增的 `release_index`（CI 生成：tag 序号或 main 的 commit 计数）。policy 记录 `min_release_index`，每次成功激活后提升到当前值减 N（N=1，即只允许回滚到上一个版本）。更早的版本需要运维显式传入 `--allow-downgrade`，并写入审计日志 | E16 | 已签名但有漏洞的旧版本被重新投放 |
| **F8 去掉生产环境中的测试钩子（新增）** | `LAP_MEDIA_CHECK`、`LAP_RESTART_CMD`、`LAP_ROOT` 只在 `LAP_TEST_MODE=1`，并且 `/etc/language-ai/test-mode` 存在时生效。生产 profile 的 lint 要求这个文件不存在 | E15 | 可证明性缺口 |

### 6.4 自举（首次安装和 T0 更新）

“第一个校验器从哪里来”是这条信任链里唯一需要人工信任的步骤：

1. Owner 在自己的工作站上执行 F1 的 `gh attestation verify`（工作站上的 `gh` 来自官方渠道）。
2. 从已验证的 tar.gz 中**只取出** T0 文件（`lap-verify-release`、policy 模板、`lap-install-host`），用 `install -o root -g root -m 0755` 放到主机上。传输通道是 SSH，它只负责传输；可信来自工作站上完成的校验。
3. 主机上运行的第一个命令是 `/usr/local/sbin/lap-verify-release <tgz> <bundle>`，用它校验整个包。从这一步开始，主机不再执行任何未经验证的包内代码。
4. 记录 T0 文件的 sha256（写进 runbook 和 #115 审批记录），以后每次 `--upgrade-tools` 都对比并记录新的值。

### 6.5 回归测试（补充 §4，全部在一次性 VM / CI 中执行）

所有“拒绝”类测试都使用**哨兵包**：包里的 `venv/bin/python`、`lap-activate`、`lap-healthcheck`、`*.service` 被执行时都会写一个哨兵文件。测试统一断言：**没有任何哨兵文件，`current` 不变，releases 下没有新目录。**

| 测试 | 阶段 | 期望 |
|---|---|---|
| 未签名 tar.gz | 安装 | `lap-verify-release` 拒绝；不解包 |
| signer workflow、repo 或 source-ref 不符；自托管 runner 签名 | 安装 | 拒绝 |
| 签名有效但 tar.gz 被追加了一个字节 | 安装 | digest 不符，拒绝 |
| 包含 `../etc/x`、`/etc/x`、硬链接、设备文件、setuid 位、越界符号链接（各一个用例） | 安装 | 列表阶段拒绝；目标路径不存在 |
| 在 verified 之后篡改 `venv/lib/.../site-packages/x.py` | 激活 | F3 复检拒绝；哨兵文件不存在 |
| 包内带一个会写哨兵文件的 `lap-activate` 和 `lap-healthcheck` | 激活 | 实际运行的是 `/usr/local/sbin` 下的版本；哨兵文件不存在 |
| 包内 unit 带 root `ExecStart=/opt/language-ai/...` | 安装 | lint 拒绝 |
| 4 个 root unit 的 `ExecStart` | 安装后 | `systemctl show -p ExecStart` 都在 `/usr/local/sbin` |
| preflight 身份 | 激活 | 哨兵文件的属主是 `lap`；preflight 环境中没有 owner DSN |
| 篡改 `previous` 之后让新 release 健康检查失败 | 回滚 | 不切换，服务 stopped，日志写明原因 |
| 投放 `release_index` 更低的签名包 | 激活 | 拒绝；带 `--allow-downgrade` 时允许并写审计日志 |
| 生产 profile 下设置 `LAP_RESTART_CMD` | 激活 | 被忽略 |
| `--upgrade-tools` 使用未签名包 | 更新 | 拒绝；T0 文件哈希不变 |
| 现有 63 项（含 DEP-03、失败重启回滚） | — | 全部仍通过，x86_64 和 aarch64 |

### 6.6 待验证（不能写成已证实）

- `gh attestation verify --bundle --custom-trusted-root` 的离线校验流程：需要在一次性 VM 中实测（本会话未执行）。
- 现有 ruleset 是否要求修改 `.github/workflows/` 必须经过 PR 审查：需要 Owner 在设置中确认（本会话不修改 ruleset）。
- 在 aarch64 上用 `systemd-run --uid=lap` 加沙箱属性执行 preflight：需要和 DEP-03 一样，在真实 systemd 的 CI 中验证。**不得**在共享会话文件系统中以 PID 1 启动 systemd。
