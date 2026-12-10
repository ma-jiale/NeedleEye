import base64
import os
from contextlib import ExitStack
from urllib.parse import urlsplit

import httpx

from .base import Generation, ProviderError


def setting(name: str):
    value = os.getenv(name)
    if not value:
        raise ProviderError(f"缺少 {name}，请在项目 .env 中配置并重启服务。")
    return value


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
    def __init__(self, *, transport=None):
        self.transport = transport

    def generate(self, job: Generation) -> None:
        with httpx.Client(transport=self.transport, timeout=120) as client:
            self.image(client, job)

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
