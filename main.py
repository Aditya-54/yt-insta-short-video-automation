"""
AI Shorts Engine — FastAPI Application

Single entry point: uvicorn main:app --reload --host 0.0.0.0 --port 8000

Routes:
- GET  /              → Dashboard
- GET  /api/state     → System state (agent statuses, timers)
- GET  /api/videos    → Recent videos list
- GET  /api/logs      → Agent logs (paginated)
- GET  /api/analytics → Analytics data
- GET  /api/settings  → Current generation settings
- GET  /api/scheduler → Scheduler job info
- GET  /api/events    → SSE stream for real-time updates
- POST /api/generate  → Trigger pipeline (clip or ai mode)
- POST /api/instruction → Process one-time instruction
- POST /api/settings  → Update a setting
- GET  /download/{filename} → Download generated video
"""
import os
import sys
import json
import asyncio
import logging
from datetime import datetime
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

sys.path.insert(0, os.path.dirname(__file__))

from config import get_settings, ensure_dirs, BASE_DIR
from database import init_db, get_recent_videos, get_recent_logs, get_all_settings, set_setting, get_all_analytics_recent
from orchestrator.engine import MasterOrchestrator
from orchestrator.scheduler import start_scheduler, stop_scheduler, get_scheduler_jobs
from orchestrator.mode_router import detect_mode, validate_clip_input, validate_ai_input

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("main")

orchestrator = MasterOrchestrator()


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    await init_db()
    start_scheduler(orchestrator)
    logger.info("AI Shorts Engine started")
    yield
    stop_scheduler()
    logger.info("AI Shorts Engine stopped")


app = FastAPI(
    title="AI Shorts Engine",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "dashboard" / "static")), name="static")
app.mount("/landing-static", StaticFiles(directory=str(BASE_DIR / "landing" / "static")), name="landing-static")
templates = Jinja2Templates(directory=str(BASE_DIR / "dashboard" / "templates"))
landing_dir = BASE_DIR / "landing"


# --- Pydantic Models ---

class GenerateRequest(BaseModel):
    input: str
    mode: Optional[str] = None
    title: Optional[str] = ""
    niche: Optional[str] = ""
    background_template: Optional[str] = ""
    caption_style: Optional[str] = ""
    duration_seconds: Optional[int] = 60
    add_captions: Optional[bool] = True


class InstructionRequest(BaseModel):
    action: str
    value: Optional[str] = ""


class SettingUpdate(BaseModel):
    key: str
    value: str


# --- Dashboard ---

@app.get("/", response_class=HTMLResponse)
async def landing_page():
    return FileResponse(str(landing_dir / "landing.html"), media_type="text/html")


@app.get("/about", response_class=HTMLResponse)
async def about_page():
    return FileResponse(str(landing_dir / "docs.html"), media_type="text/html")


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


# --- API Routes ---

@app.get("/api/state")
async def get_state():
    state = orchestrator.get_system_state()
    state["scheduler_jobs"] = get_scheduler_jobs()
    return state


@app.get("/api/videos")
async def list_videos(limit: int = 50):
    videos = await get_recent_videos(limit)
    return {"videos": videos}


@app.get("/api/logs")
async def list_logs(limit: int = 200):
    logs = await get_recent_logs(limit)
    return {"logs": logs}


@app.get("/api/analytics")
async def list_analytics(hours: int = 48):
    data = await get_all_analytics_recent(hours)
    return {"analytics": data}


@app.get("/api/settings")
async def list_settings():
    settings = await get_all_settings()
    return {"settings": settings}


@app.get("/api/scheduler")
async def scheduler_info():
    return {"jobs": get_scheduler_jobs()}


@app.get("/api/queue")
async def get_queue():
    """Return current queue items (queued + processing only)."""
    state = orchestrator.get_system_state()
    return {"queue": state.get("queue", [])}


@app.post("/api/generate")
async def generate(req: GenerateRequest, background_tasks: BackgroundTasks):
    mode = req.mode or detect_mode(req.input)

    if mode == "clip":
        validation = validate_clip_input(req.input)
        if not validation["valid"]:
            raise HTTPException(status_code=400, detail=validation["error"])

        result = orchestrator.add_user_to_queue(
            mode="clip",
            source_url=validation["url"],
            title=req.title or "Clip from URL",
        )
    elif mode == "ai":
        validation = validate_ai_input(req.input)
        if not validation["valid"]:
            raise HTTPException(status_code=400, detail=validation["error"])

        result = orchestrator.add_user_to_queue(
            mode="ai",
            topic=validation["topic"],
            niche=req.niche or "",
            title=req.title or "",
            background_template=req.background_template or "",
            duration_seconds=req.duration_seconds or 60,
            add_captions=req.add_captions if req.add_captions is not None else True,
        )
    else:
        raise HTTPException(status_code=400, detail=f"Invalid mode: {mode}")

    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message", "Queue error"))
    if result.get("status") == "queued":
        background_tasks.add_task(orchestrator.fill_and_process_queue)
    return result


@app.post("/api/instruction")
async def process_instruction(req: InstructionRequest):
    result = orchestrator.process_instruction({"action": req.action, "value": req.value})
    return result


@app.post("/api/settings")
async def update_setting(req: SettingUpdate):
    await set_setting(req.key, req.value)
    return {"status": "ok", "key": req.key, "value": req.value}


@app.get("/download/{filename}")
async def download_video(filename: str):
    settings = get_settings()
    path = os.path.join(settings.output_dir, filename)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, media_type="video/mp4", filename=filename)


@app.get("/api/backgrounds")
async def list_backgrounds():
    """List available background video templates for preview."""
    settings = get_settings()
    bg_dir = settings.background_videos_dir
    backgrounds = []
    skip = {"follow for more.mp4", "follow_for_more.mp4"}
    if os.path.isdir(bg_dir):
        for f in sorted(os.listdir(bg_dir)):
            if f.lower().endswith((".mp4", ".webm", ".mkv")) and f.lower() not in skip:
                name = os.path.splitext(f)[0].replace("_", " ").title()
                vid_id = os.path.splitext(f)[0].lower().replace(" ", "_")
                backgrounds.append({"id": vid_id, "name": name, "filename": f})
    return {"backgrounds": backgrounds}


@app.get("/api/backgrounds/{filename}")
async def serve_background(filename: str):
    """Serve a background video file for preview."""
    settings = get_settings()
    path = os.path.join(settings.background_videos_dir, filename)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Background not found")
    return FileResponse(path, media_type="video/mp4")


@app.get("/api/events")
async def event_stream():
    """SSE endpoint for real-time dashboard updates."""
    async def generate():
        while True:
            state = orchestrator.get_system_state()
            data = json.dumps({
                "type": "state",
                "data": state,
                "timestamp": datetime.now().isoformat(),
            }, default=str)
            yield f"data: {data}\n\n"
            await asyncio.sleep(3)

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "uptime": (datetime.now() - orchestrator.system_start_time).total_seconds(),
        "is_paused": orchestrator.is_paused,
    }


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=settings.debug)
