# 11 — 未合并历史 PR #81–#85（Phase 8 B 系列）独立审计

- 日期：2026-12-14。对照 main `1fcaac9`。只读审计，**没有修改这些分支，没有关闭任何 PR**。
- 方法：GitHub API 取 PR 元数据；逐层计算净差（每层相对其 base 分支）；在临时 worktree 中把 #81 和 #85 试合并到 main，只统计冲突，不提交；阅读 main 的迁移 runner 和 DB runbook。

## 1. 关键事实

| 事实 | 证据 |
|---|---|
| 5 个 PR 是**叠加栈**：#81→#82→#83→#84→#85，全部基于旧 main `eb7e902`。main 之后又前进了 **135 个提交** | PR base 字段；`git merge-base`；`rev-list --count` |
| main **已冻结 B 系列**：0010–0013 是保留号，runner **永远拒绝**执行；恢复 B 系列必须使用 **大于 0014** 的新编号，并重新审核 | `backend/services/cloud/migrations.py:6-7`；`PHASE1-MANIFEST.sha256:2`；`0014_library_row_level_security.up.sql:8`；`docs/CLOUD-PHASE1-DB-RUNBOOK.md:7,151` |
| B1 清理 worker 的未决安全问题：它要跨 owner 处理 outbox，启用 RLS（0014）之后，必须**逐个 owner 设置上下文**，或使用**独立的 BYPASSRLS 维护角色**（不得交给应用运行时使用）。**解冻 B1 之前必须先做出决定** | `docs/CLOUD-PHASE1-DB-RUNBOOK.md:96` |
| B 系列使用的迁移：#81 `0010_library_media_cleanup_worker`、#83 `0011_ai_chunk_edit_action`、#85 `0012_review_new_card_quota` | 各分支 `backend/migrations/postgresql/` |
| 试合并到 main 的冲突：#81 有 3 个文件（workflow、`library/postgres.py`、`test_owner_scoped_library.py`）；#85（整栈）有 7 个文件，另含 `CloudSessionProvider.tsx` 及其测试、`auth/client.ts` 和 tracker 文档 | 临时 worktree 中 `git merge --no-commit`，随后 abort 并移除 |
| main 没有 B 系列的新文件：`cleanup_worker.py`、`verified_response.py`、`dictionary/cloud.py`、合成词典 fixture、`cloudProgressSync.ts`、`CloudLibrary.tsx`、`review/local_day.py` 都不存在 | `git ls-tree origin/main` |
| main 的 `library/postgres.py` 只有 3 处 “revision”（B2 分支有 30 处），review 中没有新卡日配额。B2、B5 的能力**没有**被 main 用其他方式实现 | `grep` 计数 |
| main 的 `library/postgres.py` 已经有 RLS 会话上下文（`set_config`）。B 系列写于 0014 之前 | 同上 |

## 2. 逐个 PR 判定

| PR | 内容（净差） | 可直接复用 | 已被 main 替代 | 迁移冲突 | 安全问题 | 需重新设计 | 是否继续 |
|---|---|---|---|---|---|---|---|
| **#81 B1** 媒体一致性与清理 worker（14 文件，+2278） | `verified_response.py`、`cleanup_worker.py`、`library/postgres.py` 大改、0010 | `verified_response.py`（响应完整性校验）可移植 | 否 | **0010 被永久拒绝**，必须改为 ≥0015 | **有**：跨 owner worker 与 RLS 的关系未决（runbook:96）。`library/postgres.py` 写于 RLS 之前，所有查询都要在 RLS 下重新审核 | **是**：worker 的执行角色和 RLS 上下文；`postgres.py` 改动要在 main 的 RLS 版本上重做 | **继续**（对应 V2-04，P0） |
| **#82 B2** revision 校验进度、Cloud Guided/Listening（30 文件，+2418） | 后端 revision 冲突检测；前端 `CloudLibrary.tsx`、`cloudProgressSync.ts`、训练页接入 | 前端两个新文件可移植；schema 和 API 的 revision 逻辑可移植 | 否 | 无新迁移 | 中：`auth/client.ts` 和 `CloudSessionProvider` 写于 main 的邮件登录和身份改造（0007–0009）之前，必须对照 main 的 CSRF 和会话实现重做，不能直接合并 | 部分：会话与 CSRF 接入 | **继续**（多设备进度是 V2 需求 4.1/4.3） |
| **#83 B3** 合成 EN/DE 词典与 AI Chunk 编辑（24 文件，+1542） | `dictionary/cloud.py`、`cloud_synthetic_en_de.json`（CC0 合成数据）、0011 | **合成 fixture 可以直接复用**，与 Owner 批准的“首次 staging 使用合成词典”一致；`dictionary/cloud.py` 可作为 Dictionary Adapter 的起点 | 否 | **0011 被拒绝**，需要改为 ≥0015 | 低 | 小：AI Chunk 编辑动作要对照 main 的 `ai_chunks` 现状 | **继续**。fixture 可以优先单独移植，不依赖 B1/B2 |
| **#84 B4** 查词入库（14 文件，+1206） | `study_bank_api.py`、`contextual_words.py` 的 cloud 严格模式（歧义词条拒绝保存） | `contextual_words.py` 的扩展可移植：main 是 114 行的基础版，B4 增加 60 行 | 否（main 只有 personal 版） | 无 | 低 | 否（依赖 B3 cloud dictionary） | **继续**，与 B3 一起 |
| **#85 B5** 每日复习两标签安全、本地日配额（20 文件，+1381） | `review/local_day.py`、`study_bank/postgres.py` 加 173 行、0012 | `local_day.py` 可移植 | 否 | **0012 被拒绝** | 低 | **是**：与 V2-R5（SRS skill 维度、事件幂等）重叠。应合并设计，只做一次迁移，避免数据迁移两次 | **继续，但要和 V2-R5 一起重新设计** |

## 3. 保留与整合方案

1. **不合并叠加栈。** 5 个 PR 保持 Draft，作为历史证据保留。关闭需要 Owner 决定，本轮不关闭。
2. **按能力移植到新分支**：从最新 main 开新分支，以 cherry-pick 或手工移植净差的方式进行，每个新分支对应一个 V2 任务 ID，原 PR 链接写进 PR 描述。
   - **P-1**（独立，可先做）：B3 的合成词典 fixture 和 `dictionary/cloud.py` → 对应 V2-11 / DQ-02 首次 staging。
   - **P-2**：B1 → V2-04。先做出 runbook:96 的角色决定（建议采用独立维护角色 `lap_maintenance`，带 BYPASSRLS，NOLOGIN 由 owner 授权，只供 worker 的 systemd 单元使用；不交给应用运行时）。迁移改为 `0015_library_media_cleanup_worker`，并加入 `PHASE15_ALLOWED` 和 manifest。
   - **P-3**：B2 → V2-05 的多设备进度。会话和 CSRF 接入在 main 的现有实现上重做。
   - **P-4**：B4，在 P-1 之后。
   - **P-5**：B5 合并进 V2-R5，作为 SRS 事件模型的一部分，只做一次迁移。
3. **每个移植分支的验收**：
   - 五项 Required Checks 全部通过；
   - 0009/0014 双路径门禁不变；
   - 新迁移在 runner 中被接受，0010–0013 仍然被拒绝（加一个回归测试）；
   - 合成双租户的跨 owner 访问负测；
   - worker 只能使用维护角色运行（如果用应用运行时角色启动，必须失败）。
4. **编号分配**：新迁移从 0015 开始，由协调者在 #115 统一分配，避免并行分支撞号。

## 4. 本审计的限制

- 没有逐行审查 B 系列每个查询在 RLS 下的行为，只给出了“必须重新审核”的结论。
- 没有在 PG 上运行这些分支的测试。
- 冲突数量是对 main `1fcaac9` 的结果，main 前进之后需要重新计算。
