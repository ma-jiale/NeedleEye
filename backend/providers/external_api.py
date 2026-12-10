import base64
import os
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlsplit

import httpx

from .base import Generation, ProviderError


def setting(name: str):
    value = os.getenv(name)
    if not value:
        raise ProviderError(f"缺少 {name}，请在项目 .env 中配置并重启服务。")
    return value


class AssetUploader(Protocol):
    def upload(self, client: httpx.Client, path: Path) -> str: ...


class RelayUploader:
    def upload(self, client: httpx.Client, path: Path) -> str:
        with path.open("rb") as stream:
            response = client.post(setting("ASSET_UPLOAD_URL"), files={"file": (path.name, stream, "image/png")})
        response.raise_for_status()
        url = response.json()["url"]
        if urlsplit(url).scheme != "https":
            raise ProviderError("上传服务须返回 HTTPS 素材地址。")
        return url


def download(client, url, output):
    if urlsplit(url).scheme != "https":
        raise ProviderError("生成服务须返回 HTTPS 下载地址。")
    # Signed media URLs are fetched without the provider's Authorization header.
    with client.stream("GET", url, follow_redirects=True) as response:
        response.raise_for_status()
        with output.open("wb") as stream:
            for chunk in response.iter_bytes():
                stream.write(chunk)


class ExternalAPIProvider:
    def __init__(self, *, uploader: AssetUploader | None = None, transport=None):
        self.uploader = uploader
        self.transport = transport

    def generate(self, job: Generation) -> None:
        with httpx.Client(transport=self.transport, timeout=120) as client:
            if job.output.suffix == ".png":
                self.image(client, job)
            else:
                self.video(client, job)

    def image(self, client, job):
        base = setting("IMAGE_API_BASE_URL").rstrip("/")
        headers = {"Authorization": "Bearer " + setting("IMAGE_API_KEY")}
        data = {"model": os.getenv("IMAGE_API_MODEL", "gpt-image-1"),
                "prompt": f"{job.prompt}\nAspect ratio: {job.params.get('aspect_ratio', '16:9')}",
                "size": "auto"}
        if job.references:
            with ExitStack() as stack:
                files = [("image[]", (p.name, stack.enter_context(p.open("rb")), "image/png"))
                         for _, p in job.references]
                response = client.post(base + "/images/edits", headers=headers, data=data, files=files)
        else:
            response = client.post(base + "/images/generations", headers=headers, json=data)
        response.raise_for_status()
        image = response.json()["data"][0]
        if image.get("b64_json"):
            job.output.write_bytes(base64.b64decode(image["b64_json"], validate=True))
        else:
            download(client, image["url"], job.output)

    def video(self, client, job):
        endpoint = setting("VIDEO_API_BASE_URL").rstrip("/") + "/contents/generations/tasks"
        headers = {"Authorization": "Bearer " + setting("VIDEO_API_KEY")}
        model = setting("VIDEO_API_MODEL")
        content = [{"type": "text", "text": job.prompt}]
        uploader = self.uploader or (RelayUploader() if os.getenv("ASSET_UPLOAD_URL") else None)
        if len(job.references) != 1 or job.references[0][0] != "start_frame":
            raise ProviderError("图生视频需要一张首帧图片。")
        path = job.references[0][1]
        url = (uploader.upload(client, path) if uploader else
               "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii"))
        content.append({"type": "image_url", "image_url": {"url": url}, "role": "first_frame"})
        response = client.post(endpoint, headers=headers, json={
            "model": model, "content": content, "duration": job.params.get("duration", 5)})
        response.raise_for_status()
        task_url = endpoint + "/" + quote(response.json()["id"], safe="")
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            poll = client.get(task_url, headers=headers)
            poll.raise_for_status()
            task = poll.json()
            if task["status"] == "succeeded":
                download(client, task["content"]["video_url"], job.output)
                return
            if task["status"] not in ("queued", "running", "pending"):
                raise ProviderError("视频服务返回失败或取消状态，请检查模型和输入参数。")
            time.sleep(2)
        raise ProviderError("等待视频生成结果超时。")
