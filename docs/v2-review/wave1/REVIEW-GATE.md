# Wave 1 审核门（Independent Review & Integration Gate）

- 更新：2026-12-15。main = `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1`（#114 已合并）。
- 审核者是独立的 Claude Agent（r1 / r2 / r3），不是各 PR 的实现者，对 GitHub 只读。
- 原生 `security_review` 为 null，这些审核**不能代替** Codex 审核。

| PR | 最终 HEAD | 审核轮次与结论 | 未关闭项 | CI（最新一轮，`filter=latest`） | 状态 |
|---|---|---|---|---|---|
| #118 V2-11/P-1 | `731b12b03572a9d551556a1bfc7269ac6cd0809f` | 2442300：APPROVE（3 MINOR）→ 731b12b 增量复审：**APPROVE**，3 个 MINOR 已关闭 | NOTE（Mieterin / gute 词形；version 校验宽松；FIFO 路径） | 17/17 success，五个浏览器项目都是 11 passed / 1 个设计性 skip（首轮有两个 job 因基础设施失败：Docker Hub 502 和 apt 签名失效，只重跑了失败的 job） | **合并候选**，Draft |
| #119 V2-04（**已被 #121 取代**，不合并） | `ac00bd9912520fdd0697985d2c51fa99f236b780` | e604acb：CHANGES-REQUIRED（F1 BLOCKER DOCX 内存放大、F2 MAJOR 加密 PDF 页数）→ 1ba2d4c：APPROVE（D1/D2 MINOR）→ ac00bd9：**APPROVE**，0 MINOR | NOTE：N1 孤立代理字符返回的错误码；N2 子进程只设了 soft rlimit；D3 没有进程沙箱；**D4 误提交的 WAV 仍在 65e74e6 的历史中**；D5 不读取请求体的路由仍会把 body 读完 | 17/17 success，首次运行即通过 | **合并候选**，Draft；**WAV 的处理方式需要 Owner 决定** |
| **#121** V2-04（干净历史，替换 #119） | `80f41c5e935f234fc04acd69f09c117a6629a5b9` | 树与 ac00bd9 逐字节相同（`b258778`）；3 个提交的 patch-id 与源提交一致；线性历史，没有合并提交；任何提交都不含 WAV → **APPROVE**（0 新发现） | 沿用 #119 的 NOTE N1、N2、D3、D5；D4 已解决 | 17/17 success，首次运行即通过 | **合并候选**，Draft |
| #120 V2-R1 | `2d0945303a0e09dab08eef96eb232f7b690d0bff` | **有条件 APPROVE**（4 MINOR） | 4 个 MINOR；需要 #119 先合并，再重新合并 #119 的最终 HEAD、更新基线、核对净差异，然后复审 | 旧 HEAD 上 mobile-webkit 失败（#114 之前的 Speaking 溢出），**不再接受** | 等待 #119 合并 |

## 本地测试证据（Python 3.12 全量 venv，PG16，CI 环境变量）

| 对象 | passed | failed | allowed skip | unexpected skip |
|---|---|---|---|---|
| main 1fcaac9 基线 | 1053 | 0 | 9 | 0 |
| #118 @ 731b12b | 1103 | 0 | 9 | 0 |
| #119 @ ac00bd9 | 1132 | 0 | 9 | 0 |
| #120 @ 2d09453 | 1117（core：1105，另有 12 个按标记排除） | 0 | 9 | 0 |

## #119 的关键修复证据（审核者实测）

- **DOCX 内存放大**：49 MiB 的 XML、108 KiB 的上传，修复前 114 s、服务器内存 +2.6 GiB；修复后 1.1 s 返回 422，子进程在 512 MiB 处被杀掉，服务器内存不变。
- **加密 PDF**：3000 页、`/Count` 改成 1 的样本，现在返回 422。
- **解析输出**：15.1M 字符的 CJK 输出，修复后 0.7 s 返回 422。990k 字符仍然返回 200。
- **缺少解析库**：返回 503 `dependency_missing`。

## 下一步

1. Owner 已选择干净的替换分支（#121）。是否合并 #121 和 #118、是否关闭 #119，由 Owner 决定。**审核者不合并，协调者也不合并。**
2. #121 合并后，#120 要合并 main（包含 #119 的最终 HEAD），修复 4 个 MINOR 并接入 `DocumentDependencyMissing`，加入 A7/A9 的 workflow（14 号 §9.3），然后对新 HEAD 做独立复审，并重跑五项必需检查和五个浏览器项目。

## 合并记录（Owner 授权，2026-12-16）

| PR | 合并的 HEAD | merge commit | 合并前核对 |
|---|---|---|---|
| #121 | `80f41c5e935f234fc04acd69f09c117a6629a5b9` | `606e8051503e0f3002d369bbf8b28ced7c0819d8` | HEAD 与审核绑定的一致；17/17 success；mergeable clean；用 sha 锁定 merge |
| #118 | `8795cdd70acae50791a308b8d3335839941a3318` | `af43595280fcb1b1170e9ea14bfd273a32109054` | ruleset 要求分支 up-to-date，所以先合并 main 606e805（签名的 `--no-ff`，合并干净），净差异仍是已审核的那 4 个文件。本地组合运行：1182 passed / 9 allowed / 0 failed。CI 17/17 success（mobile-chromium 第一次运行时 apt 访问 packages.microsoft.com 返回 403，浏览器没装上，只重跑这个 job 后为 11 passed / 1 skipped）；用 sha 锁定 merge |

- 合并后 main 为 `af43595`，check-runs 15/15 success，包括五个浏览器项目。
- #119 已被 #121 取代，保持 Draft，没有合并；是否关闭由 Owner 决定。
- 下一步是 #120：合并 main af43595，然后修复 4 个 MINOR，接入 `DocumentDependencyMissing`，加入 A7/A9 workflow，最后独立复审并运行完整 CI。

## Final Remediation Gate — #120 检查点（2026-12-16）

| 子任务 | 状态 | 证据 |
|---|---|---|
| Owner 决定：A4 改为无 pip 的 CORE venv，阈值仍为 160 MiB | 规格已更新 | #117 `aaf7e44`（§9.2） |
| 规格 §6 与 §9 统一（允许跳过、MiB、A7 计时、A9 关闭条件） | 完成 | #117 `30e96ef`（§6 表、§9.4） |
| #120 workflow 改为无 pip 的 venv | 已推送，CI 进行中 | #120 `de0bbaa` |
| T2 `/api/transcribe` 在 ffmpeg 之前检测 Whisper；无 ffmpeg 时返回 503 | 实现中（Lane C） | 115fac4 只是 mock 了 `_to_wav16k`，不算修复 |
| T1 A4 149 与 173 的差异和逐依赖体积表 | 实现中 | — |
| T3 aarch64 上的 A1 和 A3、无 pip 环境的学习接口验证 | 实现中 | A7 保持 NOT MEASURED，只记录 A7-proxy |
| T4 新 HEAD 的独立增量复审和全部 CI | 等待 T1–T3 | 对 `115fac4` 的复审仍在运行，结论只覆盖该 HEAD |

#120 保持 Draft，没有合并授权。

### 检查点 2（2026-12-16）：#120 @ `46f005f`

- 新提交：`de0bbaa`（A4 改为无 pip 的 venv）、`98e6b62`（T2：转写接口先检测 Whisper 再调用 ffmpeg）、`c210a87`（双架构 A1/A3、逐依赖体积、真实接口检查）、`46f005f`（A7-proxy 计时起点改为 `systemd-run` 返回之后）。4 个提交均已签名（API verified）。
- 分支与 main `af43595` 同步。`limits.py`、`document_worker.py`、`docs/` 与 main 完全相同。`test_resource_limits.py` 只多了 2 个 `@pytest.mark.local_ai`，断言没有改动；标记集合从 12 个增加到 16 个，这 4 个测试仍在 required 全量 job 中运行。
- CI：21/21 success，没有重跑。包括五项 required、五个浏览器项目、core-only（head 和 merge）、两种架构的 acceptance。
- 测试（通过/失败/允许跳过/意外跳过/排除）：全量 1215/0/9/0/–；core 1199/0/9/0/16；x86_64 和 aarch64 的 A3 均为 1199/0/9/0/16。

| 项目 | x86_64 | aarch64 | 阈值 | 结果 |
|---|---|---|---|---|
| A1 全量依赖解析 | 相同 | 相同 | 相同 | PASS |
| A4 磁盘占用（判定值） | 158 MiB | 147 MiB | ≤ 160 MiB | PASS |
| A4 apparent | 149 MiB | 139 MiB | – | 记录 |
| A4 含 pip（参考） | 174 MiB | 163 MiB | 不判定 | 记录 |
| A5 | 85.5 MiB | 85.2 MiB | ≤ 160 MiB | PASS |
| A6 | 268.1 MiB | 268.0 MiB | ≤ 300 MiB | PASS |
| A7-proxy | 1.282 s | 0.715 s | ≤ 5 s | PASS（仅代理环境） |

- A7：NOT MEASURED。A9：OPEN，等 Owner 对 A7 作出裁定。没有宣称 Oracle 部署已验证。
- 本地 149 与 CI 173 的差异：本容器的 pip 配置关闭了字节码编译（`install.compile = false`）。按 pip 默认设置复现，本地与 CI 完全一致（173/162；无 pip 时 158/149）。差额约 24 MiB，全部是 `.pyc`。CI 保留默认编译。
- 对 `46f005f` 的独立增量复审正在进行。

### 检查点 3（2026-12-16）：对 #120 @ `46f005f` 的独立增量复审

- 结论：**APPROVE-WITH-NITS**，绑定 `46f005fa444f98573bca13411b3da1486fad3610`。BLOCKER 0、MAJOR 0、新增 MINOR 0、NIT 4、NOTE 4。报告见 `reviews/REVIEW-120-delta-46f005f.md`。
- 复审员在 PATH 指向空目录的条件下验证了真实路径：
  - CORE venv 没有 ffmpeg 时返回 503 `transcription.local_whisper`；
  - 完整安装没有 ffmpeg 时返回 503 `media.ffmpeg`；
  - 旧代码 `115fac4` 在同样条件下返回 500，回归可以复现；
  - 每次请求后 ASR 名额都已释放，没有残留临时文件；
  - 超大上传仍然先返回 413。
  - 撤回修复的变异测试会让新测试失败。
- #121 完整保留。新增的 4 个 `local_ai` 标记项目仍在 required 全量 job 中运行，覆盖损失可以接受（NIT-2）。
- MINOR-3（transcribe）已解决。继续携带的问题：MINOR-2（#106 lock 和 paths 过滤，第 7 步，需要单独授权）、MINOR-3b（sentence-transformers 和 Azure，第 6 步），以及 main 上已有的 `/api/assess` 会回显 `str(ex)`。
- NOTE-4 的文档部分已修正：14 号 §9.2 和 §6 补充了字节码原因和 `46f005f` 的 numpy 实测值。
- **Task 3 的数字以 `46f005f` 为准**（NOTE-D）：x86_64 的 A5 为 85.5、A6 为 268.1、A7-proxy 为 1.282 s；aarch64 的 A5 为 85.2、A6 为 268.0、A7-proxy 为 0.715 s。Owner 消息中的 85.3 / 267.9 / 1.365 s 和 1.162 s 来自之前的 SHA。
- 状态：A1、A3–A6 在两种架构上全部 PASS；A7 NOT MEASURED；A9 OPEN，等 Owner 对 A7 作出裁定。#120 保持 Draft，等待 Owner 授权。
