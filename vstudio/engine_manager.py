import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from vstudio.config import WORKSPACE_ROOT, settings
from vstudio.task_queue import TaskQueue, TaskStatus, VideoTask
from vstudio.resident_runtime import ResidentRuntime
from vstudio.media import h3_request

logger = logging.getLogger("vstudio.engine")

class EngineState(str, Enum):
    READY = "READY"         # Resident model loaded, no generation in progress
    IDLE = "IDLE"           # No inference process running, 0 extra VRAM
    STARTING = "STARTING"   # Process spawning / loading weights
    BUSY = "BUSY"           # Actively running a generation task
    STOPPING = "STOPPING"   # Process being terminated and resources reclaimed

class EngineManager:
    def __init__(self, task_queue: TaskQueue):
        self.queue = task_queue
        self.state: EngineState = EngineState.IDLE
        self.current_task_id: Optional[str] = None
        self.current_process: Optional[asyncio.subprocess.Process] = None
        self.current_pgid: Optional[int] = None
        self.last_activity_time: float = time.time()
        self.idle_timeout: int = settings.idle_timeout_seconds
        self._monitor_task: Optional[asyncio.Task] = None
        self._worker_loop_task: Optional[asyncio.Task] = None
        self._is_busy: bool = False
        self._shutdown_event = asyncio.Event()
        self.runtime = ResidentRuntime()
        self._resident_request = None
        self._gpu_cache: Optional[Dict] = None
        self._gpu_cache_ts: float = 0.0
        # Manual load (LM Studio style): keep the idle monitor from clobbering
        # the STARTING state while a warmup is in flight.
        self._warming: bool = False
        self.last_model_error: Optional[str] = None

    def get_gpu_telemetry(self) -> Dict:
        """Query real-time GPU statistics via nvidia-smi. Return available=False on failure.

        Cached for a few seconds so UI polling does not spawn a subprocess per request.
        """
        now = time.monotonic()
        if self._gpu_cache is not None and now - self._gpu_cache_ts < 3.0:
            return dict(self._gpu_cache)
        try:
            cmd = [
                "nvidia-smi",
                "-i", settings.gpu_device,
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits"
            ]
            output = subprocess.check_output(cmd, text=True, timeout=3).strip()
            parts = [p.strip() for p in output.split(",")]
            if len(parts) >= 7:
                result = {
                    "available": True,
                    "name": parts[0],
                    "total_mb": parts[1],
                    "used_mb": parts[2],
                    "free_mb": parts[3],
                    "util_percent": parts[4],
                    "temp_c": parts[5],
                    "power_w": parts[6],
                }
                self._gpu_cache = result
                self._gpu_cache_ts = now
                return dict(result)
        except Exception as e:
            logger.debug(f"GPU telemetry query failed: {e}")
        return {
            "available": False,
            "error": "GPU 状态不可用"
        }

    def get_status(self) -> Dict:
        now = time.time()
        idle_elapsed = max(0, int(now - self.last_activity_time))
        # When engine is IDLE and has no tasks, idle countdown applies if in server mode
        idle_remaining = max(0, int(self.idle_timeout - (time.monotonic() - self.runtime.last_used))) if self.state == EngineState.READY else 0

        return {
            "state": self.state.value,
            "current_task_id": self.current_task_id,
            "idle_timeout_seconds": self.idle_timeout,
            "idle_elapsed_seconds": idle_elapsed,
            "idle_remaining_seconds": idle_remaining,
            "model_alive": self.runtime.alive,
            "loading_started_at": self.runtime.loading_started_at,
            "model_error": self.last_model_error,
            "memory_plan": self.runtime.memory_plan.to_dict() if self.runtime.memory_plan else None,
            "model_memory": dict(self.runtime.gpu_memory),
            "model_log_name": self.runtime.model_log_path.name if self.runtime.model_log_path else None,
            "gpu": self.get_gpu_telemetry(),
        }

    def set_idle_timeout(self, seconds: int):
        self.idle_timeout = max(30, seconds)
        self.runtime.last_used = time.monotonic()
        self.last_activity_time = time.time()
        logger.info(f"Updated idle timeout to {self.idle_timeout}s")

    async def start_engine(self):
        """Ensures background loops are running and engine is ready."""
        await self.start_background_loops()
        self.last_activity_time = time.time()
        logger.info("Engine loops active and ready.")

    async def start_background_loops(self):
        if not self._monitor_task:
            self._monitor_task = asyncio.create_task(self._idle_monitor_loop())
        if not self._worker_loop_task:
            self._worker_loop_task = asyncio.create_task(self._queue_processor_loop())

    async def stop_background_loops(self):
        self._shutdown_event.set()
        if self._monitor_task:
            self._monitor_task.cancel()
        if self._worker_loop_task:
            self._worker_loop_task.cancel()
        await asyncio.gather(*(t for t in [self._monitor_task, self._worker_loop_task] if t),
                             return_exceptions=True)
        await self.runtime.close()

    async def _idle_monitor_loop(self):
        """Monitors idle time when no tasks are active."""
        while not self._shutdown_event.is_set():
            await asyncio.sleep(3)
            try:
                if settings.engine_mode == 'server' and not settings.mock_mode:
                    await self.runtime.release_if_idle(self.idle_timeout, lambda:
                        not self._is_busy and not self.current_task_id and not self.queue.get_pending())
                    if not self._is_busy and not self._warming:
                        self.state = EngineState.READY if self.runtime.alive else EngineState.IDLE
                    continue
                if self.state == EngineState.IDLE and not self._is_busy:
                    pending = self.queue.get_pending()
                    if not pending and not self.current_task_id:
                        idle_duration = time.time() - self.last_activity_time
                        if idle_duration >= self.idle_timeout:
                            # Idle timeout reached
                            self.last_activity_time = time.time()
            except Exception as e:
                logger.error(f"Error in idle monitor loop: {e}", exc_info=True)

    async def _queue_processor_loop(self):
        """P0-1: Sequential task processing that never deadlocks on task failure."""
        while not self._shutdown_event.is_set():
            await asyncio.sleep(1)
            try:
                if self._is_busy:
                    continue

                pending = self.queue.get_pending()
                if pending:
                    task = pending[0]
                    await self._execute_task(task)
            except Exception as e:
                logger.error(f"Error in queue processor loop: {e}", exc_info=True)
                self._is_busy = False
                self.state = EngineState.IDLE

    async def _execute_task(self, task: VideoTask):
        if settings.engine_mode == 'server' and not settings.mock_mode:
            await self._execute_resident_task(task)
        else:
            await self._execute_job_task(task)

    async def _execute_resident_task(self, task):
        self._is_busy = True
        self.current_task_id = task.task_id
        self.state = EngineState.STARTING
        task.status = TaskStatus.PROCESSING
        task.started_at = time.time()
        self.queue.update(task)
        try:
            directory = Path(settings.data_root) / 'stage1' / f'run-{task.task_id}'
            directory.mkdir(parents=True, exist_ok=True)
            output = directory / f'{task.task_id}.mp4'
            log = directory / 'generate.log'
            task.log_file_path = str(log)
            self.queue.update(task)
            def ready():
                self.state = EngineState.BUSY
            self._resident_request = asyncio.create_task(self.runtime.generate(task, output, log, ready))
            await self._resident_request
            task.status = TaskStatus.COMPLETED
            task.output_video_path = str(output)
            task.progress = 100
        except asyncio.CancelledError:
            task.status = TaskStatus.CANCELLED
            task.error_message = '任务已取消'
            if self._shutdown_event.is_set():
                raise
        except Exception as exc:
            task.status = TaskStatus.FAILED
            task.error_message = str(exc)
            logger.exception('Resident generation failed')
        finally:
            task.completed_at = time.time()
            self.queue.update(task)
            self._resident_request = None
            self.current_task_id = None
            self._is_busy = False
            self.last_activity_time = time.time()
            self.state = EngineState.READY if self.runtime.alive else EngineState.IDLE

    async def _execute_job_task(self, task: VideoTask):
        self._is_busy = True
        self.current_task_id = task.task_id
        self.state = EngineState.BUSY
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

        # Prepare config JSON
        try:
            task_config = h3_request(task)
        except ValueError as exc:
            task.status = TaskStatus.FAILED
            task.error_message = str(exc)
            task.completed_at = time.time()
            self.queue.update(task)
            self.current_task_id = None
            self._is_busy = False
            self.state = EngineState.IDLE
            return
        config_file = task_dir / "config.json"
        with open(config_file, "w", encoding="utf-8") as f:
            json.dump(task_config, f, indent=2)

        # Build command based on mode
        if settings.mock_mode:
            cmd = [
                sys.executable,
                str(WORKSPACE_ROOT / "vstudio" / "mock_runner.py"),
                "--config", str(config_file),
                "--model-path", settings.h3_root,
                "--model-variant", "fl2va",
                "--num-gpus", "1",
                "--num-inference-steps", str(task.num_inference_steps),
                "--prompt", task.prompt,
                "--output-file-path", str(output_mp4),
                "--save-output"
            ]
        else:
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

        logger.info(f"Starting execution for task {task.task_id}: {task.prompt[:60]}")

        proc = None
        cancelled = False
        try:
            with open(log_file, "w", encoding="utf-8") as out_f:
                # P0-2: start_new_session=True creates an independent process group
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=out_f,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                    start_new_session=True
                )
                self.current_process = proc
                self.current_pgid = proc.pid
                returncode = await proc.wait()

            # Check if task was cancelled while running
            latest_task = self.queue.get(task.task_id)
            if latest_task and latest_task.status == TaskStatus.CANCELLED:
                cancelled = True
                logger.info(f"Task {task.task_id} was cancelled by user.")
            elif returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 5000:
                try:
                    Path(settings.outputs_dir).mkdir(parents=True, exist_ok=True)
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
                task.error_message = f"进程非正常退出 (退出码 {returncode})，详见日志: {log_file.name}"
                logger.error(f"Task {task.task_id} failed: {task.error_message}")

        except asyncio.CancelledError:
            cancelled = True
            task.status = TaskStatus.CANCELLED
            task.completed_at = time.time()
            task.error_message = "任务被用户手动取消"
            logger.info(f"Task {task.task_id} asyncio cancelled.")
            raise
        except Exception as e:
            task.status = TaskStatus.FAILED
            task.completed_at = time.time()
            task.error_message = f"执行异常: {e}"
            logger.error(f"Execution error for task {task.task_id}: {e}", exc_info=True)
        finally:
            # P0-1: Task finished or failed, explicitly reset engine state so next task executes
            if not cancelled:
                self.queue.update(task)
            self.current_process = None
            self.current_pgid = None
            self.current_task_id = None
            self.last_activity_time = time.time()
            self._is_busy = False
            self.state = EngineState.IDLE

    async def cancel_task(self, task_id: str) -> bool:
        """P0-2: Cancel a specific task (queued or processing) without affecting other tasks."""
        logger.info(f"Requested cancellation for task {task_id}")
        if self.current_task_id == task_id and self._resident_request is not None:
            request = self._resident_request
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
            return True
        
        # Case 1: Task is QUEUED
        if self.queue.cancel_queued_task(task_id):
            logger.info(f"Queued task {task_id} marked CANCELLED directly.")
            return True

        # Case 2: Task is currently PROCESSING
        if self.current_task_id == task_id and self.current_process and self.current_pgid:
            logger.info(f"Killing process group {self.current_pgid} for task {task_id}...")
            self.queue.mark_cancelled(task_id, reason="任务被用户手动取消")
            pgid = self.current_pgid
            try:
                os.killpg(pgid, signal.SIGTERM)
                # Wait up to 3s for clean exit
                for _ in range(30):
                    await asyncio.sleep(0.1)
                    if self.current_process is None or self.current_process.returncode is not None:
                        break
                else:
                    logger.warning(f"Process group {pgid} did not terminate on SIGTERM, sending SIGKILL...")
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            except ProcessLookupError:
                pass
            except Exception as e:
                logger.error(f"Error terminating process group {pgid}: {e}")

            if self.current_task_id == task_id:
                self.current_process = None
                self.current_pgid = None
                self.current_task_id = None
                self.state = EngineState.IDLE
                self._is_busy = False
            return True

        return False

    async def ensure_model_loaded(self):
        """Manual model load (UI eject/load control). Loads the server without a job.

        Idle auto-release still applies afterwards: warmup only refreshes last_used.
        """
        if self._is_busy:
            # A job already owns the model lifecycle; let it drive the state.
            return
        self._warming = True
        self.state = EngineState.STARTING
        self.last_activity_time = time.time()
        self.last_model_error = None
        try:
            await self.runtime.warmup()
        except Exception as exc:
            self.last_model_error = str(exc)
            logger.error(f"Manual model load failed: {exc}", exc_info=True)
            if not self._is_busy:
                self.state = EngineState.IDLE
        finally:
            self._warming = False
        # A job may have started while we held the lock; never downgrade BUSY.
        if not self._is_busy:
            self.state = EngineState.READY if self.runtime.alive else EngineState.IDLE

    async def unload_model(self):
        """Manual eject (UI control): release the resident server and its VRAM.

        The API refuses this while any task is queued or running, so a job is
        never killed here; stop_engine()/cancel paths own that case.
        """
        self.state = EngineState.STOPPING
        self.last_model_error = None
        try:
            await self.runtime.close()
        finally:
            if not self._is_busy and not self._warming:
                self.state = EngineState.IDLE
                self.last_activity_time = time.time()

    async def stop_engine(self):
        """P0-2: Terminate currently running task process group only. No user-wide pkill."""
        self.state = EngineState.STOPPING
        logger.info("Stopping engine...")
        if self.current_task_id:
            await self.cancel_task(self.current_task_id)
        await self.runtime.close()

        self.state = EngineState.IDLE
        self.current_task_id = None
        self._is_busy = False
        self.last_activity_time = time.time()
        logger.info("Engine stopped cleanly.")
