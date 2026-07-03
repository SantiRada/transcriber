# Vela Studio — Technical Reference

## Overview

Desktop web app (Flask + Vanilla JS) for transcribing videos/audio using OpenAI Whisper, translating subtitles with Groq's LLM API, removing/isolating vocals with Demucs, and synthesizing dubbed audio with Edge TTS or ChatterboxTTS (voice cloning). It runs locally at `http://localhost:5000`.

## Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, Flask |
| Transcription | OpenAI Whisper (local models: tiny/base/small/medium/large) |
| Translation | Groq API (llama-3.3-70b-versatile with fallback chain) |
| Vocal removal | Demucs (local, two-stems separation) |
| TTS — preset voices | Microsoft Edge TTS via `edge-tts` |
| TTS — voice cloning | ChatterboxTTS (optional, `pip install chatterbox-tts`) |
| Audio/video processing | pydub + ffmpeg |
| Frontend | Single-page HTML (`templates/index.html`) — no frameworks |
| Fonts | Readex Pro (Google Fonts) |

## File Structure

```
transcriber/
├── app.py                  # Flask backend — all routes and processing logic
├── templates/
│   └── index.html          # Entire frontend (CSS + HTML + JS)
├── images/                 # Source logo asset (gitignored — duplicate of logo.png)
├── logo.png / logo.ico     # App icon, served at /logo.png, used by the installer
├── installer.iss           # Inno Setup script (Windows installer)
├── compilar.bat            # PyInstaller build script → dist/VelaStudio/
├── reiniciar.bat           # Quick dev restart script
├── requirements.txt
└── settings.json           # User settings — gitignored, auto-created on first run
```

User data lives outside the repo at runtime — next to `app.py` in dev mode, or at
`%APPDATA%\Transcriber` in the packaged exe (path kept for backward compatibility
with existing installs, deliberately not renamed to match the "Vela Studio" brand):

```
%APPDATA%\Transcriber\   (or ./ in dev)
├── projects/               # One subfolder per project (UUID)
│   └── <uuid>/
│       ├── project.json    # Project metadata, SRT content, deleted/trash flag
│       ├── video.<ext>     # Original uploaded video/audio
│       ├── thumb.jpg       # Cached video-frame thumbnail for the project card
│       ├── subtitles_es.srt
│       ├── subtitles_<lang>.srt
│       ├── audio_<lang>.mp3
│       ├── instrumental.<ext>   # Vocal-removed track (Demucs output), if requested
│       └── reference_voice.wav  # Extracted reference audio (5s) for voice cloning
├── avatars/                # One subfolder per avatar (UUID)
│   └── <uuid>/
│       ├── avatar.json     # Avatar metadata (name, status, deleted/trash flag)
│       ├── video0.mp4 …    # Up to 3 reference videos
│       ├── photo.jpg       # Optional profile photo
│       ├── ref.wav         # Merged reference audio (≤5s)
│       └── conds.pt        # Pre-computed ChatterboxTTS voice conditionals
├── exports/                # Export output folder (video/audio/subtitle exports)
└── settings.json           # groq_api_key, projects_dir, use_voice_clone
```

## Backend Architecture (`app.py`)

### Constants & Config
- `BASE_DIR`: Working directory (next to script in dev; `%APPDATA%/Transcriber` in packaged exe)
- `SPEED_FACTORS`: Per-model time estimates for progress bars
- `LANG_VOICES`: Default Edge TTS voice per target language
- `LANG_NAMES`: Human-readable language names
- `VALID_MODELS`: Set of accepted Whisper model names

### Threading Model
All heavy processing runs in daemon threads. Task state is tracked in `tasks: dict` protected by a `threading.Lock()`. The frontend polls `/api/status/<tid>` every 2s, which also reports `progress_pct` for tasks that report incremental progress (transcription, avatar training).

```
Task states: uploaded → loading → transcribing → done / error / cancelled
             translating → done / error
             synthesizing → done / error
             training → done / error
```

Expensive one-time checks (e.g. detecting whether `chatterbox-tts` is installed,
which pulls in `torch`/`transformers` and can take 1-2 minutes on first import) are
run in a background thread and cached (`_vc_status_cache` / `_vc_status_bg()`),
never synchronously inside a request handler — this was the root cause of a bug
where the whole UI appeared to hang on first launch.

### Key Functions
| Function | Purpose |
|---|---|
| `run_transcription()` | Whisper transcribe → SRT → save to project |
| `run_translation()` | Groq LLM → translated SRT with duration-aware prompts |
| `run_synthesis()` | Edge TTS or ChatterboxTTS → MP3 overlay on timeline |
| `run_avatar_training()` | Extract audio from videos → compute voice embeddings → save `conds.pt` |
| `run_video_export()` | Burn styled ASS subtitles + mix dub/original audio → MP4/MKV/AVI |
| `_build_ass()` | Build an ASS subtitle file from `subtitleStyle` + SRT (position, alignment, box) |
| `_speedup(seg, factor)` | ffmpeg `atempo` filter for pitch-preserving speed-up |
| `_extract_reference_wav()` | Extract first 5s of video audio for voice cloning |

### API Routes

| Method | Path | Description |
|---|---|---|
| GET | `/` | Serve `index.html` |
| GET/PUT | `/api/settings` | Load/save app settings |
| POST | `/api/clear` | Delete all projects and exports |
| GET | `/api/projects` | List active (non-deleted) projects |
| GET | `/api/projects/trash` | List soft-deleted projects |
| POST | `/api/projects` | Create new project |
| GET/PUT/DELETE | `/api/projects/<pid>` | Project CRUD (`DELETE` soft-deletes) |
| POST | `/api/projects/<pid>/restore` | Restore a soft-deleted project |
| DELETE | `/api/projects/<pid>/permanent` | Permanently delete a project + its files |
| POST | `/api/upload` | Upload video/audio file |
| POST | `/api/transcribe` | Start Whisper transcription |
| POST | `/api/translate` | Start Groq translation |
| POST | `/api/synthesize` | Start TTS synthesis |
| POST | `/api/projects/<pid>/remove-vocals` | Start Demucs vocal removal |
| GET | `/api/status/<tid>` | Poll task status / progress |
| POST | `/api/tasks/<tid>/cancel` | Cancel running task |
| GET | `/api/projects/<pid>/audio/<lang>` | Stream generated audio |
| GET | `/api/projects/<pid>/video` | Stream original video |
| GET | `/api/projects/<pid>/thumbnail` | Cached video-frame thumbnail (JPEG) |
| POST | `/api/projects/<pid>/export-video` | Start full video export (subs burned in, container choice) |
| GET | `/api/export-video/<tid>/download` | Download a finished video export |
| POST | `/api/projects/<pid>/export-audio` | Synchronous audio-only export (dub, optionally mixed with instrumental) |
| POST | `/api/projects/<pid>/export-subtitle` | Synchronous subtitle-only export (SRT or VTT) |
| GET | `/api/projects/<pid>/export-tyt` | Download `.tyt` bundle (ZIP) |
| POST | `/api/import-tyt` | Import `.tyt` bundle |
| GET | `/api/languages` | List supported language codes |
| GET | `/api/avatars` | List active (non-deleted) avatars |
| GET | `/api/avatars/trash` | List soft-deleted avatars |
| POST | `/api/avatars` | Create avatar (multipart: name, photo, videos) |
| GET/PUT/DELETE | `/api/avatars/<aid>` | Avatar CRUD (`DELETE` soft-deletes) |
| POST | `/api/avatars/<aid>/restore` | Restore a soft-deleted avatar |
| DELETE | `/api/avatars/<aid>/permanent` | Permanently delete an avatar + its files |
| GET | `/api/avatars/<aid>/photo` | Serve avatar photo |
| POST | `/api/avatars/<aid>/train` | Start voice training (reports `progress_pct`) |

### Translation System
- Uses Groq API with `llama-3.3-70b-versatile` (fallback chain if rate-limited)
- Duration-aware: each subtitle gets a character budget based on `secs × 16 chars/sec`
- Outputs JSON array `[{id, out}]`, parsed with salvage logic for partial responses
- Handles proper nouns, register, and language-specific phonetic adaptation
- The video's own detected source language is excluded from the translate/dub target list

### Vocal Removal (Demucs)
- Local, free, two-stems separation (vocals vs. instrumental) — no API/network required
- Used both to produce a "no-voice" dub track and to optionally mix the original
  instrumental back under a dubbed voice on export

### Voice Cloning (ChatterboxTTS)
- Optional dependency — app works without it; availability is probed once in a
  background thread and cached (see Threading Model above)
- Speaker encoder is limited to ≤5s audio to prevent `batch-dim > 1` errors in `generate()`
- `prepare_conditionals()` called once per session, results reused for all segments
- Sequential generation only (not thread-safe)

### Video Export
- Subtitles are burned in via a generated ASS file (`_build_ass()`), honoring the
  editor's subtitle-design panel: color/opacity, font, size, box width, and 9-point
  position (which also drives text alignment and the ASS `\pos()` anchor/`\an`).
- `BorderStyle=3` (opaque box) requires a positive `Outline` value or the box
  renders invisible.
- Output container is selectable (MP4/MKV/AVI); audio codec is switched to
  `libmp3lame` for AVI since AAC isn't broadly compatible with that container.
- The save-location picker (`showSaveFilePicker()`) is requested synchronously on
  click, before any async export work — the File System Access API requires
  "transient activation" and silently fails if called after a long delay.

## Frontend Architecture (`templates/index.html`)

### Views (single-page)
Each view is a `.view` div, toggled with `showView(id)`:

| ID | Description |
|---|---|
| `home-view` | Project grid + avatar grid (tabbed, each with its own Papelera/trash tab) |
| `settings-view` | Groq API key + danger zone |
| `upload-view` | File upload + language/model/vocabulary settings |
| `upload-progress-view` | Upload progress bar |
| `processing-view` | Transcription progress (% + countdown) |
| `error-view` | Error display |
| `editor-view` | Full editor: subtitle list, custom video player, subtitle design panel, toolbar |

### Editor State (JS globals)
```js
currentProjectId  // active project UUID
currentProjectData // full project record fetched from GET /api/projects/<pid>
subsES            // array of {index, startTs, endTs, start, end, text} for ES
langSubs          // { "en": [...], "fr": [...] } — translated SRTs
langAudio         // { "en": Audio, "fr": Audio } — preloaded audio elements
activeLang        // currently displayed language tab
editorReady       // boolean — prevents saves before project is loaded
subtitleStyle     // { color, bg, textOpacity, bgOpacity, fontSize, fontFamily, width, posX, posY }
```

### Batch Operations
- `batchOps`: map of `lang → {type, taskId, status, progress, error}`
- `batchSynthQ`: queue for sequential synth jobs
- Polling via `_pollBatchOps()` every 2s when tasks are active
- Notification chips shown when modal is closed and jobs are running
- The batch modal also exposes a "Generar audio sin voz" (vocal removal) toggle

### Subtitle Design Panel & Overlay
- Position is chosen from a 9-point grid (numpad layout) plus numeric X/Y inputs;
  color/background use a custom HSV picker.
- The live preview overlay (`.sub-overlay`) is pinned at `left:0;top:0` and
  positioned purely via `transform: translate(...)`, not `left`/`top` — absolutely
  positioned `width:auto` elements compute their shrink-to-fit width from the
  available space to the containing-block edge, so encoding position via `left`
  made the same box render at different widths depending on where it sat. All 9
  positions must stay visually consistent regardless of overlay width.
- Horizontal position also drives text alignment (`text-align: left/center/right`),
  mirrored server-side in `_build_ass()`'s `\an` alignment code.

### Custom Video Player
- Native browser video with custom controls overlay (play/pause, seek bar, volume).
- The seek bar and volume slider are styled via a `linear-gradient` background
  recomputed on every `input`/`timeupdate` event to color the "played" portion —
  native `<input type="range">` has no unprefixed way to do this.
- Clicking the video itself, not just the play button, toggles play/pause; the
  spacebar does too while the player has focus (unless focus is on a nested
  button/input, where Space keeps its native meaning).

### Key Design Decisions
- **No frameworks**: intentional — single-file deployment, no build step
- **SRT as source of truth**: subtitles stored as SRT text in `project.json`; parsed on load
- **Backward compat**: old projects with `srtEN`/`audioPath` keys are migrated on load
- **Voice-clone cap**: 5s reference audio cap prevents ChatterboxTTS shape mismatch errors
- **Soft delete**: projects/avatars are never immediately destroyed by the UI's
  delete button — they're flagged `deleted`/`deletedAt` and moved to a Papelera
  (trash) tab, with separate restore/permanent-delete actions
- **`init()` runs its fetches in parallel, never gated on `/api/settings`**: that
  endpoint used to synchronously probe for `chatterbox-tts` (a 1-2 minute import
  on first call), which made projects/avatars appear not to load until the user
  navigated away and back — fixed on both ends (see Threading Model above)

## Data Format — project.json

```json
{
  "id": "uuid",
  "name": "My Video",
  "originalName": "my_video",
  "srtES": "1\n00:00:01,000 --> 00:00:03,000\nTexto...",
  "detectedLanguage": "es",
  "deleted": false,
  "deletedAt": null,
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

## Building the Windows Installer

```bash
compilar.bat        # PyInstaller build → dist\VelaStudio\VelaStudio.exe
# then compile installer.iss with Inno Setup → VelaStudio_Installer.exe
```

## Requirements
- Python 3.11+
- ffmpeg in PATH (for audio extraction, speed-up, video muxing)
- Groq API key for translation (optional — transcription works without it)
- `demucs` for vocal removal (in `requirements.txt`, no API key needed)
- `chatterbox-tts` for voice cloning (optional, commented out in `requirements.txt` by default)
