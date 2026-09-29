import asyncio
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Set mock mode before importing vstudio modules
os.environ["VSTUDIO_MOCK_MODE"] = "1"

from vstudio.config import settings
from vstudio.engine_manager import EngineManager, EngineState
from vstudio.task_queue import TaskQueue, TaskStatus, VideoTask
from vstudio.server import app
from fastapi.testclient import TestClient


class TestP0Roadmap(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="vstudio_test_")
        self.storage_file = Path(self.test_dir) / "tasks.json"
        self.data_dir = Path(self.test_dir) / "data"
        self.outputs_dir = Path(self.test_dir) / "outputs"

        settings.mock_mode = True
        settings.data_root = str(self.data_dir)
        settings.outputs_dir = str(self.outputs_dir)

        self.queue = TaskQueue(self.storage_file)
        self.engine = EngineManager(self.queue)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    async def asyncTearDown(self):
        await self.engine.stop_background_loops()
        if self.engine.current_task_id:
            await self.engine.cancel_task(self.engine.current_task_id)

    # ==========================================
    # P0-1: 修复队列卡住 (Queue Stalling Fixes)
    # ==========================================

    async def test_p0_1_sequential_tasks_completion(self):
        """验收标准: 连续提交 3 个任务，全部按顺序完成，无卡死。"""
        await self.engine.start_background_loops()

        task1 = self.queue.add(VideoTask(prompt="Prompt 1 - sunny beach"))
        task2 = self.queue.add(VideoTask(prompt="Prompt 2 - snowy mountain"))
        task3 = self.queue.add(VideoTask(prompt="Prompt 3 - forest stream"))

        # Wait for all 3 tasks to complete (mock runner takes ~4s per task)
        max_wait = 30
        start = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start < max_wait:
            t1 = self.queue.get(task1.task_id)
            t2 = self.queue.get(task2.task_id)
            t3 = self.queue.get(task3.task_id)

            if (t1.status == TaskStatus.COMPLETED and
                t2.status == TaskStatus.COMPLETED and
                t3.status == TaskStatus.COMPLETED):
                break
            await asyncio.sleep(0.5)

        t1 = self.queue.get(task1.task_id)
        t2 = self.queue.get(task2.task_id)
        t3 = self.queue.get(task3.task_id)

        self.assertEqual(t1.status, TaskStatus.COMPLETED)
        self.assertEqual(t2.status, TaskStatus.COMPLETED)
        self.assertEqual(t3.status, TaskStatus.COMPLETED)
        self.assertTrue(Path(t1.output_video_path).exists())
        self.assertTrue(Path(t2.output_video_path).exists())
        self.assertTrue(Path(t3.output_video_path).exists())
        self.assertLessEqual(t1.completed_at, t2.started_at)
        self.assertLessEqual(t2.completed_at, t3.started_at)
        self.assertEqual(self.engine.state, EngineState.IDLE)

    async def test_p0_1_fault_tolerance_continues_queue(self):
        """验收标准: 中间任务失败 (FAIL_TEST) 时，不阻塞后续任务，后续任务继续正常执行完成。"""
        await self.engine.start_background_loops()

        task1 = self.queue.add(VideoTask(prompt="Task 1 good"))
        task2 = self.queue.add(VideoTask(prompt="Task 2 FAIL_TEST"))
        task3 = self.queue.add(VideoTask(prompt="Task 3 good"))

        max_wait = 30
        start = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start < max_wait:
            t1 = self.queue.get(task1.task_id)
            t2 = self.queue.get(task2.task_id)
            t3 = self.queue.get(task3.task_id)

            if (t1.status == TaskStatus.COMPLETED and
                t2.status == TaskStatus.FAILED and
                t3.status == TaskStatus.COMPLETED):
                break
            await asyncio.sleep(0.5)

        t1 = self.queue.get(task1.task_id)
        t2 = self.queue.get(task2.task_id)
        t3 = self.queue.get(task3.task_id)

        self.assertEqual(t1.status, TaskStatus.COMPLETED)
        self.assertEqual(t2.status, TaskStatus.FAILED)
        self.assertIn("退出码 2", t2.error_message)
        self.assertEqual(t3.status, TaskStatus.COMPLETED)
        self.assertEqual(self.engine.state, EngineState.IDLE)

    def test_p0_1_restart_recovery_of_orphan_processing_tasks(self):
        """验收标准: 启动服务时，自动清理上次遗留的 PROCESSING 任务为 FAILED 并标明原因。"""
        raw_tasks = [
            {
                "task_id": "orphan-1",
                "prompt": "Orphaned task before crash",
                "status": "PROCESSING",
                "short_edge": 768,
                "aspect_ratio": "16:9",
                "duration_seconds": 4,
                "num_inference_steps": 50,
                "seed": 42,
                "created_at": 1000.0,
                "started_at": 1001.0,
            },
            {
                "task_id": "completed-1",
                "prompt": "Normal completed task",
                "status": "COMPLETED",
                "short_edge": 768,
                "aspect_ratio": "16:9",
                "duration_seconds": 4,
                "num_inference_steps": 50,
                "seed": 42,
                "created_at": 900.0,
                "started_at": 901.0,
                "completed_at": 950.0,
            }
        ]
        with open(self.storage_file, "w", encoding="utf-8") as f:
            json.dump(raw_tasks, f)

        # Load queue
        recovered_queue = TaskQueue(self.storage_file)
        orphan_task = recovered_queue.get("orphan-1")
        completed_task = recovered_queue.get("completed-1")

        self.assertIsNotNone(orphan_task)
        self.assertEqual(orphan_task.status, TaskStatus.FAILED)
        self.assertIn("服务异常中断或重启", orphan_task.error_message)
        self.assertEqual(completed_task.status, TaskStatus.COMPLETED)

    # ==============================================================
    # P0-2: 修复停止与清理逻辑 (Process Isolation & Cancellation Fixes)
    # ==============================================================

    async def test_p0_2_cancel_queued_task(self):
        """验收标准: 取消排队中的任务，状态变为 CANCELLED，不进入执行。"""
        task = self.queue.add(VideoTask(prompt="Queued task to cancel"))
        self.assertEqual(task.status, TaskStatus.QUEUED)

        success = await self.engine.cancel_task(task.task_id)
        self.assertTrue(success)

        updated_task = self.queue.get(task.task_id)
        self.assertEqual(updated_task.status, TaskStatus.CANCELLED)
        self.assertIn("取消", updated_task.error_message)

    async def test_p0_2_cancel_running_task_and_resume_next(self):
        """验收标准: 取消正在运行的任务，精准终止子进程组(PGID)，状态标为 CANCELLED，下一任务正常执行。"""
        await self.engine.start_background_loops()

        task1 = self.queue.add(VideoTask(prompt="Long running task to cancel", num_inference_steps=50))
        task2 = self.queue.add(VideoTask(prompt="Next normal task"))

        # Wait until task1 enters PROCESSING
        for _ in range(30):
            t1 = self.queue.get(task1.task_id)
            if t1 and t1.status == TaskStatus.PROCESSING and self.engine.current_pgid:
                break
            await asyncio.sleep(0.1)

        pgid_to_kill = self.engine.current_pgid
        self.assertIsNotNone(pgid_to_kill)

        # Cancel task1
        cancelled = await self.engine.cancel_task(task1.task_id)
        self.assertTrue(cancelled)

        # Verify task1 is marked CANCELLED
        t1 = self.queue.get(task1.task_id)
        self.assertEqual(t1.status, TaskStatus.CANCELLED)

        # Verify that process group no longer exists
        try:
            os.killpg(pgid_to_kill, 0)
            # If killpg succeeded, wait a tiny bit to confirm process is fully dead
            await asyncio.sleep(0.5)
            with self.assertRaises(ProcessLookupError):
                os.killpg(pgid_to_kill, 0)
        except ProcessLookupError:
            pass  # Expected: process group was terminated

        # Wait for task2 to complete smoothly
        for _ in range(30):
            t2 = self.queue.get(task2.task_id)
            if t2 and t2.status == TaskStatus.COMPLETED:
                break
            await asyncio.sleep(0.5)

        t2 = self.queue.get(task2.task_id)
        self.assertEqual(t2.status, TaskStatus.COMPLETED)
        self.assertEqual(self.engine.state, EngineState.IDLE)

    # ==============================================================
    # P0-3: 状态呈现与文档修正 (Status Reporting & Telemetry)
    # ==============================================================

    def test_p0_3_gpu_telemetry_fallback(self):
        """验收标准: 当 nvidia-smi 失败时，返回 available=False，提示 'GPU 状态不可用'，不崩溃。"""
        with patch("subprocess.check_output", side_effect=FileNotFoundError("nvidia-smi not found")):
            telemetry = self.engine.get_gpu_telemetry()
            self.assertFalse(telemetry["available"])
            self.assertEqual(telemetry["error"], "GPU 状态不可用")

    def test_p0_3_api_cancel_and_status(self):
        """验收标准: 鉴权拦截生效，登录成功后 API 接口正确响应创建、取消与删除。"""
        from vstudio.auth import auth_manager
        client = TestClient(app)

        # Ensure user exists for test
        if not auth_manager.get_user_by_username("majiale"):
            auth_manager.create_user("majiale", "majiale", is_admin=True)

        # 1. 未登录请求被 401 拦截
        unauth_resp = client.get("/api/tasks")
        self.assertEqual(unauth_resp.status_code, 401)

        # 2. 错误密码被拒绝
        bad_login = client.post("/api/auth/login", json={"username": "majiale", "password": "wrongpassword"})
        self.assertEqual(bad_login.status_code, 401)

        # 3. 正确密码登录成功并颁发 Cookie
        login_resp = client.post("/api/auth/login", json={"username": "majiale", "password": "majiale"})
        self.assertEqual(login_resp.status_code, 200)
        self.assertIn("vstudio_session", login_resp.cookies)

        # 4. 身份验证接口
        me_resp = client.get("/api/auth/me")
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.json()["user"]["username"], "majiale")

        # 5. 登录状态下创建任务
        create_resp = client.post("/api/tasks", json={"prompt": "Task for API test"})
        self.assertEqual(create_resp.status_code, 200)
        task_data = create_resp.json()
        task_id = task_data["task_id"]

        # 6. 取消排队任务
        resp = client.post(f"/api/tasks/{task_id}/cancel")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])

        # 7. 校验取消状态
        task_resp = client.get(f"/api/tasks/{task_id}")
        self.assertEqual(task_resp.status_code, 200)
        self.assertEqual(task_resp.json()["status"], "CANCELLED")

        # 8. 引擎状态检查（含模型加载反馈字段）
        resp_status = client.get("/api/engine/status")
        self.assertEqual(resp_status.status_code, 200)
        status_data = resp_status.json()
        self.assertIn("state", status_data)
        self.assertIn("gpu", status_data)
        self.assertIn("model_alive", status_data)
        self.assertIn("loading_started_at", status_data)
        self.assertIsNone(status_data["loading_started_at"])

        # 9. 删除已取消任务
        del_resp = client.delete(f"/api/tasks/{task_id}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertTrue(del_resp.json()["success"])
        self.assertEqual(client.get(f"/api/tasks/{task_id}").status_code, 404)

        # 10. 手动弹出模型：队列为空时允许（runtime 未启动，close 为空操作）
        resp = client.post("/api/engine/unload")
        self.assertEqual(resp.status_code, 200)

        # 11. 队列有任务时拒绝弹出，保护排队中的用户 (409)
        queued = client.post("/api/tasks", json={"prompt": "queued task blocks eject"}).json()
        resp = client.post("/api/engine/unload")
        self.assertEqual(resp.status_code, 409)
        client.delete(f"/api/tasks/{queued['task_id']}")

        # 12. 手动装入模型（patch 掉真实 sglang 启动，仅验证端点契约）
        from unittest.mock import AsyncMock
        from vstudio import server as server_module
        with patch.object(server_module.engine_manager, 'ensure_model_loaded', new=AsyncMock()):
            resp = client.post("/api/engine/load")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("state", resp.json()["status"])

        # 13. 时长/分辨率/宽高比范围校验（模型硬约束前移到 API 层）
        resp = client.post("/api/tasks", json={"prompt": "duration too short", "duration_seconds": 3})
        self.assertEqual(resp.status_code, 422)
        resp = client.post("/api/tasks", json={"prompt": "duration too long", "duration_seconds": 16})
        self.assertEqual(resp.status_code, 422)
        resp = client.post("/api/tasks", json={"prompt": "bad aspect ratio", "aspect_ratio": "7:5"})
        self.assertEqual(resp.status_code, 422)
        resp = client.post("/api/tasks", json={"prompt": "10s at 512P", "duration_seconds": 10, "short_edge": 512, "aspect_ratio": "4:3"})
        self.assertEqual(resp.status_code, 200)
        opened = resp.json()
        self.assertEqual(opened["duration_seconds"], 10)
        self.assertEqual(opened["short_edge"], 512)
        client.delete(f"/api/tasks/{opened['task_id']}")

        # 14. 登出
        logout_resp = client.post("/api/auth/logout")
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(client.get("/api/tasks").status_code, 401)




if __name__ == "__main__":
    unittest.main()
