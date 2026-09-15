import json
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

class TaskStatus(str, Enum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

class TaskCreateReq(BaseModel):
    prompt: str
    short_edge: int = 768
    aspect_ratio: str = "16:9"
    duration_seconds: int = 4
    num_inference_steps: int = 50
    seed: Optional[int] = None

class VideoTask(BaseModel):
    task_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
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
                    for item in data:
                        t = VideoTask(**item)
                        self.tasks[t.task_id] = t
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

    def list_all(self) -> List[VideoTask]:
        return sorted(self.tasks.values(), key=lambda t: t.created_at, reverse=True)

    def get_pending(self) -> List[VideoTask]:
        return [t for t in self.tasks.values() if t.status == TaskStatus.QUEUED]

    def update(self, task: VideoTask):
        self.tasks[task.task_id] = task
        self._save()
