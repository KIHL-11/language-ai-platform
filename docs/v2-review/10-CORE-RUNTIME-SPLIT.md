# 10 — 核心运行时轻量化：CORE / LOCAL AI / OPTIONAL PROVIDERS

- 日期：2026-12-14。基线 main `1fcaac9`。
- 可行性验证在**隔离环境**中完成：一个临时 detached worktree 加上三个独立 venv，全部放在会话 scratchpad。**没有修改任何产品分支**；worktree 用完已移除。
- 环境：x86_64，4 vCPU，16 GB，Python 3.12.3。aarch64 尚未实测，见 §6。

## 1. 依赖分组（目标）

| 组 | 包（版本取自 `backend/requirements.txt`） | 用途 | 安装位置 |
|---|---|---|---|
| **CORE** | fastapi、uvicorn、python-multipart、requests、python-dotenv、httpx2、psycopg[binary] | API、身份、PG/RLS、Library、SRS、七步训练、mock AI | 所有 profile |
| **CORE-LITE-EXTRAS**（纯 Python 或小型 wheel，默认随 CORE 安装） | pypdf、python-docx、wordsegment、eng-to-ipa、numpy | 文档导入、盲听切词、音标、检索的向量运算 | 所有 profile |
| **LOCAL AI** | torch（CPU）、sentence-transformers、faster-whisper、ctranslate2（可选 demucs、torchaudio） | 本地语义检索、本地 ASR、人声分离 | CN-LOCAL、本地版、Oracle 可选；**免费云 core 默认不装** |
| **OPTIONAL PROVIDERS** | edge-tts（带入 aiohttp）、yt-dlp、azure-cognitiveservices-speech | 在线 TTS、远程媒体抽取、Azure 发音评测 | 按 profile 与授权逐项启用 |

`pytest` 属于开发依赖，应移到 `requirements-dev.txt`。

## 2. 依赖图（运行时导入关系）

```mermaid
flowchart TD
  APP["backend/app.py"] -->|TOP L18-20| ET["edge_tts + aiohttp (PROVIDER)"]
  APP -->|lazy L329| AZ["azure speech (PROVIDER)"]
  APP -->|lazy L453| FW["faster_whisper (LOCAL AI)"]
  APP -->|lazy L507/511/553/618| LX["pypdf, docx, wordsegment, eng_to_ipa (LITE)"]
  APP --> MEDIA["services/media/{extractor,discovery,subtitle_enrichment}"]
  MEDIA -->|TOP| YT["yt_dlp (PROVIDER)"]
  APP --> RET["services/retrieval/{embedder,retriever}"]
  RET -->|TOP| NP["numpy (LITE)"]
  RET -->|lazy embedder.py:30| ST["sentence_transformers → torch (LOCAL AI)"]
  APP --> TR["services/transcription/local_whisper"] -->|lazy L34| FW
  APP --> CORE["fastapi, uvicorn, psycopg, requests (CORE)"]
```

## 3. 可行性验证结果（实测）

### 3.1 模块级阻塞点

用 `docs/v2-review/tools/probe_imports.py` 在**只装 CORE** 的 venv 中导入 `app`。脚本只为上表中列出的重型或 Provider 包提供桩模块，并记录它们在哪里被导入：

```text
MISSING edge_tts            imported at app.py:18
MISSING aiohttp             imported at app.py:19
MISSING edge_tts.exceptions imported at app.py:20
MISSING yt_dlp              imported at services/media/extractor.py:10
MISSING yt_dlp.utils        imported at services/media/extractor.py:11
MISSING numpy               imported at services/retrieval/embedder.py:3
app imported; routes: 93
```

**结论**：
- torch、sentence-transformers、faster-whisper 和 Azure 在现有代码中**已经是惰性导入**，启动时不会加载。
- 让 CORE 独立启动，只需把 3 处模块级导入（edge_tts/aiohttp、yt_dlp、numpy）改成惰性导入，或放进可选模块。改动量很小。

> 更正记录：第一版探测脚本给所有缺失模块都提供了桩，导致 Pydantic 的可选 `email_validator` 和 psycopg 的可选 C 实现被误判为缺失。代码中**并没有使用** `EmailStr`。修正后脚本只为白名单中的包提供桩。

### 3.2 体积与内存

| 测量 | 结果 | 方法 |
|---|---|---|
| venv 体积：CORE | **63 MB** | `du -sh` |
| venv 体积：CORE + LITE + PROVIDERS（下称 lite） | **180 MB** | 同上 |
| venv 体积：LOCAL AI（CPU torch 2.15.0 + sentence-transformers 6.1.0 + faster-whisper 1.2.1） | **1.4 GB** | 同上，torch 来自 download.pytorch.org CPU 索引 |
| lite 应用空载 RSS（uvicorn 单 worker，personal，`AI_MODE=mock`） | **114 MB** | `/proc/<pid>/status` 中的 VmRSS，在 `/api/health` 返回之后读取（与 #106 direct 模式的 112 MB 一致） |
| lite 应用在 50 次 `/api/ipa` 加 50 次 `/api/segment` 之后 | **219 MB**（VmHWM 219 MB） | 同上。`eng_to_ipa` 加载 CMU 词典约占 100 MB |
| 仅 `import torch` | **226 MB** 峰值 | `ru_maxrss` |
| `import sentence_transformers` | **415 MB** 峰值 | 同上 |
| `import faster_whisper` | **66 MB** 峰值 | 同上 |
| 三者一起导入 | **433 MB** 峰值 | 同上 |

以上**不含模型权重**。会话网络无法访问 Hugging Face，所以 all-MiniLM-L6-v2 和 Whisper small/base 权重加载后的 RSS **未测**，需要在可以下载权重的环境中补测（§5 第 4 项）。

### 3.3 测试套件（lite venv，无 PG）

```text
AI_MODE=mock pytest -q   →   3 failed, 703 passed, 356 skipped
```

- 356 个 skipped 是需要 PostgreSQL 的测试，本环境没有配置 `TEST_POSTGRES_DSN`。
- 3 个失败都在 `tests/test_sync_shadowing.py`：
  - `test_language_models_are_lazily_initialized_once_and_failures_can_retry`
  - `test_shadowing_asr_uses_accuracy_config_without_target_text_bias[en-small.en]`
  - `test_shadowing_asr_uses_accuracy_config_without_target_text_bias[de-small]`

  它们 `monkeypatch` 了 `faster_whisper.WhisperModel`，因此要求包已安装。修正方法：加 `@pytest.mark.local_ai` 并 `pytest.importorskip("faster_whisper")`。**不能删除这些断言**，它们在 LOCAL AI 的 CI job 中必须继续运行。
- 对照：#116 EVIDENCE 记录的全量环境（无 PG）是 706 passed、356 skipped，差额正好是这 3 个。

## 4. 隔离构建方案（实施时）

1. 拆分依赖文件：
   - `backend/requirements-core.txt`
   - `requirements-lite.txt`（`-r core` 加上 LITE 组）
   - `requirements-local-ai.txt`
   - `requirements-provider-{edge-tts,ytdlp,azure}.txt`
   - `requirements-dev.txt`
   - `requirements.txt` 改为 `-r` 汇总全部，保证本地版和现有文档的安装方式不变。
2. 代码改动（最小）：
   - `app.py:18-20` 的 edge_tts/aiohttp 移入 `services/tts/edge.py` 并改为惰性导入；
   - `services/media/*` 的 yt_dlp 改为在调用路径内导入；
   - `services/retrieval/*` 的 numpy 改为惰性导入。
   - 能力缺失时由 capabilities 报告 `unavailable`（V2-R2）。
3. #106 的 lock：`compile-locks.sh` 为每个架构生成 `core` 和 `full` 两套 lock。`build-release.sh` 增加 `--runtime core|full` 参数，写入 `RELEASE.json`。
4. CI：
   - 新增 “core-only” job：只装 core 加 lite，运行导入探测（不能出现 MISSING）、`pytest -m "not local_ai"` 和空载 RSS 阈值检查。
   - 现有全量 job 不变，五项 Required Checks 不变。

## 5. 测试与验收标准

| # | 标准 | 判定 |
|---|---|---|
| 1 | CORE 加 LITE 的 venv 能 `import app`，`/api/health` 返回 ok | 自动化 |
| 2 | core-only 环境下 `pytest -m "not local_ai"` 全部通过，只允许 PG 相关的 skip | 自动化 |
| 3 | 空载 RSS ≤ 160 MB；100 次轻请求后 ≤ 300 MB（以本次 114 MB 和 219 MB 实测加余量设阈值） | 自动化，在 CI 中读取 `/proc` |
| 4 | LOCAL AI 加载权重后的 RSS（MiniLM、Whisper base/small，en 与 de）有实测记录，用于决定 Oracle 上是否开放 ASR | 需要可下载权重的环境；结果写入 07 号 |
| 5 | 本地版用 `pip install -r requirements.txt` 的行为不变，全量测试仍为 706 passed（无 PG）或 1053 passed（带 PG） | 自动化 |
| 6 | 被关闭的能力返回 503 `capability_disabled`，UI 显示降级 | 与 V2-R2 一起验收 |

## 6. 兼容性与风险

- **aarch64**：#106 CI 已在 aarch64 上导入 torch 并通过全量后端测试，LOCAL AI 组可以在 ARM64 上使用。core 和 lite 都是纯 Python 或带 aarch64 wheel 的包（psycopg-binary、numpy 1.26.4）。aarch64 上的 RSS 尚未实测。
- **Python 3.11/3.12**：AGENTS.md 要求兼容这两个版本。本次只在 3.12 上实测，3.11 需要在 CI 中补跑。
- **numpy 固定为 1.26.4**（ctranslate2 的要求）。拆分之后 core 不再受这个约束，但 full 环境仍需固定，两套 lock 必须分别解析。
- **`eng_to_ipa` 约占 100 MB 常驻内存**。在 512 MB 的实例上需要改成按需加载后释放，或在 cloud profile 中关闭；这项由 capabilities 控制。
