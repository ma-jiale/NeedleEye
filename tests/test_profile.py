import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["VSTUDIO_MOCK_MODE"] = "1"

from PIL import Image
from fastapi.testclient import TestClient

from vstudio.config import settings
from vstudio.auth import AuthManager
from vstudio import server as server_module


def picture(fmt="PNG", size=(200, 100)):
    buf = io.BytesIO()
    Image.new("RGB", size, (40, 120, 200)).save(buf, format=fmt)
    return buf.getvalue()


class ProfileApiTests(unittest.TestCase):
    """个人设置：昵称 / 修改密码 / 头像上传与移除。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="vstudio_profile_")
        self.data_patcher = patch.object(settings, "data_root", self.tmp.name)
        self.data_patcher.start()

        # 临时用户库，避免污染真实账号
        self.auth = AuthManager(db_path=str(Path(self.tmp.name) / "auth.db"))
        self.auth.create_user("alice", "secret123")
        self.auth_patcher = patch.object(server_module, "auth_manager", self.auth)
        self.auth_patcher.start()

        self.client = TestClient(server_module.app)

    def tearDown(self):
        self.auth_patcher.stop()
        self.data_patcher.stop()
        self.tmp.cleanup()

    def login(self, client=None, password="secret123"):
        client = client or self.client
        resp = client.post("/api/auth/login",
                           json={"username": "alice", "password": password})
        self.assertEqual(resp.status_code, 200)
        return resp

    def test_nickname_flow(self):
        # 登录响应带 nickname 与 has_avatar 字段
        data = self.login().json()
        self.assertEqual(data["user"]["nickname"], "alice")
        self.assertFalse(data["user"]["has_avatar"])

        # 修改昵称（含首尾空白裁剪与中文）
        resp = self.client.post("/api/auth/nickname", json={"nickname": "  爱丽丝  "})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["user"]["nickname"], "爱丽丝")
        self.assertEqual(self.client.get("/api/auth/me").json()["user"]["nickname"], "爱丽丝")

        # 空昵称与超长昵称被拒绝
        self.assertEqual(
            self.client.post("/api/auth/nickname", json={"nickname": "   "}).status_code, 400)
        self.assertEqual(
            self.client.post("/api/auth/nickname", json={"nickname": "x" * 31}).status_code, 400)

    def test_password_change_revokes_other_sessions_only(self):
        self.login()

        # 另一台设备也已登录
        other = TestClient(server_module.app)
        self.login(other)
        self.assertEqual(other.get("/api/auth/me").status_code, 200)

        # 原密码错误 / 新密码过短 → 400
        resp = self.client.post("/api/auth/password",
                                json={"old_password": "wrong", "new_password": "newpass1"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/auth/password",
                                json={"old_password": "secret123", "new_password": "123"})
        self.assertEqual(resp.status_code, 400)
        # 此时其它会话不受影响
        self.assertEqual(other.get("/api/auth/me").status_code, 200)

        # 正确修改 → 当前会话保留，其它会话被吊销
        resp = self.client.post("/api/auth/password",
                                json={"old_password": "secret123", "new_password": "newpass1"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)

        # 新密码可登录，旧密码失效
        self.login(password="newpass1")
        resp = self.client.post("/api/auth/login",
                                json={"username": "alice", "password": "secret123"})
        self.assertEqual(resp.status_code, 401)

    def test_avatar_upload_read_and_remove(self):
        self.login()

        # 未上传时 404
        self.assertEqual(self.client.get("/api/auth/avatar").status_code, 404)

        # 上传 PNG，服务端裁剪为 256 方形
        resp = self.client.post("/api/auth/avatar",
                                files={"avatar": ("a.png", picture(), "image/png")})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["user"]["has_avatar"])
        with Image.open(io.BytesIO(self.client.get("/api/auth/avatar").content)) as img:
            self.assertEqual(img.size, (256, 256))

        # me 接口同步反映 has_avatar
        self.assertTrue(self.client.get("/api/auth/me").json()["user"]["has_avatar"])

        # 非法内容被拒绝
        resp = self.client.post("/api/auth/avatar",
                                files={"avatar": ("b.png", b"not an image", "image/png")})
        self.assertEqual(resp.status_code, 400)

        # 移除头像 → 404 + has_avatar False
        resp = self.client.delete("/api/auth/avatar")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["user"]["has_avatar"])
        self.assertEqual(self.client.get("/api/auth/avatar").status_code, 404)

    def test_profile_endpoints_require_login(self):
        anon = TestClient(server_module.app)
        self.assertEqual(anon.post("/api/auth/nickname", json={"nickname": "x"}).status_code, 401)
        self.assertEqual(anon.post("/api/auth/password",
                                  json={"old_password": "a", "new_password": "bbbbbb"}).status_code, 401)
        self.assertEqual(anon.post("/api/auth/avatar",
                                  files={"avatar": ("a.png", picture(), "image/png")}).status_code, 401)
        self.assertEqual(anon.delete("/api/auth/avatar").status_code, 401)
        self.assertEqual(anon.get("/api/auth/avatar").status_code, 401)


if __name__ == "__main__":
    unittest.main()
