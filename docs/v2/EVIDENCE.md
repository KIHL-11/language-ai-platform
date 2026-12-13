# 证据与交接

- 当前分支 `work`，GitHub API main 与本地 HEAD 均为 `1fcaac9c1afb2710c8ba85a917a366feacb318d7`。基线共有 486 个已跟踪路径。范围包括仓库指引、README、后端入口/领域/迁移/测试、前端页面/状态/API、E2E、CI、桌面工具及历史文档。逐路径清单见 [BASELINE-FILES.txt](BASELINE-FILES.txt)。清单记录覆盖范围，架构审计按职责阅读与交叉核对，未逐行审查全部测试、二进制和锁文件。
- 在 /tmp 的 HEAD 源码副本复用既有依赖，使用 Python 3.12.14、Node v24.22.3。后端 `AI_MODE=mock python -m pytest -q -rs` 得 **706 passed，356 skipped**，未配置测试 PostgreSQL。前端 `npm run lint` 通过，`npm run build` 通过（chunk size 告警），`npm test` 为 **56/56 文件，413/413 测试**。本轮本机未运行 E2E、真设备或真实供应商。
- GitHub main 的 check-runs 快照为 13 success / 2 failure，失败为 non-required Browser matrix summary 和 mobile-webkit。实际日志入口见 [矩阵 run](https://github.com/KIHL-11/language-ai-platform/actions/runs/49108780752)。结合 #112 评论定位已知 Speaking 溢出，当前任务未本机复现。
- #106 的 check-runs 快照为 15 success / 0 failure。部署双架构及 Terraform / Checkov 见 [部署 run](https://github.com/KIHL-11/language-ai-platform/actions/runs/48981882274)。旧 base 经 main 演进后需要重新验证。Phase 9 历史报告的 63/63 计数绑定它指定的 CI commit。
- [#115](https://github.com/KIHL-11/language-ai-platform/issues/115) 为协调和审批记录。查看 [开放 Draft 净差索引](OPEN-PRS.tsv) 获取精确 SHA、base、文件总数及范围。

## 后续 PR 交接模板

```text
TASK / ROLE / STATE
GOAL / IN SCOPE / OUT OF SCOPE / ALLOWED WRITES
BASE / HEAD / TREE / BRANCH / PR
DEPS / DUPLICATE CHECK
CHECK RUN IDS / PASS / FAIL / SKIP / NOT RUN
REVIEW / FINDINGS / REAL MAC / REAL IOS / REAL PROVIDER
BLOCKERS / OWNER / NEXT ACTION
APPROVAL REFERENCE / EXACT SHA
```
