# Transcriber — Technical Reference

## Overview

Desktop web app (Flask + Vanilla JS) for transcribing videos/audio using OpenAI Whisper, translating subtitles with Groq's LLM API, and synthesizing dubbed audio with Edge TTS or ChatterboxTTS (voice cloning). It runs locally at `http://localhost:5000`.

## Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, Flask |
| Transcription | OpenAI Whisper (local models: tiny/base/small/medium/large) |
| Translation | Groq API (llama-3.3-70b-versatile with fallback chain) |
| TTS — preset voices | Microsoft Edge TTS via `edge-tts` |
| TTS — voice cloning | ChatterboxTTS (optional, `pip install chatterbox-tts`) |
| Audio processing | pydub + ffmpeg |
| Frontend | Single-page HTML (`templates/index.html`) — no frameworks |
| Fonts | DM Sans (Google Fonts) |

## File Structure

```
T&T/
├── app.py                  # Flask backend — all routes and processing logic
├── templates/
│   └── index.html          # Entire frontend (CSS + HTML + JS, ~3100 lines)
├── settings.json           # User settings (groq_api_key, projects_dir, use_voice_clone)
├── projects/               # One subfolder per project (UUID)
│   └── <uuid>/
│       ├── project.json    # Project metadata and SRT content
│       ├── video.<ext>     # Original uploaded video/audio
│       ├── subtitles_es.srt
│       ├── subtitles_<lang>.srt
│       ├── audio_<lang>.mp3
│       └── reference_voice.wav  # Extracted reference audio (5s) for cloning
├── avatars/                # One subfolder per avatar (UUID)
│   └── <uuid>/
│       ├── avatar.json     # Avatar metadata (name, status, video paths)
│       ├── video0.mp4 …    # Up to 3 reference videos
│       ├── photo.jpg       # Optional profile photo
│       ├── ref.wav         # Merged reference audio (≤5s)
│       └── conds.pt        # Pre-computed ChatterboxTTS voice conditionals
├── exports/                # Export output folder
├── requirements.txt
└── reiniciar.bat           # Quick restart script
```

## Backend Architecture (`app.py`)

### Constants & Config
- `BASE_DIR`: Working directory (next to script in dev; `%APPDATA%/Transcriber` in packaged exe)
- `SPEED_FACTORS`: Per-model time estimates for progress bars
- `LANG_VOICES`: Default Edge TTS voice per target language
- `LANG_NAMES`: Human-readable language names
- `VALID_MODELS`: Set of accepted Whisper model names

### Threading Model
All heavy processing runs in daemon threads. Task state is tracked in `tasks: dict` protected by a `threading.Lock()`. The frontend polls `/api/status/<tid>` every 2s.

```
Task states: uploaded → loading → transcribing → done / error / cancelled
             translating → done / error
             synthesizing → done / error
             training → done / error
```

### Key Functions
| Function | Purpose |
|---|---|
| `run_transcription()` | Whisper transcribe → SRT → save to project |
| `run_translation()` | Groq LLM → translated SRT with duration-aware prompts |
| `run_synthesis()` | Edge TTS or ChatterboxTTS → MP3 overlay on timeline |
| `run_avatar_training()` | Extract audio from videos → compute voice embeddings → save `conds.pt` |
| `_speedup(seg, factor)` | ffmpeg `atempo` filter for pitch-preserving speed-up |
| `_extract_reference_wav()` | Extract first 5s of video audio for voice cloning |

### API Routes

| Method | Path | Description |
|---|---|---|
| GET | `/` | Serve `index.html` |
| GET/PUT | `/api/settings` | Load/save app settings |
| POST | `/api/clear` | Delete all projects and exports |
| GET | `/api/projects` | List all projects |
| POST | `/api/projects` | Create new project |
| GET/PUT/DELETE | `/api/projects/<pid>` | Project CRUD |
| POST | `/api/upload` | Upload video/audio file |
| POST | `/api/transcribe` | Start Whisper transcription |
| POST | `/api/translate` | Start Groq translation |
| POST | `/api/synthesize` | Start TTS synthesis |
| GET | `/api/status/<tid>` | Poll task status |
| POST | `/api/tasks/<tid>/cancel` | Cancel running task |
| GET | `/api/projects/<pid>/audio/<lang>` | Stream generated audio |
| GET | `/api/projects/<pid>/video` | Stream original video |
| POST | `/api/projects/<pid>/export` | Export subtitles + merged video |
| GET | `/api/projects/<pid>/export-tyt` | Download `.tyt` bundle (ZIP) |
| POST | `/api/import-tyt` | Import `.tyt` bundle |
| GET | `/api/languages` | List supported language codes |
| GET | `/api/avatars` | List avatars |
| POST | `/api/avatars` | Create avatar (multipart: name, photo, videos) |
| DELETE | `/api/avatars/<aid>` | Delete avatar |
| GET | `/api/avatars/<aid>` | Get avatar info |
| GET | `/api/avatars/<aid>/photo` | Serve avatar photo |
| POST | `/api/avatars/<aid>/train` | Start voice training |

### Translation System
- Uses Groq API with `llama-3.3-70b-versatile` (fallback chain if rate-limited)
- Duration-aware: each subtitle gets a character budget based on `secs × 16 chars/sec`
- Outputs JSON array `[{id, out}]`, parsed with salvage logic for partial responses
- Handles proper nouns, register, and language-specific phonetic adaptation

### Voice Cloning (ChatterboxTTS)
- Optional dependency — app works without it
- Speaker encoder is limited to ≤5s audio to prevent `batch-dim > 1` errors in `generate()`
- `prepare_conditionals()` called once per session, results reused for all segments
- Sequential generation only (not thread-safe)

## Frontend Architecture (`templates/index.html`)

### Views (single-page)
Each view is a `.view` div, toggled with `showView(id)`:

| ID | Description |
|---|---|
| `home-view` | Project grid + avatar grid (tabbed) |
| `settings-view` | Groq API key + danger zone |
| `upload-view` | File upload + language/model/vocabulary settings |
| `upload-progress-view` | Upload progress bar |
| `processing-view` | Transcription progress (% + countdown) |
| `error-view` | Error display |
| `editor-view` | Full editor: subtitle list, video, toolbar |

### Editor State (JS globals)
```js
currentProjectId  // active project UUID
subsES            // array of {index, startTs, endTs, start, end, text} for ES
langSubs          // { "en": [...], "fr": [...] } — translated SRTs
langAudio         // { "en": Audio, "fr": Audio } — preloaded audio elements
activeLang        // currently displayed language tab
editorReady       // boolean — prevents saves before project is loaded
```

### Batch Operations
- `batchOps`: map of `lang → {type, taskId, status, progress, error}`
- `batchSynthQ`: queue for sequential synth jobs
- Polling via `_pollBatchOps()` every 2s when tasks are active
- Notification chips shown when modal is closed and jobs are running

### Key Design Decisions
- **No frameworks**: intentional — single-file deployment, no build step
- **SRT as source of truth**: subtitles stored as SRT text in `project.json`; parsed on load
- **Backward compat**: old projects with `srtEN`/`audioPath` keys are migrated on load
- **Voice-clone cap**: 5s reference audio cap prevents ChatterboxTTS shape mismatch errors

## Data Format — project.json

```json
{
  "id": "uuid",
  "name": "My Video",
  "originalName": "my_video",
  "srtES": "1\n00:00:01,000 --> 00:00:03,000\nTexto...",
  "detectedLanguage": "es",
  "langs": {
    "en": {
      "srt": "1\n00:00:01,000 --> ...\nText...",
      "audioPath": "/absolute/path/to/audio_en.mp3"
    }
  },
  "createdAt": "2026-05-22T10:00:00",
  "updatedAt": "2026-05-22T12:00:00"
}
```

## Running the App

```bash
pip install -r requirements.txt
python app.py
# → http://localhost:5000
```

Or use `reiniciar.bat` on Windows.

## Requirements
- Python 3.11+
- ffmpeg in PATH (for audio extraction, speed-up, video muxing)
- Groq API key for translation (optional — transcription works without it)
- `chatterbox-tts` for voice cloning (optional)
