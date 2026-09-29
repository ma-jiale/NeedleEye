import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from vstudio.resident_runtime import ResidentRuntime
from vstudio.task_queue import VideoTask


class FakeRuntime(ResidentRuntime):
    def __init__(self):
        super().__init__()
        self.running = False
        self.starts = 0
        self.stops = 0

    @property
    def alive(self):
        return self.running

    async def _ensure_ready(self, client):
        if not self.running:
            self.starts += 1
            self.running = True
        # Mirror the real class: loading_started_at is set once the server starts.
        self.loading_started_at = time.time()

    async def _close(self):
        self.running = False
        self.stops += 1
        self.loading_started_at = None


class ResidentTests(unittest.IsolatedAsyncioTestCase):
    async def test_reuse_idle_release_and_wake(self):
        runtime = FakeRuntime()
        requests = []
        def handle(request):
            requests.append(request)
            if request.method == 'POST':
                return httpx.Response(200, json={'id': 'test'})
            if request.url.path.endswith('/content'):
                return httpx.Response(200, content=b'video' * 2000)
            return httpx.Response(200, json={'status': 'completed'})
        client = httpx.AsyncClient
        def factory(**kwargs):
            return client(**kwargs, transport=httpx.MockTransport(handle))
        with tempfile.TemporaryDirectory() as root, patch('vstudio.resident_runtime.httpx.AsyncClient', factory):
            root = Path(root)
            task = VideoTask(prompt='test')
            for i in range(2):
                await runtime.generate(task, root/f'{i}.mp4', root/f'{i}.log', lambda: None)
                self.assertEqual((root/f'{i}.mp4').stat().st_size, 10000)
            self.assertEqual(runtime.starts, 1)
            self.assertFalse(await runtime.release_if_idle(1800, lambda: True))
            runtime.last_used = time.monotonic() - 1801
            self.assertFalse(await runtime.release_if_idle(1800, lambda: False))
            async with runtime.lock:
                self.assertFalse(await runtime.release_if_idle(1800, lambda: True))
            self.assertTrue(await runtime.release_if_idle(1800, lambda: True))
            await runtime.generate(task, root/'3.mp4', root/'3.log', lambda: None)
            self.assertEqual(runtime.starts, 2)
        import json
        payload = json.loads(requests[0].content)
        self.assertEqual(payload['target']['short_edge'], 768)
        self.assertEqual(payload['task'], 't2va')

    async def test_cancellation_closes_server_before_unlock(self):
        runtime = FakeRuntime()
        entered = asyncio.Event()
        async def handle(request):
            entered.set()
            await asyncio.Event().wait()
        client = httpx.AsyncClient
        with tempfile.TemporaryDirectory() as root, patch('vstudio.resident_runtime.httpx.AsyncClient',
                lambda **kw: client(**kw, transport=httpx.MockTransport(handle))):
            request = asyncio.create_task(runtime.generate(VideoTask(prompt='test'),
                Path(root)/'out.mp4', Path(root)/'log', lambda: None))
            await asyncio.wait_for(entered.wait(), 2)
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
            self.assertFalse(runtime.alive)
            self.assertFalse(runtime.lock.locked())
            self.assertEqual(runtime.stops, 1)

    async def test_failed_job_discards_server(self):
        runtime = FakeRuntime()
        client = httpx.AsyncClient
        def handle(request):
            return httpx.Response(200,json={'id':'test'} if request.method == 'POST' else
                {'status':'failed','error':{'message':'OOM'}})
        with tempfile.TemporaryDirectory() as root, patch('vstudio.resident_runtime.httpx.AsyncClient',
                lambda **kw: client(**kw, transport=httpx.MockTransport(handle))):
            with self.assertRaisesRegex(RuntimeError, 'OOM'):
                await runtime.generate(VideoTask(prompt='test'),Path(root)/'out.mp4',Path(root)/'log',lambda:None)
            self.assertFalse(runtime.alive)
            self.assertFalse((Path(root)/'out.mp4').exists())

    async def test_warmup_is_idempotent_manual_load(self):
        """warmup loads the server once and can be called repeatedly (manual load button)."""
        runtime = FakeRuntime()
        await runtime.warmup()
        await runtime.warmup()
        self.assertEqual(runtime.starts, 1)
        self.assertTrue(runtime.alive)
        self.assertIsNotNone(runtime.loading_started_at)
        await runtime.close()
        self.assertFalse(runtime.alive)

class ManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_manager_reuses_runtime_and_continues_after_failure(self):
        from vstudio.engine_manager import EngineManager, EngineState
        from vstudio.task_queue import TaskQueue, TaskStatus
        from vstudio.config import settings
        class Runtime(FakeRuntime):
            async def generate(self, task, output, log, ready):
                await self._ensure_ready(None)
                ready()
                if task.prompt == 'fail':
                    await self._close()
                    raise RuntimeError('test failure')
                output.write_bytes(b'video' * 2000)
        with tempfile.TemporaryDirectory() as root, \
             patch.object(settings, 'data_root', root), \
             patch.object(settings, 'engine_mode', 'server'), \
             patch.object(settings, 'mock_mode', False):
            queue = TaskQueue(Path(root)/'tasks.json')
            engine = EngineManager(queue)
            engine.runtime = Runtime()
            for prompt in ['first', 'second', 'fail', 'last']:
                task = queue.add(VideoTask(prompt=prompt))
                await engine._execute_task(task)
                self.assertEqual(task.status, TaskStatus.FAILED if prompt == 'fail' else TaskStatus.COMPLETED)
                self.assertFalse(engine._is_busy)
                self.assertIsNone(engine.current_task_id)
            self.assertEqual(engine.runtime.starts, 2)
            self.assertEqual(engine.state, EngineState.READY)

    async def test_manual_load_and_unload_state_transitions(self):
        """UI load button -> READY; UI eject button -> IDLE with model released."""
        from vstudio.engine_manager import EngineManager, EngineState
        from vstudio.task_queue import TaskQueue
        with tempfile.TemporaryDirectory() as root:
            engine = EngineManager(TaskQueue(Path(root) / 'tasks.json'))
            engine.runtime = FakeRuntime()
            await engine.ensure_model_loaded()
            self.assertEqual(engine.state, EngineState.READY)
            self.assertTrue(engine.runtime.alive)
            self.assertIsNone(engine.last_model_error)
            await engine.unload_model()
            self.assertEqual(engine.state, EngineState.IDLE)
            self.assertFalse(engine.runtime.alive)

    async def test_manual_load_failure_reports_error(self):
        """A failed manual load must fall back to IDLE and surface the reason."""
        from vstudio.engine_manager import EngineManager, EngineState
        from vstudio.task_queue import TaskQueue

        class BrokenRuntime(FakeRuntime):
            async def _ensure_ready(self, client):
                raise RuntimeError('weights unavailable')

        with tempfile.TemporaryDirectory() as root:
            engine = EngineManager(TaskQueue(Path(root) / 'tasks.json'))
            engine.runtime = BrokenRuntime()
            await engine.ensure_model_loaded()
            self.assertEqual(engine.state, EngineState.IDLE)
            self.assertIn('weights unavailable', engine.last_model_error)
