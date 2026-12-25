r"""
英语听说训练器 · 后端
第一步：提供自然 TTS（Edge TTS 神经网络嗓音），并返回每个词的时间点用于高亮。
跑法：  .venv\Scripts\python -m uvicorn app:app --port 8000
然后浏览器打开 http://localhost:8000
"""
import asyncio
import base64
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from services.media import extractor as media_extractor
from services.media.extractor import extract_media
from services.runtime import capabilities
from services.runtime.optional import OptionalDependencyMissing, require
from services.tts import edge as edge_tts_provider
from services.schemas.lesson import SourceLanguage
from services.auth.identity import (
    DeploymentMode,
    IdentityDependency,
    PersonalStorageDependency,
    ProviderAccessDependency,
    deployment_mode,
)
from fastapi import Query
from pydantic import Field
from services import limits as resource_limits
from services.document_worker import run_extraction as run_document_extraction

BASE = Path(__file__).parent
MEDIA = BASE / "media"
FRONTEND_DIST = BASE.parent / "frontend" / "dist"
MEDIA.mkdir(exist_ok=True)
app = FastAPI(title="英语听说训练器")


def __getattr__(name: str):
    # The edge-tts / aiohttp exception types used to be imported here at the top;
    # keep `app.NoAudioReceived` etc. working without importing those packages.
    if name in edge_tts_provider.EXCEPTION_NAMES:
        return getattr(edge_tts_provider, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@app.exception_handler(OptionalDependencyMissing)
async def optional_dependency_missing(_request: Request, exc: OptionalDependencyMissing):
    """A CORE-only install lacks this feature's package: stable 503, no stack trace."""
    return JSONResponse(status_code=503, content={"detail": exc.detail()})


RESOURCE_LIMITS = resource_limits.load_resource_limits()  # invalid env -> fail fast
ASR_SLOT = resource_limits.ConcurrencySlot(RESOURCE_LIMITS.asr_concurrency)
EXTRACT_DOC_SLOT = resource_limits.ConcurrencySlot(RESOURCE_LIMITS.extract_doc_concurrency)
TTS_CLOUD_LIMITER = resource_limits.SlidingWindowLimiter(RESOURCE_LIMITS.tts_cloud_requests_per_minute)
log = logging.getLogger(__name__)
from services.api.library_api import MAX_SHADOWING_UPLOAD_BYTES
_MULTIPART = resource_limits.MULTIPART_OVERHEAD_BYTES
app.add_middleware(resource_limits.BodySizeLimitMiddleware, caps={
    "/api/transcribe": RESOURCE_LIMITS.transcribe_max_bytes + _MULTIPART,
    "/api/assess": RESOURCE_LIMITS.transcribe_max_bytes + _MULTIPART,
    "/api/extract-doc": RESOURCE_LIMITS.extract_doc_max_bytes + _MULTIPART,
    "/api/tts": resource_limits.JSON_BODY_MAX_BYTES,
    "/api/segment": resource_limits.JSON_BODY_MAX_BYTES,
}, patterns=[
    (r"/api/library/items/[^/]+/shadowing/attempt", MAX_SHADOWING_UPLOAD_BYTES + _MULTIPART),
], default_cap=RESOURCE_LIMITS.api_body_max_bytes)  # every other /api/* body
from services.auth.browser import BrowserSessionBoundary, router as account_router
app.include_router(account_router,prefix='/api')
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(BrowserSessionBoundary)
from services.api.lesson_api import router as lesson_router
from services.api.chunk_api import router as chunk_router
from services.api.realtime_api import router as realtime_router
from services.api.media_discovery_api import router as media_discovery_router
from services.api.library_api import router as library_router
from services.api.study_bank_api import router as study_bank_router
from services.api.review_api import router as review_router
from services.api.speaking_api import router as speaking_router
from services.api.integration_api import router as integration_router
from services.api.dictionary_api import router as dictionary_router
from services.api.ai_chunk_api import router as ai_chunk_router
from services.api.topic_api import router as topic_router

app.include_router(
    lesson_router,
    prefix="/api"
)
app.include_router(
    chunk_router,
    prefix="/api"
)
app.include_router(
    realtime_router,
    prefix="/api"
)
app.include_router(
    media_discovery_router,
    prefix="/api"
)
app.include_router(
    library_router,
    prefix="/api"
)
app.include_router(
    study_bank_router,
    prefix="/api"
)
app.include_router(
    review_router,
    prefix="/api"
)
app.include_router(
    speaking_router,
    prefix="/api"
)
app.include_router(
    integration_router,
    prefix="/api"
)
app.include_router(
    dictionary_router,
    prefix="/api"
)
app.include_router(
    ai_chunk_router,
    prefix="/api"
)
app.include_router(
    topic_router,
    prefix="/api"
)
# 口音 + 性别 → 默认嗓音（用对话级新嗓音，比老的 Aria/Guy 自然很多）
VOICES = {
    ("en-US", "female"): "en-US-AvaNeural",
    ("en-US", "male"):   "en-US-AndrewNeural",
    ("en-GB", "female"): "en-GB-SoniaNeural",
    ("en-GB", "male"):   "en-GB-RyanNeural",
    ("de-DE", "female"): "de-DE-KatjaNeural",
    ("de-DE", "male"):   "de-DE-ConradNeural",
}

# 给前端选的精选自然嗓音
VOICE_LIST = {
    "en-US": [
        {"id": "en-US-AvaNeural",     "label": "Ava（女·自然）"},
        {"id": "en-US-EmmaNeural",    "label": "Emma（女·亲切）"},
        {"id": "en-US-AndrewNeural",  "label": "Andrew（男·自然）"},
        {"id": "en-US-BrianNeural",   "label": "Brian（男·随和）"},
    ],
    "en-GB": [
        {"id": "en-GB-SoniaNeural",   "label": "Sonia（女·自然）"},
        {"id": "en-GB-LibbyNeural",   "label": "Libby（女·年轻）"},
        {"id": "en-GB-RyanNeural",    "label": "Ryan（男·自然）"},
        {"id": "en-GB-ThomasNeural",  "label": "Thomas（男·沉稳）"},
    ],
    "de-DE": [
        {"id": "de-DE-KatjaNeural",  "label": "Katja（女·标准德语）"},
        {"id": "de-DE-ConradNeural", "label": "Conrad（男·标准德语）"},
    ],
}

class TTSReq(BaseModel):
    text: str = Field(max_length=RESOURCE_LIMITS.tts_max_chars)
    accent: str = "en-US"        # en-US / en-GB
    gender: str = "female"        # female / male（无指定 voice 时的兜底）
    voice: Optional[str] = None   # 指定具体嗓音，优先于 accent/gender
    rate: float = 1.0             # 0.5 ~ 2.0

TTS_TIMEOUT_SECONDS = 20


def _tts_error(status_code: int, code: str, message: str) -> HTTPException:
    """Return a stable, non-sensitive error contract for pronunciation clients."""
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )

def rate_to_str(rate: float) -> str:
    # edge-tts 的语速是百分比字符串： 1.0->+0%  1.2->+20%  0.5->-50%
    pct = int(round((rate - 1.0) * 100))
    return f"{pct:+d}%"

async def synth(text: str, voice: str, rate: float):
    """合成音频，同时收集每个词的时间点（WordBoundary）。edge-tts 在这里才导入。"""
    return await edge_tts_provider.synthesize(text, voice, rate_to_str(rate))

_edge_synth = synth


def _tts_dependency_missing() -> bool:
    # The built-in Edge provider needs edge-tts. Checked before the cloud limiter so
    # a CORE-only install answers 503 without spending the caller's TTS quota.
    # (A replaced `synth` is a different provider and brings its own dependencies.)
    return synth is _edge_synth and capabilities.missing_dependency(edge_tts_provider.CAPABILITY) is not None

_cache: dict = {}   # (text, voice, rate) -> (audio, marks)，避免重复合成

@app.get("/api/voices")
async def api_voices():
    return VOICE_LIST

@app.post("/api/tts")
async def api_tts(req: TTSReq, _identity: IdentityDependency):
    voice = req.voice or VOICES.get((req.accent, req.gender), VOICES[("en-US", "female")])
    key = (req.text, voice, round(req.rate, 2))
    if key in _cache:
        audio, marks = _cache[key]
    else:
        if _tts_dependency_missing():
            raise OptionalDependencyMissing(edge_tts_provider.CAPABILITY, "edge_tts")
        if _identity.mode is DeploymentMode.CLOUD:  # cache hits cost no upstream call
            retry_after = TTS_CLOUD_LIMITER.check(_identity.authenticated_user_id or "")
            if retry_after is not None:
                raise resource_limits.limit_error(
                    429, "tts_rate_limited", "Too many pronunciation requests. Please retry shortly.",
                    headers={"Retry-After": str(retry_after)})
        try:
            async with asyncio.timeout(TTS_TIMEOUT_SECONDS):
                audio, marks = await synth(req.text, voice, req.rate)
        except TimeoutError as exc:
            raise _tts_error(
                504,
                "tts_upstream_timeout",
                "The pronunciation service did not respond in time.",
            ) from exc
        except edge_tts_provider.NoAudioReceived as exc:
            raise _tts_error(
                502,
                "tts_no_audio",
                "The pronunciation service returned no audio.",
            ) from exc
        except edge_tts_provider.ClientResponseError as exc:
            if exc.status in {401, 403}:
                raise _tts_error(
                    502,
                    "tts_upstream_rejected",
                    "The pronunciation service rejected the request.",
                ) from exc
            raise _tts_error(
                502,
                "tts_upstream_error",
                "The pronunciation service returned an unexpected response.",
            ) from exc
        except (edge_tts_provider.ClientError, edge_tts_provider.WebSocketError) as exc:
            raise _tts_error(
                503,
                "tts_upstream_unavailable",
                "The pronunciation service could not be reached.",
            ) from exc
        except edge_tts_provider.EdgeTTSException as exc:
            raise _tts_error(
                502,
                "tts_upstream_error",
                "The pronunciation service returned an unexpected response.",
            ) from exc
        if not audio:
            raise _tts_error(
                502,
                "tts_no_audio",
                "The pronunciation service returned no audio.",
            )
        if len(_cache) > 800:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (audio, marks)
    return {
        "audio_b64": base64.b64encode(audio).decode("ascii"),
        "mime": "audio/mpeg",
        "marks": marks,
    }

# ===================== 视频提取 =====================
class ExtractReq(BaseModel):
    url: str
    start: Optional[float] = None   # 秒
    end: Optional[float] = None
    vocals: bool = False            # 去除背景音（Demucs 人声分离）
    source_language: SourceLanguage = "en"

@app.post("/api/extract")
def api_extract(req: ExtractReq, _storage: PersonalStorageDependency):    # 用同步函数，FastAPI 自动丢线程池（yt-dlp/whisper 是阻塞的）
    if extract_media is media_extractor.extract_media:  # a replaced extractor brings its own dependencies
        media_extractor.ensure_runnable()
    try:
        return extract_media(
            req.url,
            req.start,
            req.end,
            req.vocals,
            req.source_language,
        )
    except OptionalDependencyMissing:
        raise
    except Exception as ex:
        return JSONResponse(status_code=400, content={"error": str(ex)})

# ---------- Azure 发音评测 ----------
AZURE_KEY_FILE = BASE / "azure_key.txt"
AZURE_ENV_KEY = os.environ.get("AZURE_SPEECH_KEY")   # 环境变量优先；设了就锁定，面板不覆盖
AZURE_KEY = AZURE_ENV_KEY
AZURE_REGION = os.environ.get("AZURE_SPEECH_REGION", "eastasia")

def _load_azure_from_file():
    """环境变量没设时，从项目根 azure_key.txt 读 key/region 到全局（第1行=key，可选第2行=region）。
    该文件含密钥，勿外发/提交 git。设置面板保存后会调它即时生效，无需重启。"""
    global AZURE_KEY, AZURE_REGION
    if AZURE_ENV_KEY:
        return
    if AZURE_KEY_FILE.exists():
        lines = [l.strip() for l in AZURE_KEY_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
        if lines:
            AZURE_KEY = lines[0]
            if len(lines) > 1:
                AZURE_REGION = lines[1]

_load_azure_from_file()


def _to_wav16k(raw: bytes, suffix: str, max_seconds: Optional[float] = None) -> str:
    """把上传的音频(webm/ogg/wav…)用 ffmpeg 转成 Azure 要的 16k 单声道 16bit PCM wav，返回临时文件路径。"""
    input_path = ""
    output_path = ""
    transcode_succeeded = False
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix or ".bin", delete=False) as fin:
            input_path = fin.name
            fin.write(raw)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fout:
            output_path = fout.name
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", input_path,
                "-ar", "16000", "-ac", "1", "-f", "wav",
                *(["-t", str(max_seconds)] if max_seconds else []), output_path,
            ],
            check=True,
            capture_output=True,
        )
        transcode_succeeded = True
        return output_path
    finally:
        if input_path:
            try:
                os.unlink(input_path)
            except OSError:
                pass
        if output_path and not transcode_succeeded:
            try:
                os.unlink(output_path)
            except OSError:
                pass


AZURE_CAPABILITY = capabilities.AZURE_ASSESSMENT


def _assess(wav_path: str, reference_text: str, language: str) -> dict:
    """对 wav 跑 Azure 发音评测（音素粒度 + 漏读多读 + 韵律），返回结构化结果。阻塞调用，放线程池里跑。"""
    speechsdk = require(capabilities.AZURE_MODULE, AZURE_CAPABILITY)
    speech_config = speechsdk.SpeechConfig(subscription=AZURE_KEY, region=AZURE_REGION)
    audio_config = speechsdk.audio.AudioConfig(filename=wav_path)
    pa = speechsdk.PronunciationAssessmentConfig(
        reference_text=reference_text,
        grading_system=speechsdk.PronunciationAssessmentGradingSystem.HundredMark,
        granularity=speechsdk.PronunciationAssessmentGranularity.Phoneme,
        enable_miscue=True,
    )
    try:
        pa.enable_prosody_assessment()   # 韵律（语调/重音），个别区域不支持就跳过
    except Exception:
        pass
    recognizer = speechsdk.SpeechRecognizer(
        speech_config=speech_config, language=language, audio_config=audio_config)
    pa.apply_to(recognizer)
    result = recognizer.recognize_once()

    if result.reason == speechsdk.ResultReason.NoMatch:
        return {"ok": False, "error": "no_speech", "message": "没听到清晰的语音，请靠近麦克风重读。"}
    if result.reason == speechsdk.ResultReason.Canceled:
        det = result.cancellation_details
        return {"ok": False, "error": "canceled",
                "message": f"Azure 取消：{det.reason} {det.error_details or ''}".strip()}

    r = speechsdk.PronunciationAssessmentResult(result)
    words = []
    for w in (r.words or []):
        words.append({
            "word": w.word,
            "accuracy": round(w.accuracy_score, 1) if w.accuracy_score is not None else None,
            "error": w.error_type,   # None / Mispronunciation / Omission / Insertion
            "phonemes": [{"p": ph.phoneme, "score": round(ph.accuracy_score, 1)}
                         for ph in (w.phonemes or [])],
        })
    return {
        "ok": True,
        "recognized": result.text,
        "scores": {
            "pronunciation": round(r.pronunciation_score, 1) if r.pronunciation_score is not None else None,
            "accuracy": round(r.accuracy_score, 1) if r.accuracy_score is not None else None,
            "fluency": round(r.fluency_score, 1) if r.fluency_score is not None else None,
            "completeness": round(r.completeness_score, 1) if r.completeness_score is not None else None,
            "prosody": round(r.prosody_score, 1) if getattr(r, "prosody_score", None) is not None else None,
        },
        "words": words,
    }


@app.post("/api/assess")
async def api_assess(_access: ProviderAccessDependency,
                     audio: UploadFile = File(...),
                     reference_text: str = Form(...),
                     accent: str = Form("en-US")):
    # Order (V2-05): provider gate (dependency above), SDK installed, key configured,
    # audio present, then ffmpeg when it runs. Installation is reported before configuration
    # because a key cannot help a server without the SDK.
    capabilities.ensure_installed(AZURE_CAPABILITY)
    if not AZURE_KEY:
        return JSONResponse(status_code=503, content={
            "ok": False, "error": "not_configured",
            "message": "未配置 Azure 发音评测。设环境变量 AZURE_SPEECH_KEY / AZURE_SPEECH_REGION 后重启即可。"})
    raw = await audio.read()
    if not raw:
        return JSONResponse(status_code=400, content={"ok": False, "error": "empty", "message": "没收到音频。"})
    suffix = os.path.splitext(audio.filename or "")[1] or ".webm"
    language = accent if accent in ("en-US", "en-GB") else "en-US"
    wav = None
    try:
        try:
            wav = await run_in_threadpool(_to_wav16k, raw, suffix)
        except FileNotFoundError as exc:
            # The real PATH lookup is the ffmpeg check (tests and CI fake subprocess.run);
            # capabilities.report() uses the same lookup through shutil.which.
            if not capabilities.ffmpeg_not_found(exc):
                raise
            raise OptionalDependencyMissing(FFMPEG_CAPABILITY, "ffmpeg") from exc
        return await run_in_threadpool(_assess, wav, reference_text, language)
    except OptionalDependencyMissing:
        raise
    except subprocess.CalledProcessError as ex:
        # ffmpeg's stderr names temp paths and the build; it stays in the server log.
        log.warning("assess: transcode failed: %r", ex.stderr)
        return JSONResponse(status_code=400, content={
            "ok": False, "error": "transcode", "message": "音频转码失败。"})
    except Exception:
        log.exception("assess: pronunciation assessment failed")
        return JSONResponse(status_code=500, content={
            "ok": False, "error": "assess", "message": "发音评测失败，请稍后重试。"})
    finally:
        if wav:
            try: os.unlink(wav)
            except OSError: pass


# ---------- Azure key 设置面板（App 内填 key，存了即时生效、无需重启）----------
@app.get("/api/config/azure")
async def get_azure_config(_storage: PersonalStorageDependency):
    tail = AZURE_KEY[-4:] if (AZURE_KEY and len(AZURE_KEY) >= 4) else ""
    return {"configured": bool(AZURE_KEY), "region": AZURE_REGION,
            "key_tail": tail, "locked": bool(AZURE_ENV_KEY)}


@app.post("/api/config/azure")
async def set_azure_config(
    request: Request, _storage: PersonalStorageDependency
):
    """把 key/region 写进 azure_key.txt 并更新全局，立刻生效。环境变量配过的话拒绝覆盖。"""
    global AZURE_KEY, AZURE_REGION
    if AZURE_ENV_KEY:
        return JSONResponse(status_code=409, content={
            "ok": False, "message": "已用环境变量 AZURE_SPEECH_KEY 配置，设置面板不覆盖它。"})
    try:
        data = await request.json()
    except Exception:
        data = {}
    key = (data.get("key") or "").strip()
    region = (data.get("region") or "").strip() or "southeastasia"
    if not key:
        return JSONResponse(status_code=400, content={"ok": False, "message": "key 不能为空。"})
    try:
        AZURE_KEY_FILE.write_text(key + "\n" + region + "\n", encoding="utf-8")
    except OSError as ex:
        return JSONResponse(status_code=500, content={"ok": False, "message": "写入 azure_key.txt 失败：" + str(ex)})
    AZURE_KEY = key
    AZURE_REGION = region
    return {"ok": True, "configured": True, "region": region, "key_tail": key[-4:] if len(key) >= 4 else ""}


# ---------- 基础识别（本地 Whisper，免费离线；跟读没配 Azure 时的兜底，不依赖 Google）----------
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
_whisper = None
_whisper_init_lock = threading.Lock()


LOCAL_WHISPER_CAPABILITY = capabilities.LOCAL_WHISPER


def _transcribe_text(wav_path: str) -> str:
    """对一小段录音做本地转写，返回整段文字（用于跟读"基础"引擎的文字匹配）。"""
    global _whisper
    if _whisper is None:
        with _whisper_init_lock:
            if _whisper is None:
                WhisperModel = require("faster_whisper", LOCAL_WHISPER_CAPABILITY).WhisperModel
                _whisper = WhisperModel(
                    WHISPER_MODEL,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=6,
                )
    segs, _ = _whisper.transcribe(wav_path, language="en", beam_size=1, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segs).strip()


_local_transcribe_text = _transcribe_text
FFMPEG_CAPABILITY = capabilities.FFMPEG


def _local_whisper_missing() -> bool:
    # The built-in recogniser needs faster-whisper. Checked before the ASR slot and
    # before ffmpeg runs, so a CORE-only install answers a stable 503 without doing
    # any transcode work and no slot can leak. (A replaced _transcribe_text is a
    # different recogniser and brings its own dependencies.)
    return (_transcribe_text is _local_transcribe_text
            and capabilities.missing_dependency(LOCAL_WHISPER_CAPABILITY) is not None)


def _wav_seconds(wav_path: str) -> float:
    with wave.open(wav_path, "rb") as handle:
        return handle.getnframes() / float(handle.getframerate() or 1)


@app.post("/api/transcribe")
async def api_transcribe(
    _identity: IdentityDependency, audio: UploadFile = File(...)
):
    max_seconds = RESOURCE_LIMITS.transcribe_max_seconds
    raw = await resource_limits.read_upload_capped(audio, RESOURCE_LIMITS.transcribe_max_bytes)
    if not raw:
        return JSONResponse(status_code=400, content={"ok": False, "message": "没收到音频。"})
    if _local_whisper_missing():
        raise OptionalDependencyMissing(LOCAL_WHISPER_CAPABILITY, "faster_whisper")
    if not ASR_SLOT.try_acquire():
        raise resource_limits.asr_busy()
    suffix = os.path.splitext(audio.filename or "")[1] or ".webm"
    wav = None
    try:
        # "-t" bounds ffmpeg's decode work; the decoded WAV length is the duration
        # check, because container headers can lie (or, for MediaRecorder WebM, be absent).
        try:
            wav = await run_in_threadpool(_to_wav16k, raw, suffix, max_seconds + 1)
        except FileNotFoundError as exc:
            if not capabilities.ffmpeg_not_found(exc):  # only a missing ffmpeg is "not installed"
                raise
            raise OptionalDependencyMissing(FFMPEG_CAPABILITY, "ffmpeg") from exc
        if _wav_seconds(wav) > max_seconds:
            raise resource_limits.limit_error(
                422, "audio_too_long", f"Audio longer than {max_seconds} seconds is not accepted.")
        text = await run_in_threadpool(_transcribe_text, wav)
        return {"ok": True, "text": text}
    except (HTTPException, OptionalDependencyMissing):  # CORE-only install: stable 503
        raise
    except (subprocess.CalledProcessError, wave.Error, EOFError) as ex:
        log.warning("transcribe: transcode failed: %r", getattr(ex, "stderr", ex))
        return JSONResponse(status_code=400, content={
            "ok": False, "code": "transcode_failed", "message": "音频转码失败。"})
    except Exception:
        log.exception("transcribe: local recognition failed")
        return JSONResponse(status_code=500, content={
            "ok": False, "code": "asr_failed", "message": "本地识别失败。"})
    finally:
        ASR_SLOT.release()
        if wav:
            try: os.unlink(wav)
            except OSError: pass


# ---------- 上传 PDF / Word 提取文字 ----------
def _clean_doc_text(t: str) -> str:
    """整理提取出的文本：去 PDF 断词换行、段内换行合成空格、保留段落分隔（每段一行）。
    这样前端 splitSentences 只按句末标点切句，不会被 PDF 的行内换行错切。"""
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"-\n(\w)", r"\1", t)                 # 修 PDF 常见的断词换行 exam-\nple -> example
    out = []
    for para in re.split(r"\n\s*\n+", t):            # 空行分段
        line = " ".join(s.strip() for s in para.split("\n") if s.strip())
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if line:
            out.append(line)
    return "\n".join(out)


def _extract_doc_text(raw: bytes, filename: str) -> str:
    """Parse in an isolated, rlimited child process (services/document_worker.py)."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".doc":
        raise ValueError("doc_old")
    if ext not in (".pdf", ".docx"):
        raise ValueError("unsupported")
    if ext == ".docx":  # cheap central-directory check before paying for a child
        resource_limits.check_docx_archive(raw, RESOURCE_LIMITS.docx_max_uncompressed_bytes)
    limits = RESOURCE_LIMITS
    return run_document_extraction(
        raw, ext, pdf_max_pages=limits.pdf_max_pages,
        docx_max_uncompressed=limits.docx_max_uncompressed_bytes,
        memory_bytes=limits.doc_parse_memory_bytes, cpu_seconds=limits.doc_parse_cpu_seconds,
        timeout_seconds=limits.doc_parse_timeout_seconds, max_chars=limits.doc_max_chars,
    )


_DOC_LIMIT_MESSAGES = {
    "document_too_many_pages": "PDF 页数超过上限。",
    "document_too_large": "文档内容过大（解压后或提取出的文字超出上限）。",
    "document_too_complex": "文档过于复杂，超出解析资源上限。",
}


def _document_unreadable(ex: Optional[Exception] = None) -> HTTPException:
    if ex is not None:
        log.warning("extract-doc: parse failed", exc_info=ex)
    return resource_limits.limit_error(
        422, "document_unreadable", "文件无法解析，请确认是完整的 PDF 或 .docx 文件。")


DOCUMENT_CAPABILITIES = {ext: capability for ext, (_module, capability) in
                         capabilities.DOCUMENT_PARSERS.items()}


@app.post("/api/extract-doc")
async def api_extract_doc(
    _identity: IdentityDependency, doc: UploadFile = File(...)
):
    raw = await resource_limits.read_upload_capped(doc, RESOURCE_LIMITS.extract_doc_max_bytes)
    if not raw:
        return JSONResponse(status_code=400, content={"ok": False, "message": "没收到文件。"})
    name = doc.filename or ""
    ext = os.path.splitext(name)[1].lower()
    # Same module check the worker child makes, before a slot or a child is spent. The
    # child runs with -E -s, so a parser reachable only via PYTHONPATH or user site-packages
    # passes here and still answers the child's own 503 dependency_missing.
    if ext in DOCUMENT_CAPABILITIES:
        capabilities.ensure_installed(DOCUMENT_CAPABILITIES[ext])
    if not EXTRACT_DOC_SLOT.try_acquire():
        raise resource_limits.document_busy()
    try:
        text = await run_in_threadpool(_extract_doc_text, raw, name)
    except resource_limits.DocumentDependencyMissing as err:  # CORE-only install
        raise HTTPException(status_code=503, detail=err.detail()) from err
    except resource_limits.DocumentWorkerUnavailable as err:
        log.error("extract-doc: %s", err)
        raise resource_limits.limit_error(
            503, "document_worker_unavailable", "文档解析暂不可用。") from err
    except resource_limits.DocumentLimitError as err:
        if err.code != "document_unreadable":
            raise resource_limits.limit_error(422, err.code, _DOC_LIMIT_MESSAGES[err.code]) from err
        raise _document_unreadable() from err
    except ValueError as ve:
        if str(ve) not in ("doc_old", "unsupported"):
            raise _document_unreadable(ve) from ve
        msg = ("旧版 .doc 暂不支持，请用 Word 另存为 .docx 或导出 PDF 再上传。"
               if str(ve) == "doc_old" else "只支持 PDF 和 .docx 文件。")
        return JSONResponse(status_code=400, content={"ok": False, "message": msg})
    except Exception as ex:
        # Parsers of untrusted files raise anything; details stay in server logs.
        raise _document_unreadable(ex) from ex
    finally:
        EXTRACT_DOC_SLOT.release()
    text = _clean_doc_text(text)
    if not text:
        msg = ("这个 PDF 没有可提取的文字（多半是扫描/图片版），需要 OCR 才能识别，暂未支持。"
               if ext == ".pdf" else "文档里没提取到文字。")
        return JSONResponse(status_code=400, content={"ok": False, "message": msg})
    return {"ok": True, "text": text, "chars": len(text)}


# ---------- 盲听免空格：按真实英文词切（答案词优先消歧）----------
# 和"把字母对齐到答案"无关：用词频做动态规划断词，歧义处偏向答案里出现过的词，
# 所以打对的能拿全分，听错的也切成可读真词，不会把 long day 毁成 longd ay。
_WS_READY = False
_WS_TOTAL = 1

def _ws_prepare():
    global _WS_READY, _WS_TOTAL
    if not _WS_READY:
        from wordsegment import load as _load, UNIGRAMS
        _load()
        _WS_TOTAL = sum(UNIGRAMS.values()) or 1
        _WS_READY = True


def word_break(text: str, answer: str, maxlen: int = 20):
    from wordsegment import UNIGRAMS
    _ws_prepare()
    s = "".join(c for c in text.lower() if c.isalpha())   # 只留字母：忽略用户打的空格/标点（含手误的空格）
    if not s:
        return []
    ans = {}
    for tok in re.findall(r"[a-z']+", answer.lower()):
        ans[tok.replace("'", "")] = tok                   # 去撇号做键，值=原词（带撇号，回显时还原，如 youre->you're）

    def cost(w: str) -> float:
        if w in ans:
            return 0.5                                    # 答案里的词：强烈偏向，消歧
        c = UNIGRAMS.get(w)
        if c:
            return -math.log10(c / _WS_TOTAL)             # 常见词：词频越高越便宜
        return 12 + len(w)                                # 未知词重罚：逼着切成已知词

    n = len(s)
    best = [0.0] + [float("inf")] * n
    back = [0] * (n + 1)
    for i in range(1, n + 1):
        for j in range(max(0, i - maxlen), i):
            v = best[j] + cost(s[j:i])
            if v < best[i]:
                best[i] = v
                back[i] = j
    out, i = [], n
    while i > 0:
        j = back[i]
        w = s[j:i]
        out.append(ans.get(w, w))
        i = j
    return out[::-1]


class SegReq(BaseModel):
    text: str = Field(max_length=RESOURCE_LIMITS.segment_max_chars)
    answer: str = Field("", max_length=RESOURCE_LIMITS.segment_max_chars)


@app.post("/api/segment")
async def api_segment(req: SegReq):
    words = await run_in_threadpool(word_break, req.text, req.answer)
    return {"words": words}


# ---------- 音标：本地 CMU 词典→IPA（离线、覆盖广、不依赖国外词典 API）----------
_e2ipa = None
@app.get("/api/ipa")
async def api_ipa(word: str = Query("", max_length=RESOURCE_LIMITS.ipa_max_chars)):
    """查单词音标。本地 eng_to_ipa（含 CMU 词典，规则/不规则/人名/缩写都覆盖）。
    查不到的生僻/合成词返回空串，前端再退到在线词典兜底。"""
    global _e2ipa
    w = (word or "").strip()
    if not w:
        return {"ipa": ""}
    try:
        if _e2ipa is None:
            import eng_to_ipa as _e2ipa
        res = _e2ipa.convert(w)
    except Exception:
        return {"ipa": ""}
    ok = bool(res) and "*" not in res and res.strip().lower() != w.lower()
    return {"ipa": res if ok else ""}


@app.get("/api/capabilities")
async def api_capabilities(identity: IdentityDependency):
    """V2-05 / C7: which optional capabilities this server can serve, and why not.

    Same identity rule as the learning routes (cloud: an authenticated session).
    Only state codes are returned; whether an Azure key is configured is one
    reason code, never the key, its tail or the region.
    """
    return capabilities.report(identity.mode, configured={AZURE_CAPABILITY: bool(AZURE_KEY)})


@app.get("/api/health")
async def health():
    if deployment_mode() is DeploymentMode.CLOUD:
        return {"ok": True}
    return {"ok": True, "azure": bool(AZURE_KEY), "region": AZURE_REGION}

def _safe_static_file(root: Path, relative_path: str) -> Path:
    """Resolve one public file without allowing traversal or symlink escapes."""
    resolved_root = root.resolve()
    candidate = (resolved_root / relative_path).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return candidate


def _personal_frontend_index():
    index_path = FRONTEND_DIST / "index.html"
    if not index_path.is_file():
        return PlainTextResponse(
            "Personal frontend build is missing at frontend/dist/index.html. "
            "Run `cd frontend && npm run build`, or use the Vite development "
            "server at http://localhost:5173.",
            status_code=503,
        )
    return FileResponse(index_path)


# Explicit public-file routes stay ahead of the SPA fallback. API routers above
# remain authoritative for /api/*, while generated media never shares the
# frontend asset root.
@app.get("/media/{media_path:path}", include_in_schema=False)
async def media_file(media_path: str, _storage: PersonalStorageDependency):
    return FileResponse(_safe_static_file(MEDIA, media_path))


@app.get("/assets/{asset_path:path}", include_in_schema=False)
async def frontend_asset(asset_path: str):
    return FileResponse(
        _safe_static_file(FRONTEND_DIST / "assets", asset_path)
    )


@app.get("/", include_in_schema=False)
async def index():
    return _personal_frontend_index()


@app.get("/{frontend_path:path}", include_in_schema=False)
async def frontend_route(frontend_path: str):
    if frontend_path == "api" or frontend_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API route not found")
    if frontend_path == "media" or frontend_path.startswith("media/"):
        raise HTTPException(status_code=404, detail="Media file not found")
    if frontend_path == "assets" or frontend_path.startswith("assets/"):
        raise HTTPException(status_code=404, detail="Frontend asset not found")
    try:
        public_file = _safe_static_file(FRONTEND_DIST, frontend_path)
    except HTTPException:
        pass
    else:
        return FileResponse(public_file)
    return _personal_frontend_index()
