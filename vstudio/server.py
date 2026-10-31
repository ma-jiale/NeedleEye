import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vstudio.config import settings
from vstudio.auth import auth_manager, User
from vstudio.engine_manager import EngineManager, EngineState
from vstudio.task_queue import TaskCreateReq, TaskQueue, TaskStatus, VideoTask
from vstudio.media import MAX_UPLOAD_BYTES, save_image, image_path, avatar_path, save_avatar

STATIC_DIR = Path(__file__).resolve().parent / "static"
CANVAS_DOCUMENT = Path(__file__).resolve().parents[1] / "docs" / "canvas-usage.html"
OUTPUTS_DIR = Path(settings.outputs_dir)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

task_storage = Path(settings.data_root) / "tasks.json"
task_queue = TaskQueue(storage_file=task_storage)
engine_manager = EngineManager(task_queue=task_queue)

# Pre-seed admin user if database is empty
if not auth_manager.list_users():
    default_pw = os.getenv("VSTUDIO_ADMIN_PASSWORD", "majiale")
    admin_user = auth_manager.create_user("majiale", default_pw, is_admin=True)

# Pre-populate already generated sample if not present
if not task_queue.list_all():
    first_sample = Path(settings.data_root) / "stage1" / "run-kRWD1b1P" / "cat-beach.mp4"
    if first_sample.exists():
        task_queue.add(VideoTask(
            task_id="run-kRWD1b1P",
            owner_id="majiale",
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
    await engine_manager.stop_background_loops()
    await engine_manager.stop_engine()

app = FastAPI(title="V-Studio Service", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://ixd.sjtu.edu.cn", "http://localhost:7860", "http://127.0.0.1:7860", "http://202.120.61.207:7860"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auth Dependencies

async def get_current_user_optional(request: Request) -> Optional[User]:
    token = request.cookies.get("vstudio_session")
    if not token:
        return None
    return auth_manager.get_user_by_session_token(token)

async def get_current_user(request: Request) -> User:
    user = await get_current_user_optional(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user

# Auth API Routes

def _user_payload(user: User) -> dict:
    try:
        has_avatar = avatar_path(user.id).is_file()
    except ValueError:
        has_avatar = False
    return {
        "id": user.id,
        "username": user.username,
        "nickname": user.nickname or user.username,
        "is_admin": user.is_admin,
        "has_avatar": has_avatar,
    }

class LoginReq(BaseModel):
    username: str
    password: str

@app.post("/api/auth/login")
async def login(req: LoginReq, response: Response):
    user = auth_manager.verify_credentials(req.username, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码不正确")

    token = auth_manager.create_session(user.id)
    response.set_cookie(
        key="vstudio_session",
        value=token,
        max_age=7 * 86400,
        httponly=True,
        samesite="lax",
        path="/"
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "message": "登录成功",
        "user": _user_payload(user)
    }

@app.get("/api/auth/me")
async def get_me(response: Response, current_user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    return {"user": _user_payload(current_user)}

@app.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("vstudio_session")
    if token:
        auth_manager.revoke_session(token)
    response.delete_cookie(key="vstudio_session", path="/")
    response.headers["Cache-Control"] = "no-store"
    return {"message": "已退出登录"}

# Profile Settings Routes (nickname / password / avatar)

class NicknameReq(BaseModel):
    nickname: str

@app.post("/api/auth/nickname")
async def update_nickname(req: NicknameReq, current_user: User = Depends(get_current_user)):
    nickname = req.nickname.strip()
    if not nickname:
        raise HTTPException(status_code=400, detail="昵称不能为空")
    if len(nickname) > 30:
        raise HTTPException(status_code=400, detail="昵称不能超过 30 个字符")
    user = auth_manager.update_nickname(current_user.id, nickname)
    if not user:
        raise HTTPException(status_code=400, detail="昵称更新失败，请重试")
    return {"message": "昵称已更新", "user": _user_payload(user)}

class PasswordChangeReq(BaseModel):
    old_password: str
    new_password: str

@app.post("/api/auth/password")
async def change_password(req: PasswordChangeReq, request: Request,
                          current_user: User = Depends(get_current_user)):
    if len(req.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码至少 6 位")
    if req.new_password == req.old_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")
    token = request.cookies.get("vstudio_session")
    ok = auth_manager.change_password(current_user.id, req.old_password,
                                      req.new_password, keep_token=token)
    if not ok:
        raise HTTPException(status_code=400, detail="当前密码不正确")
    return {"message": "密码已修改，其他设备已自动退出登录"}

@app.post("/api/auth/avatar")
async def upload_avatar(avatar: UploadFile = File(...),
                        current_user: User = Depends(get_current_user)):
    content = await avatar.read()
    try:
        meta = await asyncio.to_thread(save_avatar, current_user.id, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"message": "头像已更新", "avatar": meta, "user": _user_payload(current_user)}

@app.delete("/api/auth/avatar")
async def remove_avatar(current_user: User = Depends(get_current_user)):
    try:
        path = avatar_path(current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if path.is_file():
        await asyncio.to_thread(path.unlink)
    return {"message": "头像已移除", "user": _user_payload(current_user)}

@app.get("/api/auth/avatar")
async def get_avatar(current_user: User = Depends(get_current_user)):
    try:
        path = avatar_path(current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not path.is_file():
        raise HTTPException(status_code=404, detail="尚未上传头像")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

# System Status Routes

@app.get("/api/status")
@app.get("/api/engine/status")
async def get_system_status():
    return engine_manager.get_status()

class TimeoutConfigReq(BaseModel):
    timeout_seconds: int

@app.post("/api/engine/start")
async def start_engine(current_user: User = Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可操作引擎启动")
    await engine_manager.start_engine()
    return {"message": "Engine marked READY", "status": engine_manager.get_status()}

@app.post("/api/engine/stop")
async def stop_engine(current_user: User = Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可操作引擎停止")
    await engine_manager.stop_engine()
    return {"message": "Engine stopped and GPU VRAM released", "status": engine_manager.get_status()}

@app.post("/api/engine/config")
async def config_engine(req: TimeoutConfigReq, current_user: User = Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可更改配置")
    engine_manager.set_idle_timeout(req.timeout_seconds)
    return {"message": f"Idle timeout updated to {req.timeout_seconds}s", "status": engine_manager.get_status()}

@app.post("/api/engine/load")
async def load_engine(current_user: User = Depends(get_current_user)):
    """Manually load the model without submitting a task (LM Studio style)."""
    asyncio.create_task(engine_manager.ensure_model_loaded())
    return {"message": "模型开始装入（不提交任何任务）", "status": engine_manager.get_status()}

@app.post("/api/engine/unload")
async def unload_engine(current_user: User = Depends(get_current_user)):
    """Manually eject the model to release VRAM. Refused while tasks are pending."""
    active = [t for t in task_queue.list_all()
              if t.status in (TaskStatus.QUEUED, TaskStatus.PROCESSING)]
    if active:
        raise HTTPException(status_code=409,
                            detail=f"队列中有 {len(active)} 个任务，不能弹出模型；请先等待完成或取消任务")
    await engine_manager.unload_model()
    return {"message": "模型已弹出，显存已释放", "status": engine_manager.get_status()}

# Task API Routes

@app.post('/api/images')
async def upload_image(request: Request, current_user: User = Depends(get_current_user)):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail='图片不能超过 15MB')
        content.extend(chunk)
    try:
        return await asyncio.to_thread(save_image, current_user.username, bytes(content))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@app.get('/api/images/{image_id}')
async def get_image(image_id: str, current_user: User = Depends(get_current_user)):
    try:
        path = image_path(current_user.username, image_id)
    except ValueError:
        raise HTTPException(status_code=404, detail='图片不存在')
    if not path.is_file():
        raise HTTPException(status_code=404, detail='图片不存在')
    return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store, private'})

@app.post("/api/tasks", response_model=VideoTask)
async def create_task(req: TaskCreateReq, current_user: User = Depends(get_current_user)):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")
    for image_id in (req.first_frame_id, req.last_frame_id):
        if image_id and not image_path(current_user.username, image_id).is_file():
            raise HTTPException(status_code=404, detail='图片不存在或不属于当前账号，请重新上传')

    task = VideoTask(
        owner_id=current_user.username,
        first_frame_id=req.first_frame_id,
        last_frame_id=req.last_frame_id,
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
async def list_tasks(current_user: User = Depends(get_current_user)):
    # Return user's own tasks
    return task_queue.list_all(owner_id=current_user.username)

@app.get("/api/tasks/{task_id}", response_model=VideoTask)
async def get_task(task_id: str, current_user: User = Depends(get_current_user)):
    t = task_queue.get(task_id)
    if not t or (t.owner_id != current_user.username and not current_user.is_admin):
        raise HTTPException(status_code=404, detail="Task not found")
    return t

@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, current_user: User = Depends(get_current_user)):
    t = task_queue.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    if t.owner_id != current_user.username and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="无权操作他人的任务")
    if t.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
        return {"message": f"Task already in terminal state {t.status}", "task": t}
    success = await engine_manager.cancel_task(task_id)
    return {"message": "Cancellation processed", "success": success, "task": task_queue.get(task_id)}

@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str, current_user: User = Depends(get_current_user)):
    t = task_queue.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    if t.owner_id != current_user.username and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="无权删除他人的任务")
    if t.status == TaskStatus.PROCESSING:
        raise HTTPException(status_code=400, detail="正在运行中的任务不能直接删除，请先取消任务。")
    success = task_queue.delete(task_id)
    return {"message": "Task deleted successfully", "success": success}

@app.get("/api/tasks/{task_id}/video")
async def get_task_video(task_id: str, response: Response, current_user: User = Depends(get_current_user)):
    t = task_queue.get(task_id)
    if not t or not t.output_video_path or not os.path.exists(t.output_video_path):
        raise HTTPException(status_code=404, detail="Video not found or not yet completed")
    if t.owner_id != current_user.username and not current_user.is_admin:
        raise HTTPException(status_code=404, detail="Video not found")
    response.headers["Cache-Control"] = "no-store, private"
    return FileResponse(t.output_video_path, media_type="video/mp4", filename=f"{task_id}.mp4")

@app.get("/api/tasks/{task_id}/log")
async def get_task_log(task_id: str, tail_lines: int = 100, current_user: User = Depends(get_current_user)):
    t = task_queue.get(task_id)
    if not t or (t.owner_id != current_user.username and not current_user.is_admin):
        raise HTTPException(status_code=404, detail="Log not found")
    if not t.log_file_path or not os.path.exists(t.log_file_path):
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

@app.get("/temp", response_class=HTMLResponse, include_in_schema=False)
@app.get("/temp/", response_class=HTMLResponse, include_in_schema=False)
async def serve_canvas_document():
    """通过现有站点展示动态方案文档；每次读取构建文件，便于更新后直接刷新。"""
    if not CANVAS_DOCUMENT.is_file():
        raise HTTPException(status_code=404, detail="方案文档尚未生成")
    # 只公开这一份 HTML；样式、脚本和插画已内嵌，无需开放整个文档目录。
    return FileResponse(
        CANVAS_DOCUMENT,
        media_type="text/html",
        headers={"Cache-Control": "no-store"},
    )

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        with open(index_file, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse("<h1>V-Studio API is running. UI assets missing.</h1>")
