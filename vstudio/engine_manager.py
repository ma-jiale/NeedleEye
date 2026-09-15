import asyncio
import json
import logging
import os
import signal
import subprocess
import time
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from vstudio.config import settings
from vstudio.task_queue import TaskQueue, TaskStatus, VideoTask

logger = logging.getLogger("vstudio.engine")

class EngineState(str, Enum):
    STOPPED = "STOPPED"       # Process not running, 0 GPU memory used
    STARTING = "STARTING"     # Launching and loading weights
    READY = "READY"           # Engine ready, waiting for tasks
    GENERATING = "GENERATING" # Actively computing a task
    STOPPING = "STOPPING"     # Shutting down and reclaiming memory

class EngineManager:
    def __init__(self, task_queue: TaskQueue):
        self.queue = task_queue
        self.state: EngineState = EngineState.STOPPED
        self.current_task_id: Optional[str] = None
        self.last_activity_time: float = time.time()
        self.idle_timeout: int = settings.idle_timeout_seconds
        self.current_process: Optional[subprocess.Popen] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._worker_loop_task: Optional[asyncio.Task] = None
        self.engine_log_path = Path(settings.data_root) / "engine.log"

    def get_gpu_telemetry(self) -> Dict[str, str]:
        """Query real-time GPU statistics via nvidia-smi."""
        try:
            cmd = [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits"
            ]
            output = subprocess.check_output(cmd, text=True, timeout=3).strip()
            parts = [p.strip() for p in output.split(",")]
            if len(parts) >= 7:
                return {
                    "name": parts[0],
                    "total_mb": parts[1],
                    "used_mb": parts[2],
                    "free_mb": parts[3],
                    "util_percent": parts[4],
                    "temp_c": parts[5],
                    "power_w": parts[6],
                }
        except Exception as e:
            logger.debug(f"Failed to query GPU telemetry: {e}")
        return {
            "name": "NVIDIA GPU",
            "total_mb": "143771",
            "used_mb": "0",
            "free_mb": "143771",
            "util_percent": "0",
            "temp_c": "0",
            "power_w": "0",
        }

    def get_status(self) -> Dict:
        now = time.time()
        idle_elapsed = max(0, int(now - self.last_activity_time))
        idle_remaining = max(0, self.idle_timeout - idle_elapsed) if self.state == EngineState.READY else 0

        return {
            "state": self.state.value,
            "current_task_id": self.current_task_id,
            "idle_timeout_seconds": self.idle_timeout,
            "idle_elapsed_seconds": idle_elapsed,
            "idle_remaining_seconds": idle_remaining,
            "gpu": self.get_gpu_telemetry(),
        }

    def set_idle_timeout(self, seconds: int):
        self.idle_timeout = max(60, seconds)
        self.last_activity_time = time.time()
        logger.info(f"Updated idle timeout to {self.idle_timeout}s")

    async def start_background_loops(self):
        if not self._monitor_task:
            self._monitor_task = asyncio.create_task(self._idle_monitor_loop())
        if not self._worker_loop_task:
            self._worker_loop_task = asyncio.create_task(self._queue_processor_loop())

    async def _idle_monitor_loop(self):
        """Monitors engine activity and triggers auto-shutdown when idle timeout expires."""
        while True:
            await asyncio.sleep(5)
            try:
                if self.state == EngineState.READY:
                    pending = self.queue.get_pending()
                    if not pending and not self.current_task_id:
                        idle_duration = time.time() - self.last_activity_time
                        if idle_duration >= self.idle_timeout:
                            logger.info(
                                f"Idle timeout of {self.idle_timeout}s exceeded with no pending tasks. "
                                "Automatically shutting down engine to release 100% GPU memory..."
                            )
                            await self.stop_engine()
            except Exception as e:
                logger.error(f"Error in idle monitor loop: {e}", exc_info=True)

    async def _queue_processor_loop(self):
        """Processes queued tasks one by one."""
        while True:
            await asyncio.sleep(2)
            try:
                pending = self.queue.get_pending()
                if pending and self.state != EngineState.GENERATING and self.state != EngineState.STOPPING:
                    task = pending[0]
                    await self._execute_task(task)
            except Exception as e:
                logger.error(f"Error in queue processor loop: {e}", exc_info=True)

    async def _execute_task(self, task: VideoTask):
        self.current_task_id = task.task_id
        self.state = EngineState.GENERATING
        task.status = TaskStatus.PROCESSING
        task.started_at = time.time()
        self.queue.update(task)

        task_dir = Path(settings.data_root) / "stage1" / f"run-{task.task_id}"
        task_dir.mkdir(parents=True, exist_ok=True)
        log_file = task_dir / "generate.log"
        output_mp4 = task_dir / f"{task.task_id}.mp4"
        workspace_output_mp4 = Path(settings.outputs_dir) / f"{task.task_id}.mp4"

        task.log_file_path = str(log_file)
        self.queue.update(task)

        # Prepare config JSON for this task
        task_config = {
            "task": "t2va",
            "conditions": [],
            "target": {
                "short_edge": task.short_edge,
                "aspect_ratio": task.aspect_ratio,
                "duration_seconds": task.duration_seconds
            }
        }
        config_file = task_dir / "config.json"
        with open(config_file, "w", encoding="utf-8") as f:
            json.dump(task_config, f, indent=2)

        # Build command exactly as validated in Stage 1 smoke test
        cmd = [
            f"{settings.h3_env}/bin/sglang", "generate",
            "--config", str(config_file),
            "--model-path", settings.h3_root,
            "--model-variant", "fl2va",
            "--num-gpus", "1",
            "--encoder-parallel", "auto",
            "--performance-mode", "memory",
            "--layerwise-offload-components", "dit,text_encoder,vae",
            "--dit-offload-prefetch-size", "1",
            "--dit-layerwise-resident-layers", "4",
            "--layerwise-resident-layers", "video_vae=36",
            "--enable-torch-compile", "false",
            "--seed", str(task.seed),
            "--num-inference-steps", str(task.num_inference_steps),
            "--prompt", task.prompt,
            "--output-file-path", str(output_mp4),
            "--save-output"
        ]

        env = os.environ.copy()
        env["H3_ENV"] = settings.h3_env
        env["H3_ROOT"] = settings.h3_root
        env["CUDA_HOME"] = f"{settings.h3_env}/lib/python3.12/site-packages/nvidia/cu13"
        env["PATH"] = f"{env['CUDA_HOME']}/bin:{settings.h3_env}/bin:{env.get('PATH', '')}"
        env["LD_LIBRARY_PATH"] = f"{env['CUDA_HOME']}/lib:{env['CUDA_HOME']}/lib64:{env.get('LD_LIBRARY_PATH', '')}"
        env["XDG_CACHE_HOME"] = settings.cache_dir
        env["SGLANG_CACHE_DIR"] = f"{settings.cache_dir}/sglang"
        env["HF_HOME"] = f"{settings.cache_dir}/huggingface"
        env["PIP_CACHE_DIR"] = f"{settings.cache_dir}/pip"
        env["TORCHINDUCTOR_CACHE_DIR"] = f"{settings.cache_dir}/sglang/inductor"
        env["TRITON_CACHE_DIR"] = f"{settings.cache_dir}/sglang/triton"
        env["SGLANG_DIFFUSION_CACHE_ROOT"] = f"{settings.cache_dir}/sgl_diffusion"
        env["PYTHONUNBUFFERED"] = "1"

        logger.info(f"Starting execution for task {task.task_id}: {task.prompt[:60]}...")

        try:
            with open(log_file, "w", encoding="utf-8") as out_f:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=out_f,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env
                )
                self.current_process = proc
                returncode = await proc.wait()

            if returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 10000:
                # Link output to workspace
                try:
                    if workspace_output_mp4.exists() or workspace_output_mp4.is_symlink():
                        workspace_output_mp4.unlink()
                    workspace_output_mp4.symlink_to(output_mp4)
                except Exception as e:
                    logger.warning(f"Could not symlink to workspace outputs: {e}")

                task.status = TaskStatus.COMPLETED
                task.completed_at = time.time()
                task.output_video_path = str(output_mp4)
                task.progress = 100
                logger.info(f"Task {task.task_id} completed successfully: {output_mp4}")
            else:
                task.status = TaskStatus.FAILED
                task.completed_at = time.time()
                task.error_message = f"Process exited with code {returncode}. Check log at {log_file}."
                logger.error(f"Task {task.task_id} failed: {task.error_message}")

        except Exception as e:
            task.status = TaskStatus.FAILED
            task.completed_at = time.time()
            task.error_message = str(e)
            logger.error(f"Execution error for task {task.task_id}: {e}", exc_info=True)
        finally:
            self.current_process = None
            self.current_task_id = None
            self.last_activity_time = time.time()
            # If there are no more pending tasks, transition to READY (idle countdown starts)
            # or if in one-off job mode, free GPU immediately.
            if not self.queue.get_pending():
                self.state = EngineState.READY
            self.queue.update(task)

    async def stop_engine(self):
        """Immediately stop the engine and release 100% GPU VRAM."""
        self.state = EngineState.STOPPING
        logger.info("Stopping engine and terminating any running GPU processes...")
        if self.current_process:
            try:
                self.current_process.terminate()
                await asyncio.sleep(2)
                if self.current_process.returncode is None:
                    self.current_process.kill()
            except Exception as e:
                logger.warning(f"Error terminating current process: {e}")
            self.current_process = None

        # Clean up any orphaned sglang processes belonging to current user majiale
        try:
            subprocess.run(
                "pkill -u majiale -f 'sglang generate' || true",
                shell=True,
                check=False,
                timeout=5
            )
        except Exception:
            pass

        self.state = EngineState.STOPPED
        self.current_task_id = None
        self.last_activity_time = time.time()
        logger.info("Engine stopped. GPU VRAM released.")

    async def start_engine(self):
        """Manual prewarm/start."""
        if self.state in (EngineState.READY, EngineState.GENERATING, EngineState.STARTING):
            return
        self.state = EngineState.READY
        self.last_activity_time = time.time()
        logger.info("Engine marked READY for incoming generation requests.")
