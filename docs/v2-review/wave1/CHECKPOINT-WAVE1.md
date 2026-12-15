# Implementation Wave 1：检查点

- **授权**（Owner，2026-12-15）：确认 ADR-R-03；Lane A–D 可以独立分支开发、做合成测试、签名提交、推送、创建 Draft PR。
- **禁止**：合并、部署、修改 main 或 Ruleset、购买资源、操作真实学习数据。
- **登记**：#115 comment 7737799071。

## 本地基线（main 1fcaac9）

- 环境：x86_64，Python 3.12，`backend/requirements.txt` 全量（CPU torch），一次性 PostgreSQL 16，环境变量与 CI 相同。
- 结果：**1053 passed，9 skipped**。9 个 skip 都是 `audit_skips.py` 允许列表中的 `test_dictionary_real_data`（RUN_REAL_DICTIONARY_SMOKE），0 个意外 skip。

## Lane 状态

| Lane | 任务 | PR / 分支 | HEAD（签名，GitHub Verified） | 本地测试（全量 venv + PG16） | CI |
|---|---|---|---|---|---|
| A | V2-01 | #114 `claude/project-thread-nhe8mn`（已有分支） | `dc415e8` | 前端 vitest 414/414，lint 通过，build 通过 | 17/17 success；五个浏览器项目各 11 passed / 1 skipped（设计性 skip），**含 mobile-webkit** |
| B | V2-04 SEC-01..04 | Draft **#119** `claude/v2-04-resource-limits` | `e604acb` | 1094 passed / 9 allowed skip / 0 failed；新增 41 个测试；修复前在 main 上运行这些测试：24 个中 20 个失败 | 必需检查全部 success；mobile-webkit 失败，原因是 main 上已知的 Speaking 溢出（V2-01，由 #114 修复） |
| C | V2-R1 第 1–5 步 | Draft **#120** `claude/v2-r1-core-runtime`（已合并 #119 @ e604acb，`--no-ff`） | `2d09453` | 全量：1117 passed / 9 allowed / 0 failed；core：1105 passed / 9 allowed / **12 deselected**（等于 marker 集合，`audit_core_selection` 通过） | 必需检查全部 success；**新增的 Backend core-only（head 和 merge）均 success**；firefox-desktop 第一次运行失败，原因是基础设施（apt 访问 packages.microsoft.com 返回 403，浏览器安装失败），只重跑该 job 后 success（5 passed / 1 skipped）；mobile-webkit 失败，原因同 B |
| D | V2-11/P-1 | Draft **#118** `claude/v2-11-synthetic-dictionary` | `2442300` | 1093 passed / 9 allowed / 0 failed；新增 40 个测试 | 必需检查全部 success；mobile-webkit 失败，原因同 B |

**协调者的独立核对**
- 各 PR 的所有提交在 GitHub 上都显示 verified。
- #118 的 fixture 与 #83 中的原文件 SHA-256 相同（`c10ab22f…`），只新增了 4 个文件。
- #120 对 workflow 的改动**只有新增**：required job “Backend and tenant isolation” 没有改动，不加 `-m` 过滤，`audit_skips` 照常执行。
- #120 修改了 4 个现有测试文件，删除的行只有：3 处顶层 `from yt_dlp.utils import DownloadError`（改为带 None 回退的导入），以及 1 处 parametrize 改为传入消息字符串。**没有改动任何断言。**
- #119 和 #118 的 mobile-webkit 失败都是 `app-shell.spec.ts:57`，报错 `Speaking: document scrollWidth must not exceed clientWidth`，与 main 上的已知缺陷相同。

## V2-R1 验收（Lane C 实测，x86_64，Xeon 2.1 GHz，4 vCPU，Python 3.12.3）

| 项 | 结果 |
|---|---|
| A1 | PASS（CPU index 85 个包，默认 PyPI 104 个包，前后的 name==version 集合相同） |
| A2 | PASS |
| A3 | PASS |
| **A4** | **FAIL**：core venv 149 MB，阈值 ≤ 120 MB（numpy 占 64 MB）。**需要 Owner 决定**：放宽阈值，还是把 numpy 移出 core（需要把 `embedder.py` 和 `retriever.py` 的 numpy 改成延迟导入） |
| A5 | PASS，空载 RSS 87.4 MB |
| A6 | PASS，100 次请求后 RSS 270.0 MB |
| A7 | NOT MEASURED（参考：uvicorn 启动到 health 返回 0.88 s） |
| A8 | PASS |
| A9 | NOT MEASURED（没有 aarch64 环境） |

## 集成顺序（不合并，只作建议）

#114 → #119 → #120（#120 已包含 #119）；#118 独立。

## 遗留项（不在本 Wave 范围内）

- `/api/assess` 仍会把 ffmpeg stderr 和异常文本返回给客户端（Lane B 发现，属于 SEC-02 同类问题）。
- 文档解析的子进程超时，以及 ffmpeg 的 wall-clock 超时。
- 按账户持久化的每日配额（需要存储，V2-03）。
- 对未认证的 segment 和 ipa 按 IP 限流。
- `/api/transcribe` 以及 sentence-transformers、Azure 的延迟导入还没有接入 `require()`（V2-R1 第 6 步，依赖 V2-05）。
- #83 的云端词典路由接入（V2-11 的后续任务）。

**保持不变**：SEC-07 OPEN；#106 不修改；V2-03/P-2 不实施；#116 的 8 项成果继续等待外部输入。
