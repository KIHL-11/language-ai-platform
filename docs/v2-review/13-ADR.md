# 13 — Architecture Decision Records（Phase IV）

- 日期：2026-12-15。
- 编号用 `ADR-R-xx`，避免与 #116 中 Codex 的 `ADR-01…07` 冲突。如果 Codex 采纳，可以重新编号并入 `docs/v2/ARCHITECTURE.md`。
- 状态：ADR-R-01 和 ADR-R-02 由 Owner 在 Phase IV 中**裁决（ACCEPTED）**。ADR-R-03 为 **PROPOSED**：依据是 10 号的实测数据，待 Owner 确认。
- 本文件只记录设计决策，不授权任何实施、合并或部署。

---

## ADR-R-01 Phase 8 B 系列（#81–#85）按功能移植，不合并历史分支

**状态**：ACCEPTED（Owner，Phase IV，R2）

**背景**
- #81–#85 都基于 `eb7e902`，main 已领先 135 个提交。
- trial merge 时，#81 有 3 个冲突文件，#85 有 7 个。
- 迁移编号 0010–0013 已被冻结，runner 永久拒绝（11 号）。
- B1 的清理 worker 需要跨 owner 处理 outbox，而 0014 在 `cloud_media_cleanup_outbox` 等表上启用了 `FORCE ROW LEVEL SECURITY`，策略为 `owner_user_id = current_setting('app.current_owner', true)`（`backend/migrations/postgresql/0014_library_row_level_security.up.sql:10-13`）。

**决策**
1. 不合并、不 rebase #81–#85。按 11 号的 P-1…P-5，把每个功能在当前 main 上重新实现，作为独立的小 PR，并链接回原 PR 作为来源。
2. 0010–0013 永久保留为冻结编号。新迁移从 **0015** 起，编号**由 #115 统一分配**；实施前重新核验 main 上的最新编号和 runner 的允许列表。
3. **不批准 BYPASSRLS 维护角色**（这同时修正了 11 号 P-2 中的建议）。清理 worker 采用下面的“逐租户执行”设计。

**清理 Worker 设计（无 BYPASSRLS）**

| 组成 | 设计 |
|---|---|
| 租户发现 | 新表 `cleanup_owner_queue(owner_user_id text PRIMARY KEY, enqueued_at timestamptz)`，**只存 owner ID，不存内容**。outbox 插入时由触发器 upsert 到这张表。触发器函数属于迁移 owner，`SECURITY DEFINER`，并固定 `search_path`。runtime 角色对这张表**没有任何直接权限** |
| Worker 角色 | `lap_worker`：LOGIN、**NOBYPASSRLS**、NOSUPERUSER。权限：对 `cleanup_owner_queue` 有 SELECT 和 DELETE；对 outbox 和媒体资产表只有完成清理所需的 SELECT/UPDATE/DELETE，**仍然受 RLS 约束**。没有 DDL，不是任何表的 owner |
| 逐租户执行 | 每处理一个 owner 就开一个新事务：`set_config('app.current_owner', <id>, true)`（事务内有效，与 `services/library/postgres.py:557-566` 现有模式相同），然后在 RLS 下处理该 owner 的 outbox，处理完成后删除 queue 行，最后提交。一个事务内**绝不**切换 owner |
| 文件删除 | 只删除由数据库行推导出的路径。先 `realpath` 规范化，再要求路径位于 `media_root/<owner_hash>/` 之下，否则拒绝并告警。删除顺序：先把行标记为删除中，然后删除文件，最后删除行（可重复执行） |
| 进程隔离 | 独立的 systemd unit，`User=lap-worker`，有自己的 DSN 文件（root 0600，通过 `LoadCredential` 传入），使用与应用相同的沙箱，只对媒体根有写权限 |
| 启用 | 默认关闭。由 Owner 批准后开启（V2-04 中已有此要求） |

**备选方案**

| 方案 | 不采用的原因 |
|---|---|
| A. 合并或 rebase #81–#85 | 冲突多，会触碰冻结编号；评审对象是 135 个提交之前的代码 |
| B. BYPASSRLS 维护角色 | 一旦被攻破可以读取全部租户的数据；Owner 未批准 |
| C. SECURITY DEFINER 函数直接列出 owner ID | 可行，但每次调用都绕过 RLS 读取 outbox。queue 表把“跨租户可见”的范围缩小到 owner ID 一列，并且更容易审计 |
| D. 由应用进程在请求中顺带清理 | 只能清理活跃用户的数据；会增加请求延迟；与“进程内单 worker”冲突 |

**风险**
- 触发器增加了写路径的开销：outbox 写入频率很低，可以接受。
- owner ID 本身是标识符：不含学习内容，worker 日志中只记录哈希。
- queue 与 outbox 不一致：worker 处理完一个 owner 后，在 RLS 下重新检查是否还有剩余；有剩余就重新入队。

**验收条件**
1. 新迁移号 ≥0015（由 #115 分配），已加入 runner 的允许列表和 manifest，并且 down 迁移可用。
2. 合成双租户测试：
   - worker 处理 A 时，在同一事务中查询 B 的行返回 0 条；
   - `lap_worker` 的 `rolbypassrls = false`；
   - runtime 角色对 queue 的 SELECT 被拒绝；
   - 路径越界的媒体行被拒绝，文件仍然存在；
   - 中途 kill 之后重新运行，结果正确（幂等）。
3. 0014 的 RLS 回归、0009/0014 的备份恢复 CI 全部通过。
4. 原有的 #81 测试以移植后的形式保留，不删减断言。

---

## ADR-R-02 保留 #106 部署架构，以签名信任链作为 Release Activation 的前置条件

**状态**：ACCEPTED（Owner，Phase IV，R3）

**背景**
- 09 号 E1–E16：root 执行面跟随 release 内容。
- 校验器本身也在包内（E12）。
- manifest 不覆盖 venv，并且没有包外的信任锚。
- 解包发生在校验之前（E11）。
- 没有降级防护。

**决策**
1. 保留 #106 的部署架构（Caddy → uvicorn → PG，原子切换和自动回滚，DEP-01/02/03）以及已有的工程成果。
2. SEC-07 纳入正式安全审核范围。**在 09 号 §6.3 的 F1–F8 实施，并且 §6.5 的测试通过之前，不在任何真实环境中执行 Release Activation。**
3. 信任链的定义是：**在安装、激活和更新三个阶段，未经验证的字节都不能以 root 身份执行**；激活前执行新代码的步骤一律以 `lap` 身份运行。只把文件迁到 root-owned 路径**不算**满足这一条，还必须同时解决自举（09 号 §6.4）和 unit 文件来源（F2-②）两个问题。
4. 本轮不修改 #106。实施放在 #106 下一次基线刷新时进行，需要 Owner 批准修改范围。

**备选方案**

| 方案 | 不采用的原因 |
|---|---|
| A. 维持现状，只依赖 S3 IAM | 写入凭据一旦泄露就直接得到 root 执行；信任集中在 IAM 配置上 |
| B. 只做 F2（移动路径） | 仍然执行包内的 `lap-activate` 和 unit（E12、E14），信任链没有闭合 |
| C. 自建 GPG 或 minisign 密钥签名 | 需要管理私钥（存放、轮换、泄露）。GitHub attestation 把身份绑定到 workflow，不需要长期私钥 |
| D. 容器镜像加 cosign | 需要重做 #106 的 systemd 和沙箱模型，对单机免费主机属于过度设计 |

**风险**
- 依赖 GitHub 和 Sigstore 的可用性：离线 bundle 可以缓解，这一点待实测（09 号 §6.6）。
- 信任最终落在 main 的保护规则上：ruleset 是否覆盖 workflow 文件需要 Owner 确认。
- 自举步骤依赖 Owner 工作站的完整性：这一步写进 runbook，并记录 T0 哈希。

**验收条件**
1. 09 号 §6.5 的全部用例在 x86_64 和 aarch64 上通过；现有 63 项不回退。
2. 所有拒绝类用例的哨兵断言都为“未执行”。
3. 独立的 Codex 安全复核把 SEC-07 列为审核项。原生 `security_review` 保持如实记录，不写成 PASS。
4. Oracle profile（07 号准入第 7 项）和 AWS profile 使用同一套信任链。

---

## ADR-R-03 依赖拆分为 CORE / LOCAL AI / PROVIDERS，保持单进程

**状态**：PROPOSED（依据 10 号实测，待 Owner 确认）

**背景**
- 现有 `backend/requirements.txt` 是一个包含 torch、sentence-transformers 和 faster-whisper 的单一清单。
- 完整 ML venv 为 1.4 GB；只导入这三个包的峰值 RSS 就达到 433 MB（不含模型权重）。
- 只有 3 处顶层 import 阻碍 core-only 启动：`app.py:18-20`、`services/media/extractor.py:10-11`、`services/retrieval/embedder.py:3`（另外还有 `retriever.py:4`）。
- 只安装 lite 依赖时，uvicorn 空载 RSS 为 114 MB。

**决策**
1. 依赖分成三组，都由同一个代码库、同一个进程加载。不拆服务，与 Codex ADR-01 一致：
   - **CORE**：Web、PG、文本学习、词典、SRS、导入导出。
   - **LOCAL AI**：faster-whisper、ctranslate2、sentence-transformers、torch。
   - **PROVIDERS**：edge-tts、yt-dlp、Azure Speech、远程 LLM SDK。
2. 每个可选能力都在使用时导入，缺少依赖时由 capabilities 报告 `unavailable: dependency_missing`，HTTP 返回 503 和稳定的错误码。**不删除功能。**
3. 默认安装（`requirements.txt`）**保持全量**，开发者和 macOS 个人版的行为不变。新增的精简清单只给零成本 profile 使用。
4. 具体实施规格见 14 号。

**备选方案**

| 方案 | 不采用的原因 |
|---|---|
| A. 维持单一清单 | 2 OCPU / 12 GB 的免费主机可以装下，但浪费内存，镜像也大；中国离线包体积大 |
| B. 拆成多个微服务 | 运维面成倍增加，违背 ADR-01；没有容量证据支持 |
| C. 删除重依赖功能 | 违背“不删功能换免费”的原则 |
| D. 用插件或entry point机制动态加载 | 现在只有三组依赖，插件系统属于过度设计 |

**风险**
- 测试在 lite 环境中跑出“假绿”。对策：LOCAL AI 测试用 marker 分类，**必须**在完整 CI job 中执行，并且 lite job 断言被跳过的测试只属于声明过的 marker（14 号 §5）。
- 隐藏的顶层导入回潮：CI 加一个 import 守护测试（14 号 §4）。
- aarch64 上的轮子可用性：#106 的双架构 CI 已经覆盖完整清单；core 清单是它的子集，但仍需实测。

**验收条件**：见 14 号 §6，包括 core 空载 RSS ≤ 160 MB、100 次轻请求后 ≤ 300 MB、完整 CI 中测试数不少于基线。
