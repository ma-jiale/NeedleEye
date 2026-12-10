import base64
import os
import secrets
import time
from urllib.parse import quote, urlsplit

import httpx

from ..ref2va import Ref2VASettings
from .base import Generation, ProviderError


class MiniMaxRef2VAProvider:
    def __init__(self, *, transport=None):
        self.transport = transport

    def generate(self, job: Generation) -> None:
        base = os.getenv("MOTIONAPI_BASE_URL", "https://ixd.sjtu.edu.cn/motionAPI").rstrip("/")
        username = os.getenv("MOTIONAPI_USERNAME")
        password = os.getenv("MOTIONAPI_PASSWORD")
        if not username or not password:
            raise ProviderError("请在 NeedleEye 的 .env 中配置 MOTIONAPI_USERNAME 和 MOTIONAPI_PASSWORD。")
        if urlsplit(base).scheme != "https":
            raise ProviderError("MotionAPI 地址须使用 HTTPS。")

        # NeedleEye normalizes uploaded images and extracted last frames to PNG.
        conditions = []
        for _, path in job.references:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            conditions.append({"type": "image", "role": "reference", "uri": "data:image/png;base64," + encoded})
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
        with httpx.Client(auth=(username, password), transport=self.transport, timeout=120) as client:
            jobs_url = base + "/v1/videos"
            response = client.post(jobs_url, json=payload)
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
