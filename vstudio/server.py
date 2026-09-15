import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vstudio.config import settings
from vstudio.engine_manager import EngineManager, EngineState
from vstudio.task_queue import TaskCreateReq, TaskQueue, TaskStatus, VideoTask

STATIC_DIR = Path(__file__).resolve().parent / "static"
OUTPUTS_DIR = Path(settings.outputs_dir)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

task_storage = Path(settings.data_root) / "tasks.json"
task_queue = TaskQueue(storage_file=task_storage)
engine_manager = EngineManager(task_queue=task_queue)

# Pre-populate already generated sample if not present
if not task_queue.list_all():
    first_sample = Path(settings.data_root) / "stage1" / "run-kRWD1b1P" / "cat-beach.mp4"
    if first_sample.exists():
        task_queue.add(VideoTask(
            task_id="run-kRWD1b1P",
            prompt="A small orange cat walks slowly along a sunny beach, cinematic natural lighting. Gentle ocean waves wash onto the sand.",
            short_edge=768,
            aspect_ratio="16:9",
            duration_seconds=4,
            num_inference_steps=50,
            seed=42,
            status=TaskStatus.COMPLETED,
            output_video_path=str(first_sample),
            log_file_path=str(first_sample.parent / "generate.log"),
            progress=100
        ))

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start background loops (idle auto-shutdown monitor & queue processor)
    await engine_manager.start_background_loops()
    yield
    # Shutdown
    await engine_manager.stop_engine()

app = FastAPI(title="V-Studio Service", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Routes

@app.get("/api/status")
@app.get("/api/engine/status")
async def get_system_status():
    return engine_manager.get_status()

class TimeoutConfigReq(BaseModel):
    timeout_seconds: int

@app.post("/api/engine/start")
async def start_engine():
    await engine_manager.start_engine()
    return {"message": "Engine marked READY", "status": engine_manager.get_status()}

@app.post("/api/engine/stop")
async def stop_engine():
    await engine_manager.stop_engine()
    return {"message": "Engine stopped and GPU VRAM released", "status": engine_manager.get_status()}

@app.post("/api/engine/config")
async def config_engine(req: TimeoutConfigReq):
    engine_manager.set_idle_timeout(req.timeout_seconds)
    return {"message": f"Idle timeout updated to {req.timeout_seconds}s", "status": engine_manager.get_status()}

@app.post("/api/tasks", response_model=VideoTask)
async def create_task(req: TaskCreateReq):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")

    task = VideoTask(
        prompt=req.prompt.strip(),
        short_edge=req.short_edge,
        aspect_ratio=req.aspect_ratio,
        duration_seconds=req.duration_seconds,
        num_inference_steps=req.num_inference_steps,
        seed=req.seed if req.seed is not None else 42,
        status=TaskStatus.QUEUED,
    )
    task_queue.add(task)
    # Ensure engine background processing is active
    await engine_manager.start_engine()
    return task

@app.get("/api/tasks", response_model=List[VideoTask])
async def list_tasks():
    return task_queue.list_all()

@app.get("/api/tasks/{task_id}", response_model=VideoTask)
async def get_task(task_id: str):
    t = task_queue.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    return t

@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    t = task_queue.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    if t.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
        return {"message": f"Task already in terminal state {t.status}", "task": t}
    success = await engine_manager.cancel_task(task_id)
    return {"message": "Cancellation processed", "success": success, "task": task_queue.get(task_id)}

@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str):
    t = task_queue.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    if t.status == TaskStatus.PROCESSING:
        raise HTTPException(status_code=400, detail="正在运行中的任务不能直接删除，请先取消任务。")
    success = task_queue.delete(task_id)
    return {"message": "Task deleted successfully", "success": success}

@app.get("/api/tasks/{task_id}/video")
async def get_task_video(task_id: str):
    t = task_queue.get(task_id)
    if not t or not t.output_video_path or not os.path.exists(t.output_video_path):
        raise HTTPException(status_code=404, detail="Video not found or not yet completed")
    return FileResponse(t.output_video_path, media_type="video/mp4", filename=f"{task_id}.mp4")

@app.get("/api/tasks/{task_id}/log")
async def get_task_log(task_id: str, tail_lines: int = 100):
    t = task_queue.get(task_id)
    if not t or not t.log_file_path or not os.path.exists(t.log_file_path):
        return PlainTextResponse("No log available yet.")
    try:
        with open(t.log_file_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
            return PlainTextResponse("".join(lines[-tail_lines:]))
    except Exception as e:
        return PlainTextResponse(f"Error reading log: {e}")

# Static files and Web UI
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        with open(index_file, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse("<h1>V-Studio API is running. UI assets missing.</h1>")
