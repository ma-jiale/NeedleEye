"""Private, serial SGLang server owned by this Studio process."""
import asyncio
import json
import logging
import os
import re
import signal
import socket
import time
from pathlib import Path

import httpx

from vstudio.config import settings
from vstudio.media import h3_request
from vstudio.memory_policy import MemoryPolicy, read_gpu

logger = logging.getLogger('vstudio.runtime')


class ResidentRuntime:
    def __init__(self):
        self.process = None
        self.lock = asyncio.Lock()
        self.last_used = time.monotonic()
        # Epoch seconds when the serve process began loading; None when not loading/loaded.
        self.loading_started_at = None
        self._pump = None
        self._log = None
        self.policy = MemoryPolicy()
        self.memory_plan = None
        self.gpu_memory = {'available': False}
        self._gpu_monitor = None
        self._sampling_lock = asyncio.Lock()
        self._planning_task = None
        self._collecting = False
        self._stage = None
        self._stage_tail = b''
        self._denoise_peak = 0
        self._other_peak = 0
        self._sample_count = 0
        self._min_free = None
        self.model_log_path = None
        self._model_log = None

    @property
    def alive(self):
        return self.process is not None and self.process.returncode is None

    def command(self):
        resident = self.memory_plan.resident_layers if self.memory_plan else settings.dit_resident_layers
        return [f'{settings.h3_env}/bin/sglang', 'serve', '--model-type', 'diffusion',
                '--model-path', settings.h3_root, '--model-variant', 'fl2va',
                '--host', '127.0.0.1', '--port', str(settings.engine_port),
                '--num-gpus', '1', '--encoder-parallel', 'auto',
                '--performance-mode', 'memory',
                '--layerwise-offload-components', 'dit,text_encoder,vae',
                '--dit-offload-prefetch-size', '1', '--dit-layerwise-resident-layers', str(resident),
                '--layerwise-resident-layers', 'video_vae=36',
                '--pin-cpu-memory', str(settings.pin_cpu_memory).lower(),
                '--enable-torch-compile', 'false',
                '--output-path', str(Path(settings.data_root) / 'runtime-outputs')]

    def environment(self):
        env = os.environ.copy()
        cuda = f'{settings.h3_env}/lib/python3.12/site-packages/nvidia/cu13'
        env.update(CUDA_HOME=cuda, PYTHONUNBUFFERED='1',
                   PATH=f'{cuda}/bin:{settings.h3_env}/bin:'+env.get('PATH', ''),
                   LD_LIBRARY_PATH=f'{cuda}/lib:{cuda}/lib64:'+env.get('LD_LIBRARY_PATH', ''),
                   XDG_CACHE_HOME=settings.cache_dir,
                   HF_HOME=f'{settings.cache_dir}/huggingface',
                   SGLANG_CACHE_DIR=f'{settings.cache_dir}/sglang',
                   TORCHINDUCTOR_CACHE_DIR=f'{settings.cache_dir}/sglang/inductor',
                   TRITON_CACHE_DIR=f'{settings.cache_dir}/sglang/triton',
                   SGLANG_DIFFUSION_CACHE_ROOT=f'{settings.cache_dir}/sgl_diffusion')
        if self.memory_plan:
            # This SGLang version's NVML helper calls int() on each visible
            # device entry. CUDA itself accepts UUIDs, but that helper does not.
            env['CUDA_VISIBLE_DEVICES'] = str(self.memory_plan.gpu_index)
        return env

    async def _copy_logs(self, stream):
        while chunk := await stream.read(16384):
            if self._model_log is not None:
                self._model_log.write(chunk)
                self._model_log.flush()
            self._stage_tail = (self._stage_tail + chunk)[-2048:]
            stages = re.findall(rb'\[(MiniMaxH3\w+Stage)\] started', self._stage_tail)
            if stages:
                self._stage = stages[-1].decode()
            if self._log is not None:
                self._log.write(chunk)
                self._log.flush()

    async def _sample_gpu(self):
        async with self._sampling_lock:
            await self._read_gpu_sample()

    async def _read_gpu_sample(self):
        if self.process is None:
            return
        try:
            reading = await asyncio.to_thread(read_gpu, self.process.pid)
            self.gpu_memory = dict(available=True, model_mib=reading.own_mib,
                                   free_mib=reading.free_mib, card_used_mib=reading.used_mib,
                                   sampled_at=time.time())
            task = self._planning_task
            if task is not None and task.gpu_peak_mib is not None:
                self.gpu_memory['task_peak_mib'] = task.gpu_peak_mib
            if self._collecting and task is not None and reading.own_mib > 0:
                self._sample_count += 1
                task.gpu_peak_mib = max(task.gpu_peak_mib or 0, reading.own_mib)
                self._min_free = (reading.free_mib if self._min_free is None
                                  else min(self._min_free, reading.free_mib))
                task.gpu_min_free_mib = self._min_free
                task.gpu_sample_count = self._sample_count
                if self._stage == 'MiniMaxH3DenoisingStage':
                    self._denoise_peak = max(self._denoise_peak, reading.own_mib)
                else:
                    self._other_peak = max(self._other_peak, reading.own_mib)
                self.gpu_memory['task_peak_mib'] = task.gpu_peak_mib
                if self._sample_count % 5 == 1 and task.log_file_path:
                    # Survives a killed web process; never label this sampled
                    # peak an exact CUDA allocator maximum.
                    path = Path(task.log_file_path).with_name('gpu-memory.json')
                    partial = path.with_suffix('.tmp')
                    partial.write_text(json.dumps(dict(
                        task_id=task.task_id, sampled_at=time.time(),
                        peak_mib=task.gpu_peak_mib, min_free_mib=self._min_free,
                        sample_count=self._sample_count,
                        resident_layers=task.gpu_resident_layers)))
                    partial.replace(path)
        except (OSError, ValueError, RuntimeError) as exc:
            self.gpu_memory = dict(available=False, error=str(exc))
            logger.debug('GPU memory sample unavailable: %s', exc)
        except Exception as exc:
            self.gpu_memory = dict(available=False, error=str(exc))
            logger.warning('GPU memory sampling failed: %s', exc)

    async def _monitor_gpu(self):
        while True:
            await self._sample_gpu()
            await asyncio.sleep(1)

    async def _prepare_reuse(self, task):
        if self.process is None or not self.alive or self.memory_plan is None:
            return
        candidate = await asyncio.to_thread(self.policy.prepare, task, self.process.pid)
        await asyncio.to_thread(self.policy.check_host)
        if candidate.resident_layers < self.memory_plan.resident_layers:
            logger.info('GPU budget shrank or workload grew; reload at a task boundary (%s -> %s layers)',
                        self.memory_plan.resident_layers, candidate.resident_layers)
            await self._close()
        else:
            # Extra free memory alone must not cause an expensive cold reload.
            candidate.resident_layers = self.memory_plan.resident_layers
            candidate.layer_weights_mib = self.policy.layout.resident_mib(candidate.resident_layers)
            candidate.expected_peak_mib = candidate.peak_for(candidate.layer_weights_mib)
            self.memory_plan = candidate

    async def _ensure_ready(self, client):
        if self.process is not None and not self.alive:
            await self._close()
        if self.process is None:
            self.policy.layout = None  # Recheck changed checkpoints on every cold load.
            self.memory_plan = await asyncio.to_thread(self.policy.prepare, self._planning_task)
            await asyncio.to_thread(self.policy.check_host, True)
            logger.info('GPU memory plan: %s', self.memory_plan.to_dict())
            # Never attach to or terminate somebody else's server on this port.
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', settings.engine_port))
            directory = Path(settings.data_root) / 'runtime-logs'
            directory.mkdir(parents=True, exist_ok=True)
            self.model_log_path = directory / f'load-{time.time_ns()}.log'
            self._model_log = self.model_log_path.open('ab', buffering=0)
            self._model_log.write(('Memory plan: ' + json.dumps(self.memory_plan.to_dict()) + '\n').encode())
            self.process = await asyncio.create_subprocess_exec(
                *self.command(), env=self.environment(), start_new_session=True,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            self.loading_started_at = time.time()
            self._pump = asyncio.create_task(self._copy_logs(self.process.stdout))
            self._gpu_monitor = asyncio.create_task(self._monitor_gpu())
        deadline = time.monotonic() + settings.model_start_timeout_seconds
        while time.monotonic() < deadline:
            if not self.alive:
                if self._pump is not None:
                    try:
                        await asyncio.wait_for(asyncio.shield(self._pump), timeout=2)
                    except asyncio.TimeoutError:
                        pass
                log_name = self.model_log_path.name if self.model_log_path else '加载日志'
                raise RuntimeError(f'模型服务启动失败（退出码 {self.process.returncode}），请查看 {log_name}')
            try:
                response = await client.get('/health', timeout=5)
                if response.status_code == 200:
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(2)
        raise TimeoutError('模型加载超时')

    async def warmup(self):
        """Load the resident server without submitting a job (manual model load from the UI)."""
        async with self.lock:
            self._planning_task = None
            try:
                async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{settings.engine_port}',
                                             trust_env=False, timeout=30) as client:
                    await self._ensure_ready(client)
            except BaseException:
                # Same contract as generate(): never leave a half-started server behind.
                await self._close()
                raise
            finally:
                self.last_used = time.monotonic()

    async def generate(self, task, output, log, ready):
        inputs = h3_request(task)  # Validate files before loading the model.
        async with self.lock:
            self._planning_task = task
            with open(log, 'ab', buffering=0) as log_file:
                self._log = log_file
                try:
                    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{settings.engine_port}',
                                                 trust_env=False, timeout=30) as client:
                        await self._prepare_reuse(task)
                        await self._ensure_ready(client)
                        self._denoise_peak = self._other_peak = self._sample_count = 0
                        self._min_free = None
                        self._stage = None
                        self._stage_tail = b''
                        task.gpu_peak_mib = None
                        task.gpu_sampling_started_at = time.time()
                        task.gpu_resident_layers = self.memory_plan.resident_layers if self.memory_plan else None
                        self._collecting = True
                        await self._sample_gpu()
                        ready()
                        payload = dict(prompt=task.prompt, seconds=task.duration_seconds,
                                       seed=task.seed, num_inference_steps=task.num_inference_steps,
                                       **inputs)
                        response = await client.post('/v1/videos', json=payload)
                        response.raise_for_status()
                        job_id = response.json()['id']
                        deadline = time.monotonic() + settings.generation_timeout_seconds
                        while True:
                            if not self.alive:
                                raise RuntimeError('模型服务在生成过程中退出')
                            response = await client.get(f'/v1/videos/{job_id}')
                            response.raise_for_status()
                            job = response.json()
                            if job['status'] == 'completed':
                                break
                            if job['status'] == 'failed':
                                raise RuntimeError(str(job.get('error', '生成失败')))
                            if time.monotonic() >= deadline:
                                raise TimeoutError('视频生成超时')
                            await asyncio.sleep(2)
                        partial = output.with_suffix('.part')
                        try:
                            async with client.stream('GET', f'/v1/videos/{job_id}/content', timeout=120) as response:
                                response.raise_for_status()
                                with open(partial, 'wb') as f:
                                    async for chunk in response.aiter_bytes():
                                        f.write(chunk)
                            if partial.stat().st_size < 5000:
                                raise RuntimeError('模型返回的视频文件不完整')
                            partial.replace(output)
                            if self.memory_plan:
                                try:
                                    await asyncio.to_thread(self.policy.record, task, self.memory_plan,
                                                            self._denoise_peak, self._other_peak)
                                except Exception as exc:
                                    logger.warning('Could not persist GPU profile: %s', exc)
                        finally:
                            partial.unlink(missing_ok=True)
                except BaseException:
                    # Includes cancellation/timeouts: don't reuse a server with unknown in-flight work.
                    await self._close()
                    raise
                finally:
                    self._collecting = False
                    self._log = None
                    self.last_used = time.monotonic()

    async def _close(self):
        if self._gpu_monitor is not None:
            self._gpu_monitor.cancel()
            await asyncio.gather(self._gpu_monitor, return_exceptions=True)
            self._gpu_monitor = None
        proc = self.process
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass
            # Parent exit alone does not prove that its GPU worker children exited.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        if self._pump is not None:
            self._pump.cancel()
            await asyncio.gather(self._pump, return_exceptions=True)
        self._pump = None
        if self._model_log is not None:
            self._model_log.close()
            self._model_log = None
        self.process = None
        self.loading_started_at = None
        self.memory_plan = None
        self.gpu_memory = {'available': False}

    async def close(self):
        async with self.lock:
            await self._close()

    async def release_if_idle(self, timeout, is_idle):
        if self.lock.locked():
            return False
        async with self.lock:
            if self.alive and is_idle() and time.monotonic() - self.last_used >= timeout:
                await self._close()
                return True
        return False
