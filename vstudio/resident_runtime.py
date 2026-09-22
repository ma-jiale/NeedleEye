"""Private, serial SGLang server owned by this Studio process."""
import asyncio
import os
import signal
import socket
import time
from pathlib import Path

import httpx

from vstudio.config import settings


class ResidentRuntime:
    def __init__(self):
        self.process = None
        self.lock = asyncio.Lock()
        self.last_used = time.monotonic()
        # Epoch seconds when the serve process began loading; None when not loading/loaded.
        self.loading_started_at = None
        self._pump = None
        self._log = None

    @property
    def alive(self):
        return self.process is not None and self.process.returncode is None

    def command(self):
        return [f'{settings.h3_env}/bin/sglang', 'serve', '--model-type', 'diffusion',
                '--model-path', settings.h3_root, '--model-variant', 'fl2va',
                '--host', '127.0.0.1', '--port', str(settings.engine_port),
                '--num-gpus', '1', '--encoder-parallel', 'auto',
                '--performance-mode', 'memory',
                '--layerwise-offload-components', 'dit,text_encoder,vae',
                '--dit-offload-prefetch-size', '1', '--dit-layerwise-resident-layers', '4',
                '--layerwise-resident-layers', 'video_vae=36',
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
        return env

    async def _copy_logs(self, stream):
        while chunk := await stream.read(16384):
            if self._log is not None:
                self._log.write(chunk)
                self._log.flush()

    async def _ensure_ready(self, client):
        if self.process is not None and not self.alive:
            await self._close()
        if self.process is None:
            # Never attach to or terminate somebody else's server on this port.
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', settings.engine_port))
            self.process = await asyncio.create_subprocess_exec(
                *self.command(), env=self.environment(), start_new_session=True,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            self.loading_started_at = time.time()
            self._pump = asyncio.create_task(self._copy_logs(self.process.stdout))
        deadline = time.monotonic() + settings.model_start_timeout_seconds
        while time.monotonic() < deadline:
            if not self.alive:
                raise RuntimeError('模型服务启动失败，请查看任务日志')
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
        async with self.lock:
            with open(log, 'ab', buffering=0) as log_file:
                self._log = log_file
                try:
                    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{settings.engine_port}',
                                                 trust_env=False, timeout=30) as client:
                        await self._ensure_ready(client)
                        ready()
                        payload = dict(prompt=task.prompt, seconds=task.duration_seconds,
                                       seed=task.seed, num_inference_steps=task.num_inference_steps,
                                       task='t2va', conditions=[], target=dict(
                                           short_edge=task.short_edge, aspect_ratio=task.aspect_ratio,
                                           duration_seconds=task.duration_seconds))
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
                        finally:
                            partial.unlink(missing_ok=True)
                except BaseException:
                    # Includes cancellation/timeouts: don't reuse a server with unknown in-flight work.
                    await self._close()
                    raise
                finally:
                    self._log = None
                    self.last_used = time.monotonic()

    async def _close(self):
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
        self.process = None
        self.loading_started_at = None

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
