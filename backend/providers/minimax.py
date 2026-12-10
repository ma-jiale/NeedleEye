import base64
import os
import secrets
import time
from io import BytesIO
from urllib.parse import quote, urlsplit

import httpx
from PIL import Image

from ..ref2va import Ref2VASettings
from .base import Generation, ProviderError


def reference_uri(path, byte_budget):
    data = path.read_bytes()
    if len(data) > byte_budget:
        with Image.open(BytesIO(data)) as source:
            image = source.copy()
        image.info.clear()
        while len(data) > byte_budget:
            scale = min(0.9, (byte_budget / len(data)) ** 0.5)
            size = tuple(max(1, int(side * scale)) for side in image.size)
            image = image.resize(size, Image.Resampling.LANCZOS)
            buffer = BytesIO()
            image.save(buffer, format="PNG", optimize=True)
            data = buffer.getvalue()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


class MiniMaxRef2VAProvider:
    def __init__(self, *, transport=None):
        self.transport = transport

    def generate(self, job: Generation) -> None:
        base = os.getenv("MINIMAX_BASE_URL", "").strip().rstrip("/")
        if urlsplit(base).scheme not in ("http", "https") or not urlsplit(base).hostname:
            raise ProviderError("请在 .env 中设置本地视频服务的 MINIMAX_BASE_URL，包括协议和端口。")

        # Reserve room for Base64 expansion and JSON under a conservative 1 MiB target.
        byte_budget = 700_000 // max(1, len(job.references))
        conditions = []
        for _, path in job.references:
            conditions.append({"type": "image", "role": "reference", "uri": reference_uri(path, byte_budget)})
        settings = Ref2VASettings.model_validate(job.params)
        payload = {
            "model": "MiniMax/MiniMax-H3", "task": "ref2va", "prompt": job.prompt,
            "conditions": conditions,
            "target": {"short_edge": settings.short_edge, "aspect_ratio": settings.aspect_ratio,
                       "duration_seconds": settings.duration},
            "num_inference_steps": settings.steps, "num_outputs_per_prompt": 1,
            "seed": int(settings.seed) if settings.seed is not None else secrets.randbits(63),
            "quality": settings.quality, "reference_resize_mode": settings.reference_resize_mode,
            "flow_shift": settings.flow_shift, "audio_flow_shift": settings.audio_flow_shift,
            "imgvid_cond_noise_aug_for_inference": settings.imgvid_cond_noise_aug_for_inference,
        }
        with httpx.Client(transport=self.transport, timeout=120, trust_env=False) as client:
            jobs_url = base + "/v1/videos"
            response = client.post(jobs_url, json=payload)
            if response.status_code == 413:
                raise ProviderError("MiniMax 网关拒绝了过大的生成请求（HTTP 413）。请减少参考图或缩短提示词。")
            response.raise_for_status()
            job_url = jobs_url + "/" + quote(response.json()["id"], safe="")
            deadline = time.monotonic() + 7200
            while time.monotonic() < deadline:
                response = client.get(job_url)
                response.raise_for_status()
                status = response.json()["status"]
                if status == "completed":
                    break
                if status not in ("queued", "pending", "in_progress", "running"):
                    raise ProviderError(f"MiniMax 视频任务未完成（{status}）。")
                time.sleep(3)
            else:
                raise ProviderError("等待 MiniMax 视频生成超时。")
            with client.stream("GET", job_url + "/content") as response:
                response.raise_for_status()
                with job.output.open("wb") as stream:
                    for chunk in response.iter_bytes():
                        stream.write(chunk)
