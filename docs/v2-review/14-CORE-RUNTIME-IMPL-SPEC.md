# 14 — CORE Runtime 实施规格（可直接交给开发 Agent）

- 日期：2026-12-15。
- 依据：ADR-R-03（13 号）、10 号的实测数据、main `1fcaac9` 的源码。
- 状态：**SPEC，没有实施**。实施时需要按 #115 分配任务、分支和写入范围。任务 ID 复用 V2-R1（06 号），对应 Codex 的 V2-05 子项。

## 1. 目标与非目标

**目标**
- 只装 `requirements-core.txt` 时，后端能启动，学习核心路径完整可用。
- 缺少依赖的能力在 capabilities 中报告为 unavailable，调用时返回 503 和稳定的错误码。

**非目标**
- 不拆服务。
- 不删任何功能或接口。
- 不改变默认安装（`requirements.txt` 保持全量）。
- 不改变 macOS 个人版的行为。

## 2. 依赖分组（新文件）

| 文件 | 内容 | 说明 |
|---|---|---|
| `backend/requirements-core.txt` | fastapi、uvicorn、python-multipart、requests、python-dotenv、httpx2、psycopg[binary]、**numpy==1.26.4**、pypdf、python-docx、wordsegment、eng-to-ipa | numpy 放在 CORE：`embedder.py:3` 和 `retriever.py:4` 在顶层导入它，它体积小，aarch64 有轮子。放进 CORE 可以少改两个文件。pypdf、docx、wordsegment、eng-to-ipa 本来就是延迟导入，而且都是纯 Python，CORE 的学习路径（文档导入、盲听、音标）需要它们 |
| `backend/requirements-local-ai.txt` | `-r requirements-core.txt`，加上 faster-whisper==1.2.1、ctranslate2>=4.6.0、sentence-transformers==6.1.0 | torch 由 sentence-transformers 传递引入。CPU 版 torch 的 index 由安装命令指定，不写进文件 |
| `backend/requirements-providers.txt` | `-r requirements-core.txt`，加上 edge-tts==7.3.1、yt-dlp==2026.6.9、azure-cognitiveservices-speech==1.50.0 | aiohttp 由 edge-tts 传递引入 |
| `backend/requirements-dev.txt` | pytest>=8,<9 | 从运行时清单中移出（现在 pytest 在 `requirements.txt` 第 9 行，属于运行时依赖） |
| `backend/requirements.txt` | 改为 `-r` 引用上面四个文件，**解析结果必须与现在完全相同** | 用 `pip install --dry-run --report` 前后对比来验收，见 §6 |

版本号只能从现有 `requirements.txt` 中复制，**不得借机升级**（AGENTS.md：不做破坏性依赖升级）。#106 的 `requirements/linux-{x86_64,aarch64}.lock.txt` 另外生成 core 版本的 lock。

## 3. 代码改动（全部文件）

| # | 文件:行 | 现状 | 改动 | 兼容性 |
|---|---|---|---|---|
| C1 | `backend/app.py:18-20` | 顶层 `import edge_tts`，`from aiohttp import …`，`from edge_tts.exceptions import …` | 移到新模块 `services/tts/edge.py`，并在 `synth()`（`:166`）和 `api_tts`（`:190`）内部延迟导入。异常映射（`:205-229` 的 `NoAudioReceived` / `ClientError` / `WebSocketError` / `EdgeTTSException`）保持完全一致，同时搬到新模块 | `/api/tts` 和 `/api/voices` 的响应在有依赖时**逐字节不变**；缺少依赖时返回 503，`detail.code = "dependency_missing"`，`detail.capability = "tts.edge"` |
| C2 | `services/media/extractor.py:10-11` | 顶层 `from yt_dlp import YoutubeDL` 和 `from yt_dlp.utils import DownloadError, download_range_func` | 移进 `extract_media()` 内部。模块级的 `except DownloadError` 改为在函数内部导入后再捕获 | `app.py:26` 和 `services/api/lesson_api.py:4` 仍然可以 import `extract_media`；文本、上传等不依赖 yt-dlp 的分支不受影响（实施时需要逐个分支确认） |
| C3 | `services/media/discovery.py:8` | 顶层 `from yt_dlp import YoutubeDL` | 延迟到调用 YoutubeDL 的函数内部 | `media_discovery_api.py:5` 的 import 不变 |
| C4 | `services/media/subtitle_enrichment.py:9-10` | 顶层导入 yt_dlp | 延迟到 `YtDlpSubtitleEnrichmentProvider` 的方法内部 | `media_discovery_api.py:10` 不变 |
| C5 | 新文件 `services/runtime/optional.py` | — | `require(module, capability) -> ModuleType`：导入失败时抛出 `OptionalDependencyMissing(capability, module)`；`available(module) -> bool`：用 `importlib.util.find_spec` 判断，**不实际导入**，避免把 torch 加载进内存 | 只有一个入口函数，不做插件系统 |
| C6 | `app.py` 中的异常处理器 | — | 把 `OptionalDependencyMissing` 映射为 503 和 C1 中定义的 detail | 与现有 503 路径的格式一致（实施时对照词典不可用时的 503） |
| C7 | capabilities | Codex 的 V2-05 中计划新增 `GET /api/capabilities` | 每个可选能力报告 `{state: available, unavailable; reason: dependency_missing, disabled_by_profile, offline}`，基于 C5 的 `available()` 判断。**C7 依赖 V2-05 的接口定义**：V2-05 未落地前，只在 `/api/health` 的详细输出中加一个 `optional_dependencies` 字段 | 前端读取这些字段并隐藏或禁用对应入口，**不删除入口代码** |

现有的延迟导入（torch、sentence-transformers、faster-whisper、Azure、pypdf、docx、wordsegment、eng_to_ipa）保持原样，但它们的 `ImportError` 统一经过 C5 转换，返回同样的 503 格式。

## 4. 守护测试（防止回潮）

| 测试 | 方法 |
|---|---|
| T-import-core | 在只安装 core 依赖的子进程中执行 `python -I -c "import app"`（`cwd=backend`），断言成功，并且 `sys.modules` 中**没有** `torch`、`sentence_transformers`、`faster_whisper`、`ctranslate2`、`edge_tts`、`aiohttp`、`yt_dlp`、`azure` |
| T-import-full | 在全量环境中执行同样的命令，断言上述模块**同样没有**被 import（证明是延迟导入） |
| T-503-contract | 在 core 环境中调用 `/api/tts`、`/api/transcribe`、URL 提取等，断言返回 503 和固定的 detail；在全量环境中断言没有 503 |
| T-cap | capabilities（或 health）的输出与当前安装的依赖一致 |

10 号中的 `docs/v2-review/tools/probe_imports.py` 可以作为 T-import-core 的参考实现（它只 stub 了允许列表中的重模块）。

## 5. 测试分类与 CI 矩阵（禁止假绿）

**marker**（在 `backend/pytest.ini` 或 `conftest.py` 中注册，使用 `--strict-markers`）：
- `local_ai`：需要 faster-whisper、sentence-transformers 或 torch。例如 `tests/test_sync_shadowing.py` 中 monkeypatch `faster_whisper.WhisperModel` 的 3 个测试（`:268,283,311`）。
- `providers`：需要 edge-tts、yt-dlp 或 azure。

已知需要标记的测试：在 lite 环境中失败的 3 个测试（10 号）。其余的由开发 Agent 在 core 环境中跑一遍来确定，**只给真正因为依赖缺失而失败的测试加标记**。

**CI job**

| Job | 安装 | 命令 | 判定 |
|---|---|---|---|
| **Backend and tenant isolation**（现有 required check，**不改语义**） | `requirements.txt`（全量） | 现有命令，**不加 `-m` 过滤** | 现有 `audit_skips.py` 零容忍规则保持不变，**所以 `local_ai` 和 `providers` 测试必须在这里全部运行**；加上 `--expect-tests N`，N 至少为实施前的测试数 |
| Backend core-only（新增，先作为 non-required） | `requirements-core.txt` 加 `requirements-dev.txt` | `pytest -m "not local_ai and not providers"`，加上 T-import-core 和 T-503-contract | 被**取消选择**（deselect）的测试必须恰好等于带这两个 marker 的测试集合；**不允许出现 skip**（用 `audit_skips.py` 检查）。取消选择的数量写进日志，与全量 job 对账 |
| Release build（#106 `deploy-validate.yml`） | core lock 和全量 lock 各构建一次 | 现有的双架构流程 | 两种架构都跑通 core release 的启动和健康检查 |

`importorskip` **只允许**用在带 `local_ai` 或 `providers` marker 的测试中，并且只是作为 core job 的第二道保险。在全量 job 中，`audit_skips.py` 会把任何因此产生的 skip 判为失败，所以无法借此获得假绿。

## 6. 验收标准

| # | 项目 | 阈值 | 环境 |
|---|---|---|---|
| A1 | 全量依赖解析不变 | `pip install --dry-run --report` 的包名和版本集合在改动前后相同 | x86_64 和 aarch64 |
| A2 | 全量测试 | 通过数 ≥ 实施前的基线（实施时重新测量并写明环境；参考 #116：706 passed / 356 skipped，无 PG；有 PG 的 CI 以 `audit_skips` 为准），0 failed，没有新增 skip | required CI |
| A3 | core 测试 | 0 failed；skip 按 §9.1 判定（零新增、零非授权，9 项允许跳过单列）；取消选择的集合 = marker 集合 | core job，x86_64 和 aarch64 |
| A4 | core venv 磁盘占用（只含运行时依赖，**不含 pip**，Owner 2026-12-16；测量方法见 §9.2） | **≤ 160 MiB**（Owner 于 2026-12-15 从 120 MB 放宽。依据：#120 初测 149 MB（含 pip、无字节码，见 §9.2），其中 numpy 和 numpy.libs 占 64 MB；按 §9.2 口径，`46f005f` 实测 numpy 在 x86_64 上为 74.6 MiB、在 aarch64 上为 59.3 MiB；numpy 保留在 CORE，不改为延迟导入） | 两种架构 |
| A5 | 空载 RSS | core ≤ 160 MiB（10 号 lite 为 114 MB） | uvicorn，单 worker，启动后 30 秒 |
| A6 | 轻负载 RSS | core 在 100 次轻请求（50 次 IPA、50 次分词）之后 ≤ 300 MiB（10 号为 219 MB） | 同上 |
| A7 | 冷启动 | core 从 `systemctl start`（或 `systemd-run`）返回到 `/api/health` 第一次返回 200 ≤ 5 秒；每轮前 drop_caches，50 ms 轮询，3 次中位数（§9.3）。受限 CI runner 上的结果记为 A7-proxy，不等于 A7 | Oracle 规格的 2 OCPU VM 或同等规格的 CI runner |
| A8 | 行为不变 | 全量环境中 `/api/tts`、`/api/voices`、URL 提取、本地 Whisper 的现有测试全部通过，并且没有修改断言 | required CI |
| A9 | aarch64 | A1、A3–A6 在 aarch64 上测量，并且**全部**达标后才能关闭；A7 按 §9.3（10 号只测了 x86_64） | #106 的 aarch64 job，`ubuntu-24.04-arm`，或 Oracle A1 |

测量方法：单位一律为 MiB（1 MiB = 1,048,576 字节；本节旧数字中的“MB”按 MiB 理解）。RSS 用 `/proc/<pid>/status` 中的 `VmRSS`，每个点取 3 次的中位数；写明 Python 版本、架构、CPU 型号和提交 SHA。**不得**引用不是自己测出来的数字（AGENTS.md）。

## 7. 交付顺序（每一步都是可独立评审的小 PR）

1. C5 和 C6，加上 T-503-contract 的骨架（没有行为变化）。
2. C1（TTS）及其测试。
3. C2–C4（yt-dlp）及其测试。
4. 拆分 requirements 文件，验收 A1。
5. 注册 marker，新增 core-only job，加入 T-import-core 和 T-import-full。
6. C7，依赖 V2-05 的接口定义；或者先用 health 字段过渡。
7. 在 #106 中生成 core lock，在两种架构上测量 A4–A7 和 A9。#106 的改动需要 Owner 单独批准。

## 8. 风险

| 风险 | 对策 |
|---|---|
| 延迟导入改变了异常类型，前端的错误提示跟着变化 | C1 原样保留异常映射；A8 |
| `extract_media` 中有隐藏的 yt-dlp 依赖分支 | 开发 Agent 必须在 core 环境中跑完整的 Lesson 导入测试，覆盖文本、上传、URL 三个分支 |
| marker 被滥用来掩盖其他失败 | 全量 job 不做过滤；core job 的取消选择集合必须与 marker 集合对账；评审时检查每一个新增的 marker |
| numpy<2 的约束影响 aarch64 | #106 已经在 aarch64 上安装过 `numpy==1.26.4`（全量 lock）；core 继承同一个版本 |

## 9. 验收补充（Wave 1 审核阶段，2026-12-15）

### 9.1 A3 口径修正

A3 的判定改为以下三条，都必须满足：
1. **零新增跳过**：core job 的 skip 集合必须与同一 commit 上全量 required job 的 skip 集合**完全相同**。
2. **零非授权跳过**：每一个 skip 都必须出现在 `audit_skips.py` 的 `ALLOWED_SKIPS` 中。
3. **既有允许跳过单独统计**：报告里分列。当前是 9 项 `test_dictionary_real_data`（`RUN_REAL_DICTIONARY_SMOKE`），它们不计入“通过”，也不计入“失败”。

报告格式固定为 `passed / failed / allowed-skips(9) / unexpected-skips(0) / deselected(=marker 集合)`。

> 此前“0 skipped”的写法与实际的 9 项允许跳过不一致，现予以纠正。#120 的实测结果 1105 passed / 9 allowed / 0 unexpected / 12 deselected 满足修正后的 A3。

### 9.2 A4 测量的统一口径（阈值保持 Owner 已确定的 ≤ 160 MiB）

| 项目 | 规定 |
|---|---|
| 单位 | **MiB**（1 MiB = 1,048,576 字节）。文档中的 “MB” 一律按 MiB 理解 |
| 构建 | `python3.12 -m venv --without-pip /tmp/core-venv`，再用**单独的**工具 venv 安装：`python3.12 -m venv /tmp/pip-tool && /tmp/pip-tool/bin/pip --python /tmp/core-venv/bin/python install --no-cache-dir -r backend/requirements-core.txt`（pip ≥ 22.3 支持 `--python`）。core venv 中**不含 pip**；**不安装** dev 依赖，也不运行测试，因为测试会生成 `__pycache__` |
| 测量命令 | `du -s --block-size=1M /tmp/core-venv`（磁盘占用），同时记录 `du -s --apparent-size --block-size=1M`。**以第一个值判定** |
| 记录 | 架构、Python 版本、pip 版本、commit SHA、`pip freeze` 的哈希 |
| 判定 | x86_64 和 aarch64 **分别** ≤ 160 MiB |

#120 报告的 149 MB 是在 x86_64 上测得，包含 pip，不含 dev 依赖，**也不含字节码**：本容器的 pip 配置设置了 `install.compile = false`。按 pip 默认设置（`PIP_CONFIG_FILE=/dev/null`）复测，结果为 173 MiB（apparent 162），与 CI 一致；差额约 24 MiB，全部是 `.pyc`。正式测量保留 pip 默认的字节码编译。CI 中需要按上表命令复测，统一单位后再记录为 A4 的正式值。

**口径变更（Owner 2026-12-16）**：#120 @ `115fac4` 的 CI 按旧口径（含 pip）测得 x86_64 173 MiB、aarch64 163 MiB，超过 160 MiB。Owner 决定 A4 改为**不含 pip** 的 venv（pip 不是运行时依赖，约 16 MiB），**阈值仍为 160 MiB，不再放宽**。含 pip 的值作为参考一并记录，但不用于判定。生产镜像或部署是否同样去掉 pip，属于 #106（步骤 7）的范围，需要单独授权。

### 9.3 A7 和 A9 的验证方案（不购买服务器，不创建云资源，不修改 #106）

复用 #106 已经验证过的 GitHub 托管 runner：`deploy-validate.yml` 的矩阵为 `ubuntu-24.04`（x86_64）和 `ubuntu-24.04-arm`（aarch64），两者都以 systemd 作为 PID 1，属于一次性 VM。**只复用 runner 和它的验证方式，不修改 #106 的任何文件。**

计划在 #120（或者它之后的后续 PR）中新增一个**非 required** 的 workflow，`core-runtime-acceptance.yml`：

| 步骤 | 内容 |
|---|---|
| 矩阵 | `ubuntu-24.04`、`ubuntu-24.04-arm` |
| A4 | 按 §9.2 的命令测量 |
| A5 / A6 | 用 `systemd-run --unit=lap-core --property=CPUQuota=200% --property=MemoryMax=12G --uid=<非 root 用户> -- <venv>/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1` 启动。30 秒后读取 `/proc/<MainPID>/status` 中的 `VmRSS` 作为 A5；完成 50 次 IPA 和 50 次分词请求后再读一次作为 A6。重复 3 次，取中位数 |
| A7 | 每轮开始前执行 `systemctl stop lap-core`，然后 `sync; echo 3 > /proc/sys/vm/drop_caches`。计时从 `systemctl start lap-core`（或 `systemd-run`）返回开始，每 50 ms 轮询一次 `/api/health`，直到第一次返回 200。重复 3 次，取中位数 |
| 产物 | 每个架构一个 JSON（全部原始值、环境、SHA），作为 artifact 上传。阈值不达标时，job 失败 |

**规格符合性**

- **A9（aarch64）**：`ubuntu-24.04-arm` 属于规格允许的环境（“#106 的 aarch64 job，或 Oracle A1”）。但 A9 只有在该环境上 A1、A3、A4、A5、A6 **全部达标**后才能关闭；任何一项未测或不达标，A9 保持 OPEN。
- **A7**：规格要求“Oracle 规格的 2 OCPU VM，或同等规格的 CI runner”。托管 runner 是 4 vCPU；用 `CPUQuota=200%` 把 CPU 限到 2 核，用 `MemoryMax=12G` 对应 12 GB。这是**受限代理环境**，不等于真实的 A1 VM。
  - 本方案把这个代理环境的结果记为 **A7-proxy**。
  - **A7 本身保持 NOT MEASURED**，直到 Owner 明确接受“受限 CI runner”属于规格中的“同等规格 CI runner”。
  - **不放宽 5 秒阈值**。

**无法取得环境时**：如果 arm runner 不可用（排队超时、额度不足），A9 保持 NOT MEASURED，不用 x86_64 的结果代替。

**实施记录（2026-12-16）**：该 workflow 已在 #120 中加入（160ccea 起），并按 Owner 决定改为无 pip 的 CORE venv；按 Owner 的 Final Remediation Gate 补充 aarch64 上的 A1 和 A3。A7-proxy 与真实服务器验收分别记录，不宣称 Oracle 部署已验证。

**实施时机（原计划）**：#120 的独立审核结论绑定在当前 HEAD 上，所以这个 workflow 要等审核完成、#119 合并，并且 #120 完成基线更新之后，作为新的提交加入；之后需要对新 HEAD 重新审核。

### 9.4 §6 与 §9 的口径统一（2026-12-16）

§6 的表格已按 §9 改写，二者不再有冲突；如仍有不一致，以 §9 为准。

| 项目 | 统一口径 |
|---|---|
| 允许跳过 | 只有 `audit_skips.py` 的 `ALLOWED_SKIPS`（当前 9 项 `test_dictionary_real_data`）；单独统计，不计入通过或失败 |
| 单位 | MiB |
| A4 | 无 pip 的 CORE venv，`du -s --block-size=1M` 判定；同时记录 apparent size 和含 pip 的旧口径参考值 |
| A7 | `systemctl start`/`systemd-run` 返回 → `/api/health` 首个 200；drop_caches；50 ms 轮询；3 次中位数。受限 runner 记为 A7-proxy |
| A9 | aarch64 上 A1、A3–A6 全部达标才关闭 |
