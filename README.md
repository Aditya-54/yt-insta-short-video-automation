# AI Shorts Engine

A production-ready system for generating and publishing short-form video content. The engine supports two workflows: turning long-form YouTube videos into vertical clips with AI-selected hooks and captions, and generating full shorts from a topic using script generation, text-to-speech, and background templates. Content can be queued, scheduled, and uploaded to YouTube via a FastAPI dashboard.

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the Application](#running-the-application)
- [API Reference](#api-reference)
- [Project Structure](#project-structure)
- [Environment Variables](#environment-variables)

---

## Features

- **Clip pipeline**: Supply a YouTube URL; the engine downloads the video, transcribes with Whisper, uses an LLM to select a high-impact segment, crops to 9:16, burns captions, and optionally uploads to YouTube.
- **AI pipeline**: Supply a topic; the engine generates a script (with hook), fits it to a target duration, synthesizes voice (Edge TTS), renders captions, composites over a background template, adds an outro, and optionally uploads.
- **Queue and scheduler**: User submissions and research-sourced topics go into a priority queue. A scheduler fills the queue (ResearchAgent), processes items (clip or AI pipeline), runs a periodic shuffle of niches/hooks/captions/backgrounds, and a 24-hour strategy update (analytics + strategy agent).
- **Dashboard**: Web UI for triggering generation (clip or AI), viewing state, logs, analytics, and downloads. Real-time updates via Server-Sent Events.
- **YouTube integration**: OAuth-based upload and optional analytics fetching for strategy tuning.

---

## Architecture

- **Entry point**: FastAPI app in `main.py`; static assets and templates under `dashboard/` and `landing/`.
- **Orchestrator**: `MasterOrchestrator` in `orchestrator/engine.py` routes requests to the correct pipeline, manages the video queue, runs the 4-hour shuffle and 24-hour strategy update, and processes one-time instructions (pause, resume, change niche, etc.).
- **Mode routing**: `orchestrator/mode_router.py` detects mode from input: YouTube URL implies clip mode; otherwise AI mode. Validates URL and topic length.
- **Pipelines**:
  - **Clip** (`pipelines/clip_pipeline.py`): Download, Whisper transcription, HookAgent segment selection, CaptionAgent, ComposerAgent (crop + captions), UploadAgent.
  - **AI** (`pipelines/ai_pipeline.py`): ScriptAgent, HookAgent, duration-fitting loop, VoiceAgent (TTS), CaptionAgent, BackgroundAgent, ComposerAgent (captions + outro overlay), UploadAgent.
- **Agents**: Script, Hook, Voice, Caption, Background, Composer, Upload, Analytics, Strategy, Research; each implements a small, testable step and logs via the database.
- **Data**: SQLite (WAL) via `database.py`; schema in `schema.sql`. Tables: `videos`, `analytics`, `agent_logs`, `strategy_memory`, `generation_settings`, `video_queue`.

---

## Prerequisites

- Python 3.10+
- FFmpeg on `PATH` (for video/audio processing and Whisper)
- Google Cloud project with YouTube Data API v3 and OAuth 2.0 credentials (for upload)
- API keys: Google Gemini (required), Groq (optional fallback for some LLM calls)

---

## Installation

1. Clone the repository and enter the project directory:

   ```bash
   cd ai_shorts_engine
   ```

2. Create a virtual environment and activate it:

   ```bash
   python -m venv venv
   # Windows
   venv\Scripts\activate
   # macOS/Linux
   source venv/bin/activate
   ```

3. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Ensure FFmpeg is installed and available in your PATH.

---

## Configuration

1. **Environment**: Copy the example env file and set variables (see [Environment Variables](#environment-variables)):

   ```bash
   cp .env.example .env
   ```

   Edit `.env` and set at least `GEMINI_API_KEY`. Set `GROQ_API_KEY` if you use Groq as a fallback. Do not commit `.env` or real API keys; they are gitignored.

2. **YouTube OAuth**: Place your OAuth 2.0 client secrets file in the `credentials/` directory as `client_secrets.json` (or `client_secret.json`). After the first upload flow, a refresh token will be stored at `credentials/youtube_token.json`. Do not commit these files; they are listed in `.gitignore`.

3. **Background videos**: For the AI pipeline, place background video templates in `background_videos/`. Optional “follow for more” outro clip: `follow for more.mp4` or `follow_for_more.mp4` in project root or `background_videos/`.

4. **Database**: On first run, the app creates `data/engine.db` and applies `schema.sql`. No manual migration step is required for a fresh install.

---

## Running the Application

From the project root with the virtual environment activated:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Or run the module:

```bash
python main.py
```

Then open:

- **Landing**: `http://localhost:8000/`
- **Dashboard**: `http://localhost:8000/dashboard`
- **Health**: `http://localhost:8000/health`

Production: run without `--reload` and bind to your desired host/port (e.g. via a process manager or container).

---

## API Reference

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Landing page (HTML). |
| GET | `/dashboard` | Dashboard UI. |
| GET | `/health` | Health check and uptime. |
| GET | `/api/state` | System state (agents, queue, timers). |
| GET | `/api/videos` | Recent videos (query: `limit`). |
| GET | `/api/logs` | Agent logs (query: `limit`). |
| GET | `/api/analytics` | Analytics (query: `hours`). |
| GET | `/api/settings` | Current generation settings. |
| GET | `/api/scheduler` | Scheduler job info. |
| GET | `/api/queue` | Current queue (queued + processing). |
| GET | `/api/events` | SSE stream for real-time state. |
| GET | `/api/backgrounds` | List background templates. |
| GET | `/api/backgrounds/{filename}` | Serve a background video file. |
| POST | `/api/generate` | Trigger pipeline (body: `input`, optional `mode`, `title`, `niche`, `background_template`, `caption_style`, `duration_seconds`, `add_captions`). Mode is auto-detected from `input` (URL vs topic) if omitted. |
| POST | `/api/instruction` | One-time instruction (body: `action`, `value`). Actions include `pause`, `resume`, `change_niche`, `force_topic`, `force_shuffle`, `force_strategy`, etc. |
| POST | `/api/settings` | Update a setting (body: `key`, `value`). |
| GET | `/download/{filename}` | Download a generated video from `output_dir`. |

---

## Project Structure

```
ai_shorts_engine/
  main.py                 # FastAPI app entry
  config.py               # Settings (pydantic-settings + .env)
  database.py             # SQLite async/sync layer
  schema.sql              # DB schema and default settings
  requirements.txt
  .env.example
  credentials/            # OAuth secrets and token (gitignored)
  data/                   # SQLite DB (gitignored)
  output/                 # Rendered videos (gitignored)
  background_videos/      # Background templates for AI pipeline
  agents/                 # Script, Hook, Voice, Caption, Background, Composer, Upload, Analytics, Strategy, Research
  orchestrator/           # Engine, scheduler, mode_router
  pipelines/              # clip_pipeline, ai_pipeline
  services/               # TTS, Whisper, Gemini, search, YouTube, video_utils, caption_renderer
  dashboard/              # Static and templates for dashboard
  landing/                # Landing and docs HTML/static
  utils/                  # YouTube upload helper
```

---

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `GEMINI_API_KEY` | Google Gemini API key | (required) |
| `GROQ_API_KEY` | Groq API key (fallback) | (optional) |
| `TTS_VOICE` | Edge TTS voice | `en-US-GuyNeural` |
| `TTS_RATE` | TTS speech rate | `+5%` |
| `TTS_VOLUME` | TTS volume | `+0%` |
| `TTS_PITCH` | TTS pitch | `+0Hz` |
| `WHISPER_MODEL` | Whisper model size | `base` |
| `HOST` | Server bind host | `0.0.0.0` |
| `PORT` | Server port | `8000` |
| `DEBUG` | Enable reload / debug | `true` |
| `SHUFFLE_INTERVAL_HOURS` | Shuffle interval (hours) | `4` |
| `STRATEGY_INTERVAL_HOURS` | Strategy update interval (hours) | `24` |
| `QUEUE_INTERVAL_MINUTES` | Queue process interval (minutes) | `10` |

Paths for output, background videos, database, and YouTube credentials are configurable in `config.py` and can be overridden via environment variables where supported by pydantic-settings.
