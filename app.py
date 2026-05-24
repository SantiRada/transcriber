import os
import sys
import json
import uuid
import threading
import tempfile
import datetime
import shutil
import zipfile
import io
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_file

# ── Path resolution (works both as script and PyInstaller bundle) ─────────────
if getattr(sys, 'frozen', False):
    # Running as compiled .exe — templates live next to the executable
    _APP_DIR = Path(sys.executable).parent
    # User data (projects, settings, exports) go to %APPDATA%\Transcriber
    BASE_DIR = Path(os.environ.get('APPDATA', str(Path.home()))) / 'Transcriber'
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    # Prepend exe directory so bundled ffmpeg.exe / ffprobe.exe are found first
    os.environ["PATH"] = str(_APP_DIR) + os.pathsep + os.environ.get("PATH", "")
else:
    _APP_DIR = Path(__file__).parent
    BASE_DIR = Path(__file__).parent

app = Flask(__name__, template_folder=str(_APP_DIR / 'templates'))
app.config["MAX_CONTENT_LENGTH"] = None

# BASE_DIR already set above — do NOT redefine it here
UPLOAD_DIR    = tempfile.mkdtemp(prefix="transcriber_")
EXPORTS_DIR   = BASE_DIR / "exports"
EXPORTS_DIR.mkdir(exist_ok=True)
SETTINGS_FILE = BASE_DIR / "settings.json"

AVATARS_DIR = BASE_DIR / "avatars"
AVATARS_DIR.mkdir(exist_ok=True)

tasks: dict = {}
lock = threading.Lock()

_model      = None
_model_name = None
_model_lock = threading.Lock()

# Voice-cloning model cache (XTTS v2)
_vc_model      = None
_vc_model_lock = threading.Lock()

SPEED_FACTORS = {
    "tiny":     0.3, "base":   0.6, "small":    1.2,
    "medium":   2.5, "large":  5.0, "large-v2": 5.0, "large-v3": 5.0,
}
VALID_MODELS = set(SPEED_FACTORS.keys())

VOICES = {
    "aria":    "en-US-AriaNeural",
    "jenny":   "en-US-JennyNeural",
    "guy":     "en-US-GuyNeural",
    "andrew":  "en-US-AndrewNeural",
    "sonia":   "en-GB-SoniaNeural",
    "natasha": "en-AU-NatashaNeural",
}

# Default Edge TTS voice per target language
LANG_VOICES = {
    "en": "en-US-AriaNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "it": "it-IT-ElsaNeural",
    "pt": "pt-BR-FranciscaNeural",
    "ja": "ja-JP-NanamiNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "ko": "ko-KR-SunHiNeural",
    "ru": "ru-RU-SvetlanaNeural",
    "ar": "ar-SA-ZariyahNeural",
    "nl": "nl-NL-FennaNeural",
    "pl": "pl-PL-AgnieszkaNeural",
    "tr": "tr-TR-EmelNeural",
}

LANG_NAMES = {
    "en": "English",
    "fr": "Français",
    "de": "Deutsch",
    "it": "Italiano",
    "pt": "Português",
    "ja": "日本語",
    "zh": "中文",
    "ko": "한국어",
    "ru": "Русский",
    "ar": "العربية",
    "nl": "Nederlands",
    "pl": "Polski",
    "tr": "Türkçe",
}

VIDEO_EXTS = [".mp4", ".mov", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".m4a"]


# ── Settings ──────────────────────────────────────────────────────────────────

def _load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"groq_api_key": "", "projects_dir": "projects", "use_voice_clone": False}


def _save_settings_to_disk(data: dict):
    SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_projects_dir() -> Path:
    s  = _load_settings()
    pd = s.get("projects_dir", "projects")
    p  = Path(pd)
    if not p.is_absolute():
        p = BASE_DIR / pd
    p.mkdir(parents=True, exist_ok=True)
    return p


# Ensure settings file and default projects dir exist at startup
if not SETTINGS_FILE.exists():
    _save_settings_to_disk({"groq_api_key": "", "projects_dir": "projects"})
get_projects_dir()


# ── Project helpers ───────────────────────────────────────────────────────────

def _project_path(pid: str) -> Path:
    return get_projects_dir() / pid / "project.json"


def _load_project(pid: str) -> dict | None:
    p = _project_path(pid)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None

    # ── Migrate legacy srtEN / audioPath into langs dict ──────────────────
    if "langs" not in data:
        data["langs"] = {}
    if data.get("srtEN") and "en" not in data["langs"]:
        data["langs"]["en"] = {
            "srt":       data["srtEN"],
            "audioPath": data.get("audioPath", ""),
        }
    return data


def _save_project(data: dict):
    pid      = data["id"]
    proj_dir = get_projects_dir() / pid
    proj_dir.mkdir(exist_ok=True)
    _project_path(pid).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if data.get("srtES"):
        (proj_dir / "subtitles_es.srt").write_text(data["srtES"], encoding="utf-8")
    if data.get("srtEN"):
        (proj_dir / "subtitles_en.srt").write_text(data["srtEN"], encoding="utf-8")


def _now() -> str:
    return datetime.datetime.utcnow().isoformat()


def _next_project_number() -> int:
    pd = get_projects_dir()
    return sum(1 for d in pd.iterdir() if d.is_dir() and (d / "project.json").exists()) + 1


def _find_video(pid: str) -> Path | None:
    proj_dir = get_projects_dir() / pid
    for ext in VIDEO_EXTS:
        p = proj_dir / f"video{ext}"
        if p.exists():
            return p
    return None


# ── Audio / SRT helpers ───────────────────────────────────────────────────────

def srt_to_vtt(srt_text: str) -> str:
    out = ["WEBVTT", ""]
    for line in srt_text.splitlines():
        out.append(line.replace(",", ".") if " --> " in line else line)
    return "\n".join(out) + "\n"


def srt_ts_to_secs(ts: str) -> float:
    ts    = ts.strip().replace(",", ".")
    parts = ts.split(":")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])


def parse_srt_simple(srt_text: str) -> list[dict]:
    blocks = srt_text.strip().split("\n\n")
    subs   = []
    for block in blocks:
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        try:
            arrow = lines[1].split(" --> ")
            start = srt_ts_to_secs(arrow[0])
            end   = srt_ts_to_secs(arrow[1])
            text  = " ".join(lines[2:]).strip()
            if text:
                subs.append({"start": start, "end": end, "text": text})
        except Exception:
            continue
    return subs


# ── Model helpers ─────────────────────────────────────────────────────────────

def get_model(name: str):
    global _model, _model_name
    if _model is None or _model_name != name:
        with _model_lock:
            if _model is None or _model_name != name:
                import whisper
                _model      = whisper.load_model(name)
                _model_name = name
    return _model


def get_duration(path: str) -> float | None:
    import subprocess
    try:
        r   = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
            capture_output=True, text=True, timeout=60,
        )
        dur = float(json.loads(r.stdout).get("format", {}).get("duration", 0))
        return dur if dur > 0 else None
    except Exception:
        return None


def estimate(duration: float | None, model_name: str) -> float | None:
    if not duration:
        return None
    return duration * SPEED_FACTORS.get(model_name, 1.5)


def build_prompt(words: list[str]) -> str:
    return ", ".join(w.strip() for w in words if w.strip())


def format_text(segments: list[dict]) -> str:
    paragraphs: list[str] = []
    buf:        list[str] = []
    prev_end = 0.0
    for seg in segments:
        txt = seg["text"].strip()
        if not txt:
            continue
        gap = seg["start"] - prev_end
        if (gap > 1.5 or len(buf) >= 6) and buf:
            paragraphs.append(" ".join(buf))
            buf = []
        buf.append(txt)
        prev_end = seg["end"]
    if buf:
        paragraphs.append(" ".join(buf))
    return "\n\n".join(paragraphs)


def format_srt(segments: list[dict]) -> str:
    def ts(seconds: float) -> str:
        h  = int(seconds // 3600)
        m  = int((seconds % 3600) // 60)
        s  = int(seconds % 60)
        ms = int(round((seconds % 1) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    lines = []
    index = 1
    for seg in segments:
        txt = seg["text"].strip()
        if not txt:
            continue
        lines += [str(index), f"{ts(seg['start'])} --> {ts(seg['end'])}", txt, ""]
        index += 1
    return "\n".join(lines)


# ── Transcription ─────────────────────────────────────────────────────────────

def run_transcription(task_id: str, filepath: str, language: str,
                      model_name: str, vocabulary: list[str],
                      project_id: str | None = None):
    try:
        with lock:
            tasks[task_id]["status"] = "loading"
        model = get_model(model_name)
        with lock:
            tasks[task_id]["status"] = "transcribing"

        kwargs: dict = {
            "temperature": 0,
            "compression_ratio_threshold": 2.4,
            "no_speech_threshold": 0.6,
            "condition_on_previous_text": False,
        }
        if language and language != "auto":
            kwargs["language"] = language
        prompt = build_prompt(vocabulary)
        if prompt:
            kwargs["initial_prompt"] = prompt

        result    = model.transcribe(filepath, **kwargs)

        _cancelled = False
        with lock:
            if tasks[task_id].get("cancelled"):
                tasks[task_id]["status"] = "cancelled"
                _cancelled = True
        if _cancelled:
            # If project was brand-new (no srtES yet), delete it
            if project_id:
                proj = _load_project(project_id)
                if proj and not proj.get("srtES"):
                    shutil.rmtree(get_projects_dir() / project_id, ignore_errors=True)
            return

        segments  = result.get("segments", [])
        srt_text  = format_srt(segments)
        orig_name = tasks[task_id].get("original_name", "")

        with lock:
            tasks[task_id].update({
                "status": "done",
                "text":   format_text(segments),
                "srt":    srt_text,
                "detected_language": result.get("language", ""),
            })

        if project_id:
            proj = _load_project(project_id)
            if proj:
                proj["srtES"]            = srt_text
                proj["detectedLanguage"] = result.get("language", "")
                proj["originalName"]     = orig_name
                proj["updatedAt"]        = _now()
                _save_project(proj)

    except Exception as e:
        with lock:
            tasks[task_id].update({"status": "error", "error": str(e)})
    finally:
        if filepath.startswith(UPLOAD_DIR):
            try:
                os.remove(filepath)
            except Exception:
                pass


# ── Translation ───────────────────────────────────────────────────────────────

def _parse_srt_full(srt_text: str) -> list[dict]:
    """Parse SRT into dicts keeping the raw timestamp strings for reconstruction."""
    blocks = srt_text.strip().split("\n\n")
    subs   = []
    for block in blocks:
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        try:
            idx   = int(lines[0].strip())
            arrow = lines[1].split(" --> ")
            start = srt_ts_to_secs(arrow[0])
            end   = srt_ts_to_secs(arrow[1])
            text  = "\n".join(lines[2:]).strip()
            if text:
                subs.append({
                    "index":   idx,
                    "startTs": arrow[0].strip(),
                    "endTs":   arrow[1].strip(),
                    "start":   start,
                    "end":     end,
                    "text":    text,
                })
        except Exception:
            continue
    return subs


def run_translation(task_id: str, srt_content: str, api_key: str,
                    project_id: str | None = None,
                    target_lang: str = "en"):
    """
    Translate source SRT → target language using Groq with duration-aware localization.

    Each subtitle block is sent with its available duration in seconds.
    The model produces text that fits the TTS window at ~16 chars/sec.
    """
    try:
        import json as _json
        from groq import Groq

        subs = _parse_srt_full(srt_content)
        if not subs:
            raise ValueError("No se pudo parsear el contenido SRT.")

        client = Groq(api_key=api_key)

        target_name = LANG_NAMES.get(target_lang, target_lang.upper())

        # Compact JSON: id, duration, source text
        sub_list = [
            {
                "id":   s["index"],
                "secs": round(s["end"] - s["start"], 2),
                "src":  s["text"],
            }
            for s in subs
        ]

        SYSTEM_PROMPT = (
            f"You are a professional dubbing localization expert who adapts subtitles "
            f"for voice-over work.\n\n"

            f"INPUT: a JSON array where each object has:\n"
            f"  • id   – subtitle number\n"
            f"  • secs – seconds available to speak this line\n"
            f"  • src  – original source text\n\n"

            f"TASK: produce a natural-{target_name} LOCALIZATION for each subtitle. "
            f"Localization means you may rephrase or restructure the idea so it sounds "
            f"like natural spoken {target_name}. The core meaning must be preserved.\n\n"

            f"DURATION LIMIT (hard ceiling — do not exceed):\n"
            f"  TTS voices read at approximately 16 characters per second.\n"
            f"  Maximum characters for a subtitle = secs × 16.\n"
            f"  • NEVER exceed that limit — audio would be cut off mid-word.\n"
            f"  • Translating shorter than the limit is perfectly fine; languages "
            f"differ in verbosity and silence beats repetition every time.\n"
            f"  • NEVER pad, repeat, or add filler words to fill the window.\n"
            f"  • If the idea fits in fewer words in {target_name}, use fewer words.\n\n"

            f"PROPER NOUNS & NAMES:\n"
            f"  • Personal names, place names, and brand names must be adapted so a "
            f"{target_name} TTS voice can pronounce them without skipping them.\n"
            f"  • If the name has an established {target_name} equivalent, use it "
            f"(e.g. 'John' → 'Jean' in French, 'James' → 'Jaime' in Spanish).\n"
            f"  • If there is no standard equivalent, write a phonetic approximation "
            f"using {target_name} letters/sounds (e.g. 'Mike' → 'Maïk' in French, "
            f"'Kevin' → 'Kévin').\n"
            f"  • Technical terms and brand names that are universally recognized "
            f"(e.g. YouTube, iPhone) may stay as-is.\n\n"

            f"RULES:\n"
            f"  1. Keep the same register (formal/informal) as the original.\n"
            f"  2. Output ONLY a valid JSON array: "
            '[{"id": 1, "out": "..."}, {"id": 2, "out": "..."}, ...]\n'
            f"  3. No markdown, no code fences, no extra text — pure JSON."
        )

        # Try models in order; skip to next on rate-limit or decommissioned errors.
        MODELS_FALLBACK = [
            "llama-3.3-70b-versatile",                       # best quality
            "llama-3.1-8b-instant",                          # fast fallback
            "llama-3.1-70b-versatile",                       # alternative 70B
            "meta-llama/llama-4-scout-17b-16e-instruct",     # Llama 4
        ]

        def _is_skippable(exc: Exception) -> bool:
            s = str(exc).lower()
            return any(k in s for k in (
                "429", "rate_limit", "quota",
                "decommissioned", "deprecated", "not supported",
            ))

        response = None
        last_error = None
        for model_name in MODELS_FALLBACK:
            try:
                response = client.chat.completions.create(
                    model       = model_name,
                    temperature = 0.3,
                    max_tokens  = 8192,
                    messages    = [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user",   "content": _json.dumps(sub_list, ensure_ascii=False)},
                    ],
                )
                print(f"[Translation] Usando modelo: {model_name}", flush=True)
                break  # success
            except Exception as exc:
                last_error = exc
                if _is_skippable(exc):
                    print(f"[Translation] {model_name} no disponible ({exc}), probando siguiente…", flush=True)
                    continue
                raise  # unexpected error → propagate immediately

        if response is None:
            raise last_error  # all models exhausted

        raw = (response.choices[0].message.content or "").strip()

        if not raw:
            raise ValueError(
                "El modelo devolvió una respuesta vacía. "
                "Intentá de nuevo o revisá la API key."
            )

        # ── Normalize raw response ────────────────────────────────────────
        import re as _re

        # Strip markdown code fences (```json … ``` or ``` … ```)
        raw = _re.sub(r'^```(?:json)?\s*', '', raw, flags=_re.MULTILINE)
        raw = _re.sub(r'```\s*$',          '', raw, flags=_re.MULTILINE)
        raw = raw.strip()

        # If the model added prose before/after, extract just the JSON array
        if not raw.startswith("["):
            m = _re.search(r'\[.*\]', raw, _re.DOTALL)
            if m:
                raw = m.group(0)

        # ── Parse JSON, salvaging partial/truncated responses ─────────────
        try:
            items = _json.loads(raw)
        except _json.JSONDecodeError:
            last_brace = raw.rfind("}")
            if last_brace != -1:
                salvaged = raw[: last_brace + 1]
                if not salvaged.strip().startswith("["):
                    salvaged = "[" + salvaged
                salvaged += "]"
                try:
                    items = _json.loads(salvaged)
                    print(f"[Translation] JSON parcial rescatado: {len(items)} ítems", flush=True)
                except _json.JSONDecodeError:
                    raise ValueError(
                        f"No se pudo parsear la respuesta del modelo.\n"
                        f"Primeros 200 chars: {raw[:200]}"
                    )
            else:
                raise ValueError(
                    f"Respuesta del modelo no contiene JSON válido.\n"
                    f"Primeros 200 chars: {raw[:200]}"
                )

        translations: dict[int, str] = {
            item["id"]: item.get("out", item.get("en", "")).strip()
            for item in items
            if isinstance(item, dict) and "id" in item
        }

        # Rebuild SRT with original timestamps and new target-language text
        out_blocks = []
        for s in subs:
            out_text = translations.get(s["index"], s["text"]).strip()
            out_blocks.append(
                f"{s['index']}\n{s['startTs']} --> {s['endTs']}\n{out_text}"
            )
        translated_srt = "\n\n".join(out_blocks) + "\n"

        with lock:
            if tasks[task_id].get("cancelled"):
                tasks[task_id]["status"] = "cancelled"
                return

            tasks[task_id].update({
                "status":      "done",
                "srt":         translated_srt,
                "target_lang": target_lang,
            })

        if project_id:
            proj = _load_project(project_id)
            if proj:
                if "langs" not in proj:
                    proj["langs"] = {}
                if target_lang not in proj["langs"]:
                    proj["langs"][target_lang] = {}
                proj["langs"][target_lang]["srt"] = translated_srt
                # Backward-compat: keep srtEN for English
                if target_lang == "en":
                    proj["srtEN"] = translated_srt
                proj["updatedAt"] = _now()
                _save_project(proj)

    except Exception as e:
        with lock:
            if not tasks[task_id].get("cancelled"):
                tasks[task_id].update({"status": "error", "error": str(e)})


# ── Voice-cloning helpers ─────────────────────────────────────────────────────

def _vc_status() -> dict:
    """
    Try to actually import chatterbox-tts and return a status dict:
      {"available": bool, "error": str | None}
    """
    try:
        from chatterbox.tts import ChatterboxTTS  # noqa: F401
        return {"available": True, "error": None}
    except ImportError as exc:
        return {"available": False, "error": str(exc)}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _vc_available() -> bool:
    return _vc_status()["available"]


def _get_vc_model():
    """Load (and cache) ChatterboxTTS. Uses CUDA automatically if available."""
    global _vc_model
    with _vc_model_lock:
        if _vc_model is None:
            try:
                import torch
                from chatterbox.tts import ChatterboxTTS
                device = "cuda" if torch.cuda.is_available() else "cpu"
                print(f"[VC] Cargando ChatterboxTTS en {device.upper()}…", flush=True)
                _vc_model = ChatterboxTTS.from_pretrained(device)
                print(f"[VC] Modelo listo en {device.upper()}.", flush=True)
            except ImportError:
                raise RuntimeError(
                    "El paquete 'chatterbox-tts' no está instalado. "
                    "Instálalo con: pip install chatterbox-tts"
                )
        return _vc_model


def _extract_reference_wav(project_id: str) -> str | None:
    """
    Extract the first 5 s of the project video as a 22 050 Hz mono WAV.
    Caches the result as reference_voice.wav in the project folder.
    Returns the path, or None on failure.

    NOTE: limited to 5 s on purpose. ChatterboxTTS's speaker encoder
    chunks audio longer than ~6-8 s into multiple windows, returning
    conds with batch-dim > 1. generate() then fails with a torch.cat
    shape mismatch ("Expected size 1 but got size 2").
    """
    import subprocess as _sub
    proj_dir = get_projects_dir() / project_id
    ref_path = str(proj_dir / "reference_voice.wav")

    # Invalidate stale cache created with the old 15 s extraction
    if os.path.exists(ref_path):
        try:
            r = _sub.run(
                ["ffprobe", "-v", "quiet", "-print_format", "json",
                 "-show_format", ref_path],
                capture_output=True, text=True, timeout=15,
            )
            dur = float(json.loads(r.stdout).get("format", {}).get("duration", 0))
            if dur > 7:
                print(f"[VC] Regenerando caché de referencia ({dur:.1f}s → 5s)…", flush=True)
                os.unlink(ref_path)
        except Exception:
            try: os.unlink(ref_path)
            except Exception: pass

    if os.path.exists(ref_path):
        return ref_path

    # Look for the stored video (saved as video.<ext> during upload)
    video_file = None
    for ext in VIDEO_EXTS:
        candidate = proj_dir / f"video{ext}"
        if candidate.exists():
            video_file = str(candidate)
            break

    if not video_file:
        return None

    try:
        _sub.run(
            ["ffmpeg", "-y", "-i", video_file,
             "-t", "5",            # ≤5 s keeps speaker encoder in single-window mode
             "-vn",
             "-acodec", "pcm_s16le",
             "-ar", "22050",
             "-ac", "1",
             ref_path],
            capture_output=True, timeout=60, check=True,
        )
    except Exception:
        return None

    return ref_path if os.path.exists(ref_path) else None



# ── Synthesis ─────────────────────────────────────────────────────────────────

def run_synthesis(task_id: str, subs: list[dict], voice: str,
                  original_name: str, project_id: str | None = None,
                  use_voice_clone: bool = False,
                  target_lang: str = "en",
                  avatar_id: str | None = None):
    try:
        import io as _io
        import subprocess as _sp
        import tempfile as _tmp
        import os as _os
        from pydub import AudioSegment

        # ── Generate audio segments (one per subtitle) ────────────────────
        if use_voice_clone and project_id:
            # ── Path B: ChatterboxTTS voice cloning ───────────────────────
            # IMPORTANT: ChatterboxTTS is NOT thread-safe. The model mutates
            # shared buffers during generate(). Always run sequentially.
            import torchaudio as _torchaudio

            # Phase 1: load model
            with lock:
                tasks[task_id]["progress"] = "Cargando modelo de voz…"

            ref_wav = _extract_reference_wav(project_id)
            if not ref_wav:
                raise RuntimeError(
                    "No se encontró el audio de referencia. "
                    "El proyecto debe tener un video con audio."
                )

            vc_model = _get_vc_model()
            total    = len(subs)

            # Phase 2: compute voice conditionals once.
            # For avatars: use the pre-extracted ref.wav (≤5 s) stored in the
            # avatar folder. Call prepare_conditionals() directly — do NOT
            # assign torch.load(conds.pt) because those conds may have been
            # built from long audio (batch-dim > 1 → torch.cat error).
            with lock:
                tasks[task_id]["progress"] = "Calculando perfil de voz…"

            if avatar_id:
                av_data = _load_avatar(avatar_id)
                av_ref  = (av_data or {}).get("ref_wav_path", "")
                if av_ref and _os.path.exists(av_ref):
                    ref_for_conds = av_ref
                    print(f"[VC] Avatar '{avatar_id}': usando {av_ref}", flush=True)
                else:
                    ref_for_conds = ref_wav
                    print("[VC] Avatar ref WAV no encontrado, usando audio del video…", flush=True)
            else:
                ref_for_conds = ref_wav

            print("[VC] Calculando embeddings de voz…", flush=True)
            vc_model.prepare_conditionals(ref_for_conds)
            print("[VC] Embeddings listos.", flush=True)

            # Phase 3: generate each segment sequentially.
            # Sequential is mandatory — parallel workers sharing vc_model
            # corrupt each other's internal tensor buffers mid-forward-pass.
            audio_segs: list = [None] * total
            print(f"[VC] Generando {total} segmentos · secuencial · CPU", flush=True)

            for i, sub in enumerate(subs):
                with lock:
                    if tasks[task_id].get("cancelled"):
                        tasks[task_id]["status"] = "cancelled"
                        return
                    tasks[task_id]["progress"] = f"Segmento {i + 1}/{total}"

                tmp = _os.path.join(_tmp.gettempdir(), f"cbx_{task_id}_{i}.wav")
                try:
                    wav = vc_model.generate(sub["text"])
                    _torchaudio.save(tmp, wav, vc_model.sr)
                    audio_segs[i] = AudioSegment.from_wav(tmp)
                    print(f"[VC] ✓ Segmento {i + 1}/{total} ({len(audio_segs[i])} ms)", flush=True)
                except Exception as exc:
                    import traceback as _tb
                    print(f"[VC] ✗ Segmento {i + 1}: {exc}", flush=True)
                    print(_tb.format_exc(), flush=True)
                finally:
                    try: _os.unlink(tmp)
                    except Exception: pass
        else:
            # ── Path A: Edge TTS preset voices ────────────────────────────
            import asyncio
            import edge_tts

            # For English, use the user-selected voice; for others, use the
            # language default from LANG_VOICES.
            tts_voice = voice if target_lang == "en" else LANG_VOICES.get(
                target_lang, LANG_VOICES["en"]
            )

            async def tts_segment(text: str) -> bytes:
                for attempt in range(3):
                    try:
                        communicate = edge_tts.Communicate(text, tts_voice)
                        chunks = []
                        async for chunk in communicate.stream():
                            if chunk["type"] == "audio":
                                chunks.append(chunk["data"])
                        data = b"".join(chunks)
                        if data:
                            return data
                    except Exception:
                        pass
                    await asyncio.sleep(1)
                return b""

            async def tts_all() -> list[bytes]:
                results = []
                for s in subs:
                    with lock:
                        if tasks[task_id].get("cancelled"):
                            break
                    results.append(await tts_segment(s["text"]))
                return results

            audio_bytes_list = asyncio.run(tts_all())

            with lock:
                if tasks[task_id].get("cancelled"):
                    tasks[task_id]["status"] = "cancelled"
                    return

            audio_segs = [
                AudioSegment.from_mp3(_io.BytesIO(b)) if b else None
                for b in audio_bytes_list
            ]

        # ── atempo speedup helper (pitch-preserving via ffmpeg) ───────────

        def _speedup(seg: AudioSegment, factor: float) -> AudioSegment:
            """
            Speed up `seg` by `factor` without changing pitch.
            Uses ffmpeg's atempo filter (range 0.5–2.0).
            Falls back to the original segment on any error.
            """
            factor = min(max(round(factor, 4), 1.0), 2.0)
            if factor < 1.02:
                return seg

            # Find ffmpeg: pydub stores the resolved path after first use
            ffmpeg_bin = (
                getattr(AudioSegment, "converter", None)
                or getattr(AudioSegment, "ffmpeg", None)
                or "ffmpeg"
            )

            tmp_in  = _os.path.join(_tmp.gettempdir(),
                                    f"trs_in_{_os.getpid()}.wav")
            tmp_out = _os.path.join(_tmp.gettempdir(),
                                    f"trs_out_{_os.getpid()}.mp3")
            try:
                seg.export(tmp_in, format="wav")
                proc = _sp.run(
                    [ffmpeg_bin, "-y", "-i", tmp_in,
                     "-filter:a", f"atempo={factor:.4f}",
                     "-c:a", "libmp3lame", "-q:a", "4",
                     tmp_out],
                    capture_output=True, timeout=60,
                )
                if proc.returncode == 0 and _os.path.getsize(tmp_out) > 0:
                    return AudioSegment.from_mp3(tmp_out)
            except Exception:
                pass
            finally:
                for f in (tmp_in, tmp_out):
                    try:
                        _os.unlink(f)
                    except Exception:
                        pass
            return seg  # fallback: return unchanged

        # ── Overlay loop (shared by both paths) ──────────────────────────
        total_ms = int(subs[-1]["end"] * 1000) + 500
        full     = AudioSegment.silent(duration=total_ms)

        for i, (sub, seg) in enumerate(zip(subs, audio_segs)):
            if seg is None:
                continue
            start_ms = int(sub["start"] * 1000)
            sub_end_ms = int(sub["end"] * 1000)

            # Hard limit: never overlap the next subtitle (50 ms guard).
            if i + 1 < len(subs):
                hard_limit_ms = int(subs[i + 1]["start"] * 1000) - 50
            else:
                hard_limit_ms = sub_end_ms + 1500  # last subtitle: generous

            # Soft limit: subtitle's own end + 300 ms grace so natural
            # sentence endings don't get chopped by a tight timestamp.
            soft_limit_ms = sub_end_ms + 300
            max_end_ms    = min(soft_limit_ms, hard_limit_ms)
            max_ms        = max(0, max_end_ms - start_ms)

            if len(seg) > max_ms:
                factor = len(seg) / max_ms  # e.g. 1.15 = 15 % too long
                if factor <= 1.50:
                    # Speed up to fit — all words spoken, just a bit faster.
                    # Imperceptible up to ~1.15x, acceptable up to ~1.40x.
                    seg = _speedup(seg, factor)
                    # If _speedup fell back (error), trim as safety net
                    if len(seg) > max_ms:
                        seg = seg[:max_ms].fade_out(min(120, max_ms // 4))
                else:
                    # Audio is >50 % longer than the window — Groq produced
                    # text that is far too long. Trim as last resort.
                    seg = seg[:max_ms].fade_out(min(120, max_ms // 4))

            full = full.overlay(seg, position=start_ms)

        pd = get_projects_dir()
        if project_id:
            proj_dir   = pd / project_id
            proj_dir.mkdir(exist_ok=True)
            audio_path = str(proj_dir / f"audio_{target_lang}.mp3")
        else:
            audio_path = os.path.join(UPLOAD_DIR, f"{task_id}_{target_lang}.mp3")

        full.export(audio_path, format="mp3", bitrate="128k")

        with lock:
            tasks[task_id].update({
                "status":        "done",
                "audio_path":    audio_path,
                "original_name": original_name,
                "target_lang":   target_lang,
            })

        if project_id:
            proj = _load_project(project_id)
            if proj:
                if "langs" not in proj:
                    proj["langs"] = {}
                if target_lang not in proj["langs"]:
                    proj["langs"][target_lang] = {}
                proj["langs"][target_lang]["audioPath"] = audio_path
                # Backward-compat: keep top-level audioPath for English
                if target_lang == "en":
                    proj["audioPath"] = audio_path
                proj["updatedAt"] = _now()
                _save_project(proj)

    except Exception as e:
        with lock:
            tasks[task_id].update({"status": "error", "error": str(e)})


# ── Avatar helpers ────────────────────────────────────────────────────────────

def _avatar_dir(aid: str) -> Path:
    return AVATARS_DIR / aid

def _avatar_path(aid: str) -> Path:
    return AVATARS_DIR / aid / "avatar.json"

def _load_avatar(aid: str) -> dict | None:
    p = _avatar_path(aid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None

def _save_avatar(data: dict):
    aid = data["id"]
    d   = _avatar_dir(aid)
    d.mkdir(exist_ok=True)
    _avatar_path(aid).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

def _load_avatar_conds(avatar_id: str):
    """Load pre-computed ChatterboxTTS conditionals from disk."""
    av = _load_avatar(avatar_id)
    if not av or av.get("status") != "ready":
        return None
    conds_path = av.get("conds_path", "")
    if not conds_path or not os.path.exists(conds_path):
        return None
    try:
        import torch
        return torch.load(conds_path, weights_only=False)
    except Exception as exc:
        print(f"[Avatar] Error cargando conds: {exc}", flush=True)
        return None


def run_avatar_training(task_id: str, avatar_id: str):
    """
    Merge reference clips → run prepare_conditionals → save conds.pt
    This is the one-time training step.
    """
    try:
        import subprocess as _sp
        from pydub import AudioSegment

        av = _load_avatar(avatar_id)
        if not av:
            raise RuntimeError("Avatar no encontrado.")

        av_dir = _avatar_dir(avatar_id)

        with lock:
            tasks[task_id].update({"status": "training", "progress": "Extrayendo audio…"})

        # Extract audio from each video capped at 5 s total.
        # ChatterboxTTS's speaker encoder chunks audio > ~6-8 s into multiple
        # windows → conds get batch-dim > 1 → torch.cat error in generate().
        REF_CAP_MS = 5000
        combined = AudioSegment.empty()
        for vpath in av.get("videos", []):
            if not os.path.exists(vpath):
                continue
            if len(combined) >= REF_CAP_MS:
                break
            tmp = os.path.join(tempfile.gettempdir(), f"av_{uuid.uuid4().hex}.wav")
            try:
                _sp.run(
                    ["ffmpeg", "-y", "-i", vpath,
                     "-t", "5", "-vn", "-acodec", "pcm_s16le",
                     "-ar", "22050", "-ac", "1", tmp],
                    capture_output=True, timeout=30, check=True,
                )
                seg = AudioSegment.from_wav(tmp)
                remaining = REF_CAP_MS - len(combined)
                combined += seg[:remaining]
            except Exception as e:
                print(f"[Avatar] Error extrayendo {vpath}: {e}", flush=True)
            finally:
                try: os.unlink(tmp)
                except: pass

        if len(combined) == 0:
            raise RuntimeError("No se pudo extraer audio de los videos.")

        ref_path = str(av_dir / "ref.wav")
        combined.export(ref_path, format="wav")
        print(f"[Avatar] ref.wav: {len(combined)/1000:.1f}s", flush=True)

        with lock:
            tasks[task_id]["progress"] = "Calculando embeddings de voz…"

        vc_model = _get_vc_model()
        print(f"[Avatar] Entrenando '{av['name']}'…", flush=True)
        vc_model.prepare_conditionals(ref_path)

        import torch
        conds_path = str(av_dir / "conds.pt")
        torch.save(vc_model.conds, conds_path)

        av["status"]       = "ready"
        av["conds_path"]   = conds_path
        av["ref_wav_path"] = ref_path
        av["updatedAt"]    = _now()
        _save_avatar(av)

        with lock:
            tasks[task_id].update({"status": "done", "avatar_id": avatar_id})

        print(f"[Avatar] '{av['name']}' listo.", flush=True)

    except Exception as exc:
        print(f"[Avatar] Error entrenando: {exc}", flush=True)
        av = _load_avatar(avatar_id)
        if av:
            av["status"] = "error"
            av["error"]  = str(exc)
            av["updatedAt"] = _now()
            _save_avatar(av)
        with lock:
            tasks[task_id].update({"status": "error", "error": str(exc)})


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ── Settings routes ───────────────────────────────────────────────────────────

@app.route("/api/settings", methods=["GET"])
def get_settings_route():
    s = _load_settings()
    # Expose whether the TTS package is available so the frontend can
    # enable / disable the voice-clone toggle accordingly.
    vc = _vc_status()
    s["vc_available"] = vc["available"]
    s["vc_error"]     = vc["error"]
    return jsonify(s)


@app.route("/api/settings", methods=["PUT"])
def update_settings_route():
    body = request.get_json() or {}
    s    = _load_settings()
    for k in ("groq_api_key", "projects_dir", "use_voice_clone"):
        if k in body:
            s[k] = body[k]
    pd = s.get("projects_dir", "projects")
    p  = Path(pd) if Path(pd).is_absolute() else BASE_DIR / pd
    p.mkdir(parents=True, exist_ok=True)
    _save_settings_to_disk(s)
    return jsonify({"ok": True})


@app.route("/api/clear", methods=["POST"])
def clear_all():
    pd = get_projects_dir()
    if pd.exists():
        shutil.rmtree(pd)
        pd.mkdir(exist_ok=True)
    if EXPORTS_DIR.exists():
        shutil.rmtree(EXPORTS_DIR)
        EXPORTS_DIR.mkdir(exist_ok=True)
    return jsonify({"ok": True})


# ── Project CRUD ──────────────────────────────────────────────────────────────

@app.route("/api/projects", methods=["GET"])
def list_projects():
    pd       = get_projects_dir()
    projects = []
    for d in pd.iterdir():
        if d.is_dir():
            proj = _load_project(d.name)   # applies migration + validates JSON
            if proj:
                projects.append(proj)
    projects.sort(key=lambda x: x.get("updatedAt", ""), reverse=True)
    return jsonify(projects)


@app.route("/api/projects", methods=["POST"])
def create_project():
    n   = _next_project_number()
    pid = str(uuid.uuid4())
    now = _now()
    data = {
        "id":               pid,
        "name":             f"Untitled {n}",
        "originalName":     "",
        "srtES":            "",
        "srtEN":            "",        # kept for backward compat
        "detectedLanguage": "",
        "audioPath":        "",        # kept for backward compat
        "langs":            {},        # { "en": {"srt":..,"audioPath":..}, "fr": ... }
        "createdAt":        now,
        "updatedAt":        now,
    }
    _save_project(data)
    return jsonify(data), 201


@app.route("/api/projects/<pid>", methods=["GET"])
def get_project(pid: str):
    data = _load_project(pid)
    if not data:
        return jsonify({"error": "Not found"}), 404
    return jsonify(data)


@app.route("/api/projects/<pid>", methods=["PUT"])
def update_project(pid: str):
    data = _load_project(pid)
    if not data:
        return jsonify({"error": "Not found"}), 404
    body = request.get_json() or {}
    for k in ("name", "srtES", "srtEN", "detectedLanguage", "originalName", "audioPath"):
        if k in body:
            data[k] = body[k]
    if "langs" in body:
        if "langs" not in data:
            data["langs"] = {}
        # Deep-merge: keep existing lang entries, overwrite sent ones
        for lang_code, lang_data in body["langs"].items():
            if lang_code not in data["langs"]:
                data["langs"][lang_code] = {}
            data["langs"][lang_code].update(lang_data)
    data["updatedAt"] = _now()
    _save_project(data)
    return jsonify(data)


@app.route("/api/projects/<pid>", methods=["DELETE"])
def delete_project(pid: str):
    proj_dir = get_projects_dir() / pid
    if proj_dir.exists():
        shutil.rmtree(proj_dir)
    return jsonify({"ok": True})


@app.route("/api/languages")
def get_languages():
    return jsonify(LANG_NAMES)


@app.route("/api/projects/<pid>/audio/<lang>")
def project_audio_lang(pid: str, lang: str):
    proj = _load_project(pid)
    if not proj:
        return jsonify({"error": "Not found"}), 404
    audio_path = (proj.get("langs") or {}).get(lang, {}).get("audioPath", "")
    # Backward compat for English
    if not audio_path and lang == "en":
        audio_path = proj.get("audioPath", "")
    if not audio_path or not os.path.exists(audio_path):
        return jsonify({"error": "No audio"}), 404
    return send_file(audio_path, conditional=True, mimetype="audio/mpeg")


@app.route("/api/projects/<pid>/video")
def project_video(pid: str):
    video_path = _find_video(pid)
    if not video_path:
        return jsonify({"error": "No video"}), 404
    return send_file(video_path, conditional=True)


@app.route("/api/projects/<pid>/export", methods=["POST"])
def export_project(pid: str):
    proj = _load_project(pid)
    if not proj:
        return jsonify({"error": "Not found"}), 404

    body      = request.get_json() or {}
    fmt       = body.get("format", "srt")
    safe_name = proj["name"].replace(" ", "_").replace("/", "_").replace("\\", "_")
    out_dir   = EXPORTS_DIR / safe_name
    out_dir.mkdir(parents=True, exist_ok=True)

    if proj.get("srtES"):
        content = srt_to_vtt(proj["srtES"]) if fmt == "vtt" else proj["srtES"]
        (out_dir / f"subtitles_es.{fmt}").write_text(content, encoding="utf-8")

    # Export all translated languages
    langs = proj.get("langs") or {}
    video_path = _find_video(pid)
    if video_path:
        shutil.copy2(video_path, out_dir / f"video{video_path.suffix}")

    for lang_code, lang_data in langs.items():
        lang_srt = lang_data.get("srt", "")
        if lang_srt:
            content = srt_to_vtt(lang_srt) if fmt == "vtt" else lang_srt
            (out_dir / f"subtitles_{lang_code}.{fmt}").write_text(content, encoding="utf-8")
        lang_audio = lang_data.get("audioPath", "")
        if lang_audio and os.path.exists(lang_audio):
            shutil.copy2(lang_audio, out_dir / f"audio_{lang_code}.mp3")
            if video_path:
                import subprocess
                merged = str(out_dir / f"video_{lang_code}{video_path.suffix}")
                try:
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", str(video_path), "-i", lang_audio,
                         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-shortest", merged],
                        capture_output=True, timeout=300
                    )
                except Exception:
                    pass

    # Backward-compat: if no langs dict but old audioPath exists
    if not langs:
        audio_path = proj.get("audioPath", "")
        if audio_path and os.path.exists(audio_path):
            shutil.copy2(audio_path, out_dir / "audio_en.mp3")

    return jsonify({"ok": True, "path": str(out_dir)})


@app.route("/api/projects/<pid>/export-tyt", methods=["GET"])
def export_tyt(pid: str):
    proj = _load_project(pid)
    if not proj:
        return jsonify({"error": "Not found"}), 404

    proj_dir = get_projects_dir() / pid
    buf      = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.json", json.dumps(proj, ensure_ascii=False, indent=2))
        for f in proj_dir.iterdir():
            if f.name != "project.json" and f.is_file():
                zf.write(f, f.name)

    buf.seek(0)
    safe_name = proj["name"].replace(" ", "_").replace("/", "_").replace("\\", "_")
    return send_file(
        buf, mimetype="application/octet-stream",
        as_attachment=True, download_name=f"{safe_name}.tyt"
    )


@app.route("/api/import-tyt", methods=["POST"])
def import_tyt():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "No file provided"}), 400

    pd = get_projects_dir()
    try:
        buf = io.BytesIO(f.read())
        with zipfile.ZipFile(buf, "r") as zf:
            proj_data              = json.loads(zf.read("project.json").decode("utf-8"))
            pid                    = proj_data.get("id") or str(uuid.uuid4())
            proj_data["id"]        = pid
            proj_data["updatedAt"] = _now()

            proj_dir = pd / pid
            proj_dir.mkdir(exist_ok=True)

            for name in zf.namelist():
                if name == "project.json":
                    continue
                (proj_dir / name).write_bytes(zf.read(name))

            (proj_dir / "project.json").write_text(
                json.dumps(proj_data, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        return jsonify(proj_data), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ── Upload / Transcribe / Translate / Synthesize / Status / Audio ─────────────

@app.route("/api/upload", methods=["POST"])
def upload():
    f = request.files.get("video")
    if not f or not f.filename:
        return jsonify({"error": "No file provided"}), 400

    project_id    = request.form.get("project_id", "")
    tid           = str(uuid.uuid4())
    original_name = Path(f.filename).stem
    ext           = Path(f.filename).suffix or ".mp4"

    if project_id:
        proj_dir = get_projects_dir() / project_id
        proj_dir.mkdir(exist_ok=True)
        filepath = str(proj_dir / f"video{ext}")
    else:
        filepath = os.path.join(UPLOAD_DIR, tid + ext)

    f.save(filepath)
    duration = get_duration(filepath)

    with lock:
        tasks[tid] = {
            "status":        "uploaded",
            "path":          filepath,
            "duration":      duration,
            "original_name": original_name,
            "in_project":    bool(project_id),
            "cancelled":     False,
        }

    return jsonify({"task_id": tid, "duration": duration})


@app.route("/api/transcribe", methods=["POST"])
def transcribe():
    data       = request.get_json()
    tid        = data.get("task_id")
    language   = data.get("language", "auto")
    model_name = data.get("model", "small")
    vocabulary = data.get("vocabulary", [])
    project_id = data.get("project_id")

    if model_name not in VALID_MODELS:
        model_name = "small"

    with lock:
        task = tasks.get(tid)

    if not task or task["status"] != "uploaded":
        return jsonify({"error": "Invalid task"}), 400

    threading.Thread(
        target=run_transcription,
        args=(tid, task["path"], language, model_name, vocabulary, project_id),
        daemon=True,
    ).start()

    return jsonify({"ok": True, "estimated": estimate(task.get("duration"), model_name)})


@app.route("/api/translate", methods=["POST"])
def translate_route():
    data        = request.get_json()
    srt_content = data.get("srt", "").strip()
    project_id  = data.get("project_id")
    target_lang = data.get("target_lang", "en")

    if target_lang not in LANG_VOICES:
        target_lang = "en"

    if not srt_content:
        return jsonify({"error": "No SRT content provided"}), 400

    s       = _load_settings()
    api_key = (
        s.get("groq_api_key", "").strip()
        or request.headers.get("X-Groq-Api-Key", "").strip()
        or os.environ.get("GROQ_API_KEY", "").strip()
        or ""
    )

    tid         = str(uuid.uuid4())
    block_count = max(1, srt_content.count("\n\n") + 1)
    estimated   = max(8, block_count * 0.2)

    with lock:
        tasks[tid] = {"status": "translating", "target_lang": target_lang, "cancelled": False}

    threading.Thread(
        target=run_translation,
        args=(tid, srt_content, api_key, project_id, target_lang),
        daemon=True,
    ).start()

    return jsonify({"task_id": tid, "estimated": estimated, "target_lang": target_lang})


@app.route("/api/synthesize", methods=["POST"])
def synthesize():
    data             = request.get_json()
    srt_content      = data.get("srt", "").strip()
    voice_key        = data.get("voice", "aria")
    original_name    = data.get("original_name", "audio")
    project_id       = data.get("project_id")
    use_voice_clone  = bool(data.get("use_voice_clone", False))
    target_lang      = data.get("target_lang", "en")
    avatar_id        = data.get("avatar_id")

    if target_lang not in LANG_VOICES:
        target_lang = "en"

    if not srt_content:
        return jsonify({"error": "No SRT content provided"}), 400

    # Validate voice-clone request
    if use_voice_clone:
        if not project_id:
            return jsonify({"error": "project_id is required for voice cloning"}), 400
        if not _vc_available():
            return jsonify({
                "error": (
                    "El paquete 'chatterbox-tts' no está instalado. "
                    "Instálalo con: pip install chatterbox-tts"
                )
            }), 400

    voice = VOICES.get(voice_key, VOICES["aria"])
    subs  = parse_srt_simple(srt_content)

    if not subs:
        return jsonify({"error": "Could not parse SRT"}), 400

    tid = str(uuid.uuid4())
    if use_voice_clone:
        try:
            import torch
            if torch.cuda.is_available():
                secs_per_seg = 8    # GPU: ~5-10 s/seg
            else:
                workers = min(4, os.cpu_count() or 2)
                secs_per_seg = max(15, 60 // workers)  # CPU parallel: ~15-30 s/seg
        except Exception:
            secs_per_seg = 45
        estimated = max(20, len(subs) * secs_per_seg + 15)  # +15 s model load
    else:
        estimated = max(5, len(subs) * 0.6)

    with lock:
        tasks[tid] = {"status": "synthesizing", "target_lang": target_lang, "cancelled": False}

    # If avatar is selected, force voice clone path
    if avatar_id:
        use_voice_clone = True

    threading.Thread(
        target=run_synthesis,
        args=(tid, subs, voice, original_name, project_id, use_voice_clone, target_lang, avatar_id),
        daemon=True,
    ).start()

    return jsonify({"task_id": tid, "estimated": estimated, "target_lang": target_lang})


@app.route("/api/status/<tid>")
def status(tid: str):
    with lock:
        task = dict(tasks.get(tid, {}))

    if not task:
        return jsonify({"error": "Not found"}), 404

    resp: dict = {"status": task.get("status")}
    if task.get("target_lang"):
        resp["target_lang"] = task.get("target_lang")
    if task.get("status") == "synthesizing" and task.get("progress"):
        resp["progress"] = task.get("progress")
    if task.get("status") == "done":
        resp["text"]              = task.get("text", "")
        resp["srt"]               = task.get("srt", "")
        resp["detected_language"] = task.get("detected_language", "")
        resp["original_name"]     = task.get("original_name", "transcription")
    elif task.get("status") == "error":
        resp["error"] = task.get("error", "Unknown error")

    return jsonify(resp)


@app.route("/api/tasks/<tid>/cancel", methods=["POST"])
def cancel_task(tid: str):
    with lock:
        if tid in tasks:
            tasks[tid]["cancelled"] = True
    return jsonify({"ok": True})


@app.route("/api/audio/<tid>")
def download_audio(tid: str):
    with lock:
        task = dict(tasks.get(tid, {}))

    if not task or task.get("status") != "done":
        return jsonify({"error": "Not ready"}), 404

    audio_path = task.get("audio_path", "")
    if not audio_path or not os.path.exists(audio_path):
        return jsonify({"error": "File not found"}), 404

    return send_file(
        audio_path, mimetype="audio/mpeg",
        as_attachment=True,
        download_name=f"{task.get('original_name', 'audio')}_en.mp3",
    )


# ── Avatar routes ─────────────────────────────────────────────────────────────

@app.route("/api/avatars", methods=["GET"])
def list_avatars():
    avatars = []
    for d in AVATARS_DIR.iterdir():
        if d.is_dir() and (d / "avatar.json").exists():
            av = _load_avatar(d.name)
            if av:
                # Don't expose internal file paths
                safe = {k: av[k] for k in ("id","name","status","createdAt","updatedAt")
                        if k in av}
                safe["has_photo"] = (d / "photo.jpg").exists()
                if av.get("error"): safe["error"] = av["error"]
                avatars.append(safe)
    avatars.sort(key=lambda x: x.get("createdAt",""), reverse=True)
    return jsonify(avatars)


@app.route("/api/avatars", methods=["POST"])
def create_avatar():
    name = request.form.get("name", "").strip()
    if not name:
        return jsonify({"error": "Nombre requerido"}), 400

    videos = request.files.getlist("videos")
    if not videos or len(videos) == 0:
        return jsonify({"error": "Se requiere al menos un video"}), 400

    aid = str(uuid.uuid4())
    av_dir = _avatar_dir(aid)
    av_dir.mkdir(parents=True, exist_ok=True)

    # Save photo (optional)
    photo_f = request.files.get("photo")
    if photo_f and photo_f.filename:
        photo_f.save(str(av_dir / "photo.jpg"))

    # Save videos
    saved_videos = []
    for i, vf in enumerate(videos[:3]):  # max 3
        if vf and vf.filename:
            ext = Path(vf.filename).suffix or ".mp4"
            vpath = str(av_dir / f"video{i}{ext}")
            vf.save(vpath)
            saved_videos.append(vpath)

    now = _now()
    av = {
        "id":        aid,
        "name":      name,
        "status":    "pending",
        "videos":    saved_videos,
        "createdAt": now,
        "updatedAt": now,
    }
    _save_avatar(av)
    return jsonify({"id": aid, "name": name, "status": "pending"}), 201


@app.route("/api/avatars/<aid>", methods=["DELETE"])
def delete_avatar(aid: str):
    av_dir = _avatar_dir(aid)
    if av_dir.exists():
        shutil.rmtree(av_dir)
    return jsonify({"ok": True})


@app.route("/api/avatars/<aid>/photo")
def avatar_photo(aid: str):
    photo = _avatar_dir(aid) / "photo.jpg"
    if not photo.exists():
        return jsonify({"error": "No photo"}), 404
    return send_file(str(photo), mimetype="image/jpeg")


@app.route("/api/avatars/<aid>/train", methods=["POST"])
def train_avatar(aid: str):
    av = _load_avatar(aid)
    if not av:
        return jsonify({"error": "Avatar no encontrado"}), 404

    # Check VC available
    if not _vc_available():
        return jsonify({"error": "chatterbox-tts no instalado"}), 400

    tid = str(uuid.uuid4())
    # Rough estimate: 30 s audio + model load
    estimated = 90 if not _vc_model else 45

    with lock:
        tasks[tid] = {"status": "training", "progress": "Iniciando…", "cancelled": False}

    av["status"] = "training"
    av["updatedAt"] = _now()
    _save_avatar(av)

    threading.Thread(
        target=run_avatar_training,
        args=(tid, aid),
        daemon=True,
    ).start()

    return jsonify({"task_id": tid, "estimated": estimated})


@app.route("/api/avatars/<aid>", methods=["GET"])
def get_avatar(aid: str):
    av = _load_avatar(aid)
    if not av:
        return jsonify({"error": "No encontrado"}), 404
    safe = {k: av[k] for k in ("id","name","status","createdAt","updatedAt") if k in av}
    safe["has_photo"] = (_avatar_dir(aid) / "photo.jpg").exists()
    if av.get("error"): safe["error"] = av["error"]
    return jsonify(safe)


@app.route("/api/avatars/<aid>", methods=["PUT"])
def update_avatar(aid: str):
    av = _load_avatar(aid)
    if not av:
        return jsonify({"error": "No encontrado"}), 404

    av_dir = _avatar_dir(aid)

    name = request.form.get("name", "").strip()
    if name:
        av["name"] = name

    new_photo = request.files.get("photo")
    if new_photo and new_photo.filename:
        new_photo.save(str(av_dir / "photo.jpg"))

    new_videos = request.files.getlist("videos")
    added = []
    start_idx = len(av.get("videos", []))
    for i, vf in enumerate(new_videos):
        if start_idx + i >= 3:
            break
        if vf and vf.filename:
            ext = Path(vf.filename).suffix or ".mp4"
            vpath = str(av_dir / f"video{start_idx + i}{ext}")
            vf.save(vpath)
            added.append(vpath)

    if added:
        av["videos"] = av.get("videos", []) + added
        av["status"] = "pending"

    av["updatedAt"] = _now()
    _save_avatar(av)

    safe = {k: av[k] for k in ("id","name","status","createdAt","updatedAt") if k in av}
    safe["has_photo"] = (av_dir / "photo.jpg").exists()
    if av.get("error"): safe["error"] = av["error"]
    return jsonify(safe)


@app.route("/logo.png")
def serve_logo():
    logo_path = _APP_DIR / "logo.png"
    if logo_path.exists():
        return send_file(str(logo_path), mimetype="image/png")
    return "", 404


if __name__ == "__main__":
    import webbrowser, time

    if getattr(sys, "frozen", False):
        # Packaged exe: Flask in background thread, tray icon on main thread
        _flask_thread = threading.Thread(
            target=lambda: app.run(debug=False, host="127.0.0.1", port=5000, use_reloader=False),
            daemon=True,
        )
        _flask_thread.start()
        time.sleep(1.5)
        webbrowser.open("http://localhost:5000")

        try:
            import pystray
            from PIL import Image as _PILImage

            _logo = _APP_DIR / "logo.png"
            _tray_img = _PILImage.open(str(_logo)) if _logo.exists() \
                        else _PILImage.new("RGBA", (64, 64), (30, 215, 96, 255))

            def _tray_open(icon, item):
                webbrowser.open("http://localhost:5000")

            def _tray_quit(icon, item):
                icon.stop()
                os._exit(0)

            pystray.Icon(
                "Transcriber", _tray_img, "Transcriber",
                pystray.Menu(
                    pystray.MenuItem("Abrir Transcriber", _tray_open, default=True),
                    pystray.MenuItem("Salir", _tray_quit),
                ),
            ).run()
        except ImportError:
            _flask_thread.join()
    else:
        print("Transcriber running → http://localhost:5000")
        app.run(debug=False, host="0.0.0.0", port=5000)
