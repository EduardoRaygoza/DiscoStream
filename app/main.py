from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from contextlib import asynccontextmanager
import os

from app import db, scheduler

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize database and start polling scheduler
    scheduler.start_scheduler()
    yield
    # Shutdown
    scheduler.scheduler.shutdown()

app = FastAPI(title="Disco Stream", lifespan=lifespan)
templates = Jinja2Templates(directory="app/templates")

@app.get("/favicon.svg", include_in_schema=False)
async def favicon():
    return FileResponse("app/templates/favicon.svg", media_type="image/svg+xml")

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    streamers = db.get_all_streamers()
    for s in streamers:
        s["schedules"] = db.get_schedules_for_streamer(s["id"])
    
    oauth_token = db.get_setting("oauth_token") or ""
    return templates.TemplateResponse(
        request=request, 
        name="index.html", 
        context={
            "streamers": streamers,
            "oauth_token": oauth_token
        }
    )

@app.post("/streamers/add")
async def add_streamer(username: str = Form(...)):
    if not db.add_streamer(username):
        raise HTTPException(status_code=400, detail="Streamer already exists.")
    return RedirectResponse(url="/", status_code=303)

@app.post("/streamers/{streamer_id}/delete")
async def delete_streamer(streamer_id: int):
    db.delete_streamer(streamer_id)
    return RedirectResponse(url="/", status_code=303)

@app.post("/streamers/{streamer_id}/toggle-next")
async def toggle_next(streamer_id: int, state: bool = Form(...)):
    db.toggle_record_next(streamer_id, state)
    return RedirectResponse(url="/", status_code=303)

@app.post("/schedules/add")
async def add_schedule(
    streamer_id: int = Form(...),
    day_of_week: int = Form(...),
    start_time: str = Form(...),
    end_time: str = Form(...)
):
    db.add_schedule(streamer_id, day_of_week, start_time, end_time)
    return RedirectResponse(url="/", status_code=303)

@app.post("/schedules/{schedule_id}/delete")
async def delete_schedule(schedule_id: int):
    db.delete_schedule(schedule_id)
    return RedirectResponse(url="/", status_code=303)

@app.post("/settings/oauth")
async def save_oauth(oauth_token: str = Form(...)):
    db.set_setting("oauth_token", oauth_token.strip())
    return RedirectResponse(url="/", status_code=303)

def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "Unknown"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"

def format_size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024:
            return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024
    return f"{size:.1f} PB"

@app.get("/streamers/{streamer_id}/recordings")
async def streamer_recordings(streamer_id: int):
    streamers = db.get_all_streamers()
    if not any(s["id"] == streamer_id for s in streamers):
        raise HTTPException(status_code=404, detail="Streamer not found.")
    username = next(s["username"] for s in streamers if s["id"] == streamer_id)
    recordings = db.get_recordings_for_streamer(streamer_id)
    return [
        {
            "id": r["id"],
            "streamer": username,
            "title": r["title"],
            "recorded_at": r["recorded_at"],
            "duration_str": format_duration(r["duration_seconds"]),
            "size_str": format_size(r["file_size_bytes"] or 0),
        }
        for r in recordings
    ]

@app.post("/recordings/{recording_id}/delete")
async def delete_recording(recording_id: int):
    if not db.soft_delete_recording(recording_id):
        raise HTTPException(status_code=404, detail="Recording not found.")
    return {"status": "deleted", "id": recording_id}

@app.get("/recordings/{recording_id}/download")
async def download_recording(recording_id: int):
    recording = db.get_recording(recording_id)
    if not recording:
        raise HTTPException(status_code=404, detail="Recording not found.")

    records_root = os.path.realpath(os.getenv("RECORDINGS_DIR", "/recordings"))
    file_path = os.path.realpath(recording["file_path"])

    # Guard against path traversal outside the recordings root
    if os.path.commonpath([records_root, file_path]) != records_root or not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Recording file not found.")

    return FileResponse(
        path=file_path,
        filename=recording["filename"],
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="{recording["filename"]}"'}
    )