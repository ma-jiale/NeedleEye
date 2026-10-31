import json
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

# Mirrors MINIMAX_H3_FINITE_ASPECT_RATIOS in the SGLang stack ("auto" also passes validation).
ALLOWED_ASPECT_RATIOS = ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16", "auto")

class TaskStatus(str, Enum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

class TaskCreateReq(BaseModel):
    first_frame_id: Optional[str] = Field(default=None, pattern=r'^[0-9a-f]{32}$')
    last_frame_id: Optional[str] = Field(default=None, pattern=r'^[0-9a-f]{32}$')

    @model_validator(mode='after')
    def validate_keyframes(self):
        if self.last_frame_id and not self.first_frame_id:
            raise ValueError('添加尾帧前需要首帧')
        return self

    prompt: str
    # MiniMax H3 hard bounds: duration 4-15s, short edge up to the verified 768
    # (the server clamps total pixels at 768x1344 anyway, so >768 buys nothing).
    short_edge: int = Field(default=768, ge=256, le=768)
    aspect_ratio: str = "16:9"
    duration_seconds: int = Field(default=4, ge=4, le=15)
    num_inference_steps: int = Field(default=50)
    seed: Optional[int] = None

    @field_validator("aspect_ratio")
    @classmethod
    def _check_aspect_ratio(cls, value: str) -> str:
        if value not in ALLOWED_ASPECT_RATIOS:
            raise ValueError(f"must be one of {', '.join(ALLOWED_ASPECT_RATIOS)}")
        return value

class VideoTask(BaseModel):
    first_frame_id: Optional[str] = None
    last_frame_id: Optional[str] = None
    task_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    owner_id: str = "majiale"
    prompt: str
    short_edge: int = 768
    aspect_ratio: str = "16:9"
    duration_seconds: int = 4
    num_inference_steps: int = 50
    seed: int = 42
    status: TaskStatus = TaskStatus.QUEUED
    created_at: float = Field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    output_video_path: Optional[str] = None
    log_file_path: Optional[str] = None
    error_message: Optional[str] = None
    progress: int = 0  # 0 to 100
    gpu_peak_mib: Optional[int] = None
    gpu_min_free_mib: Optional[int] = None
    gpu_sample_count: int = 0
    gpu_sampling_started_at: Optional[float] = None
    gpu_resident_layers: Optional[int] = None


class TaskQueue:
    def __init__(self, storage_file: Path):
        self.storage_file = storage_file
        self.tasks: Dict[str, VideoTask] = {}
        self._load()

    def _load(self):
        if self.storage_file.exists():
            try:
                with open(self.storage_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    has_changes = False
                    for item in data:
                        t = VideoTask(**item)
                        # P0-1: Handle leftover PROCESSING tasks from previous unclean restart
                        if t.status == TaskStatus.PROCESSING:
                            t.status = TaskStatus.FAILED
                            t.error_message = "服务异常中断或重启，任务未完成"
                            t.completed_at = t.completed_at or time.time()
                            has_changes = True
                        self.tasks[t.task_id] = t
                    if has_changes:
                        self._save()
            except Exception:
                pass

    def _save(self):
        try:
            self.storage_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.storage_file, "w", encoding="utf-8") as f:
                json.dump([t.model_dump() for t in self.tasks.values()], f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def add(self, task: VideoTask) -> VideoTask:
        self.tasks[task.task_id] = task
        self._save()
        return task

    def get(self, task_id: str) -> Optional[VideoTask]:
        return self.tasks.get(task_id)

    def list_all(self, owner_id: Optional[str] = None) -> List[VideoTask]:
        all_tasks = sorted(self.tasks.values(), key=lambda t: t.created_at, reverse=True)
        if owner_id:
            return [t for t in all_tasks if getattr(t, "owner_id", "majiale") == owner_id]
        return all_tasks

    def get_pending(self) -> List[VideoTask]:
        """Returns all queued tasks sorted by creation time."""
        queued = [t for t in self.tasks.values() if t.status == TaskStatus.QUEUED]
        return sorted(queued, key=lambda t: t.created_at)

    def update(self, task: VideoTask):
        self.tasks[task.task_id] = task
        self._save()

    def cancel_queued_task(self, task_id: str) -> bool:
        """Cancel a task if it is currently in QUEUED state."""
        task = self.tasks.get(task_id)
        if task and task.status == TaskStatus.QUEUED:
            task.status = TaskStatus.CANCELLED
            task.error_message = "用户取消了排队中的任务"
            task.completed_at = time.time()
            self._save()
            return True
        return False

    def mark_cancelled(self, task_id: str, reason: str = "任务被用户手动取消"):
        """Mark a task as CANCELLED."""
        task = self.tasks.get(task_id)
        if task:
            task.status = TaskStatus.CANCELLED
            task.error_message = reason
            task.completed_at = time.time()
            self._save()

    def delete(self, task_id: str) -> bool:
        """Deletes a task from the queue and storage."""
        if task_id in self.tasks:
            del self.tasks[task_id]
            self._save()
            return True
        return False

    def clear(self):
        """Clears all tasks (useful for tests)."""
        self.tasks.clear()
        self._save()
