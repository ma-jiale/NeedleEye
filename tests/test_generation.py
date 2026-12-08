# Protect the generation pipeline against lost references and incorrect retry state.
import base64
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import httpx
import imageio_ffmpeg
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app
from backend.providers import codex_cli
from backend.providers.base import Generation, ProviderError
from backend.providers.codex_cli import CodexProvider
from backend.providers.external_api import ExternalAPIProvider


def png():
    data = BytesIO()
    Image.new("RGB", (48, 32), "teal").save(data, "PNG")
    return data.getvalue()


def test_pipeline(tmp_path, monkeypatch):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    monkeypatch.setenv("FFMPEG_BINARY", ffmpeg)
    monkeypatch.setenv("VIDEO_API_BASE_URL", "https://video.test/v3")
    monkeypatch.setenv("VIDEO_API_KEY", "test-key")
    monkeypatch.setenv("VIDEO_API_MODEL", "test-model")
    sample = tmp_path / "clip.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                    "color=blue:s=48x32:r=2:d=1", "-c:v", "mpeg4", str(sample)], check=True)
    calls = []
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))

    def exec_cli(args, **kwargs):
        assert args[1] == "exec" and args[-1] == "-" and "resume" not in args
        spec = json.loads(kwargs["input"].decode().split("\n", 1)[1])
        refs = spec["reference_images"]
        assert len(refs) == 1 and Path(refs[0]).is_absolute() and Path(refs[0]).is_file()
        assert args[args.index("--image") + 1] == refs[0]
        output = Path(spec["output_path"])
        assert output != Path(refs[0])
        calls.append((refs[0], output))
        session = str(uuid4())
        cache = tmp_path / "codex-home" / "generated_images" / session
        cache.mkdir(parents=True)
        (cache / "shot.png").write_bytes(png())
        kwargs["stdout"].write(json.dumps({"type":"thread.started", "thread_id":session}).encode() + b"\n")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(codex_cli, "subprocess", SimpleNamespace(run=exec_cli, DEVNULL=subprocess.DEVNULL))
    submitted = []
    def transport(request):
        if request.url.host == "cdn.test":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=sample.read_bytes())
        assert request.headers["Authorization"] == "Bearer test-key"
        if request.method == "POST":
            assert request.url.path.endswith("/contents/generations/tasks")
            submitted.append(json.loads(request.content))
            return httpx.Response(200, json={"id": "shot"})
        return httpx.Response(200, json={"status":"succeeded", "content":{"video_url":"https://cdn.test/clip"}})

    video = ExternalAPIProvider(transport=httpx.MockTransport(transport))
    app = create_app(tmp_path, providers={"codex": CodexProvider(), "video_api": video})
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name":"Film"}).json()["id"]
        root = "/api/projects/" + pid
        def node(kind, **kwargs):
            result = client.post(root + "/nodes", json={"node_type": kind, **kwargs})
            assert result.status_code == 201
            return result.json()["id"]
        def connect(source, target, port):
            result = client.post(root + "/edges", json={"source_node_id":source, "target_node_id":target, "port_type":port})
            assert result.status_code == 201
        def generate(nid):
            url = root + "/nodes/" + nid
            assert client.post(url + "/generate", json={"prompt":"A film still"}).status_code == 202
            result = client.get(url).json()
            assert result["status"] == "SUCCEEDED", result["error_msg"]
            return result["asset_id"]

        source = node("source_image")
        client.post(root + "/nodes/" + source + "/upload", files={"file":("still.png",png())}).raise_for_status()
        image = node("gen_image")
        connect(source, image, "ref_image")
        with client.websocket_connect("/ws/projects/" + pid) as ws:
            generate(image)
            assert [ws.receive_json()["node"]["status"] for _ in range(3)] == ["QUEUED","RUNNING","SUCCEEDED"]
        fork = client.post(root + "/nodes/" + image + "/fork").json()["id"]
        generate(fork)
        assert calls[0][0] == calls[1][0] and calls[0][1] != calls[1][1]
        motion = node("gen_video")
        connect(fork, motion, "start_frame")
        connect(image, motion, "end_frame")
        asset_id = generate(motion)
        payload = submitted[0]["content"]
        assert [item["role"] for item in payload[1:]] == ["first_frame","last_frame"]
        assert all(item["image_url"]["url"].startswith("data:image/png;base64,") for item in payload[1:])
        asset = next(a for a in client.get(root).json()["assets"] if a["id"] == asset_id)
        assert client.get(asset["file_path"]).content == sample.read_bytes()
        assert client.get(asset["thumb_path"]).headers["content-type"] == "image/webp"
        downstream = node("gen_image")
        connect(motion, downstream, "ref_image")
        generate(downstream)
        assert Path(calls[-1][0]).name == Path(asset["last_frame_path"]).name
        generate(node("gen_video",params_json={"video_mode":"text"}))
        assert [item["type"] for item in submitted[-1]["content"]] == ["text"]


def test_external_images(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGE_API_KEY", "test")
    monkeypatch.setenv("IMAGE_API_BASE_URL", "https://image.test/v1")
    output = tmp_path / "image.png"
    ref = tmp_path / "ref.png"
    ref.write_bytes(png())
    paths = []
    def respond(request):
        paths.append(request.url.path)
        if request.url.path.endswith("edits"):
            assert b'name="image[]"' in request.content and png() in request.content
        return httpx.Response(200, json={"data":[{"b64_json":base64.b64encode(png()).decode()}]})
    adapter = ExternalAPIProvider(transport=httpx.MockTransport(respond))
    for references in ([], [("ref_image",ref)]):
        adapter.generate(Generation("test", {}, references, output))
        assert output.read_bytes() == png()
    assert paths == ["/v1/images/generations","/v1/images/edits"]


def test_busy_failure_and_retry(tmp_path):
    started, release = Event(), Event()
    class Runner:
        def generate(self, job):
            job.output.write_bytes(b"incomplete")
            if not started.is_set():
                started.set()
                assert release.wait(10)
                raise ProviderError("temporary failure")
            job.output.write_bytes(png())

    with TestClient(create_app(tmp_path, providers={"codex":Runner()})) as client:
        root = "/api/projects/" + client.post("/api/projects",json={"name":"Film"}).json()["id"]
        nid = client.post(root+"/nodes",json={"node_type":"gen_image","prompt":"shot"}).json()["id"]
        url = root + "/nodes/" + nid
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(client.post, url+"/generate", json={})
            try:
                assert started.wait(5)
                assert client.post(url+"/generate",json={}).status_code == 409
                assert client.delete(url).status_code == 409
                assert client.delete(root).status_code == 409
            finally:
                release.set()
            assert future.result().status_code == 202
        assert client.get(url).json()["error_msg"] == "temporary failure"
        assert not list(tmp_path.rglob("*.png"))
        client.post(url+"/generate",json={}).raise_for_status()
        assert client.get(url).json()["status"] == "SUCCEEDED"
        assert client.post(url+"/generate",json={}).status_code == 409
