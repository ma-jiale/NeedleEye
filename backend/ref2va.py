"""Input contract for the image-reference MiniMax-H3 video node."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class Ref2VASettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    video_mode: Literal["ref2va"] = "ref2va"
    duration: float = Field(4, ge=4, le=15)
    aspect_ratio: Literal["auto", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"] = "16:9"
    short_edge: int = Field(480, gt=0)
    steps: int = Field(8, gt=0)
    seed: str | None = None
    quality: Literal["exact", "lossless", "high"] = "lossless"
    reference_resize_mode: Literal["match", "max", "diffusers"] = "match"
    flow_shift: float = Field(12, gt=0)
    audio_flow_shift: float = Field(3, gt=0)
    imgvid_cond_noise_aug_for_inference: float = Field(0.999, ge=0, le=1)

    @field_validator("seed", mode="before")
    @classmethod
    def seed_as_decimal(cls, value):
        # Keep 64-bit seeds lossless in SQLite JSON and JavaScript.
        if value is None or value == "":
            return None
        if type(value) is int:
            value = str(value)
        if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
            raise ValueError("种子须为非负整数")
        digits = value.lstrip("0") or "0"
        if len(digits) > 19 or int(digits) > 2**63 - 1:
            raise ValueError("种子最大值为 9223372036854775807")
        return digits


def validate_settings(params):
    try:
        return Ref2VASettings.model_validate(params).model_dump()
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        raise HTTPException(422, f"MiniMax 参数 {issue['loc'][0]} · {issue['msg']}") from exc
