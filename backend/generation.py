import subprocess
from pathlib import Path

import httpx
from fastapi import HTTPException
from PIL import Image

from .database import transaction
from .graph import editable_inputs, lookup, new_id
from .ref2va import validate_settings
from .media import make_thumbnail, video_preview
from .providers.base import BaseGenerator, Generation, ProviderError


def queue_generation(db, workspace: Path, pid, nid):
    node = lookup(db, "nodes", nid, pid)
    editable_inputs(node)
    if node["node_type"] == "source_image":
        raise HTTPException(422, "素材图片节点请使用上传。")
    if not node["prompt"].strip():
        raise HTTPException(422, "请输入提示词。")
    refs = []
    for row in db.execute("""
        SELECT e.port_type, a.media_type, a.file_path, a.last_frame_path
        FROM edges e JOIN nodes n ON n.id=e.source_node_id JOIN assets a ON a.id=n.asset_id
        WHERE e.target_node_id=? ORDER BY e.rowid
    """, (nid,)):
        url = row["last_frame_path"] if row["media_type"] == "video" else row["file_path"]
        if not url or not url.startswith(f"/media/project_{pid}/assets/"):
            raise HTTPException(409, "节点缺少可用的参考图。")
        path = (workspace / url.removeprefix("/media/")).resolve()
        if not path.is_relative_to(workspace.resolve()) or not path.is_file():
            raise HTTPException(409, "参考图文件不存在。")
        refs.append((row["port_type"], path))
    params = node["params_json"]
    video = node["node_type"] == "gen_video"
    if node["provider"] == "minimax_ref2va":
        if not 1 <= len(refs) <= 9:
            raise HTTPException(422, "MiniMax 需要 1 到 9 张参考图。")
        params = validate_settings(params)
    elif video:
        if params.get("video_mode", "frames") == "frames" and not refs:
            raise HTTPException(422, "请连接首帧或尾帧图片。")
        duration = params.get("duration", 5)
        if type(duration) is not int or duration < 1:
            raise HTTPException(422, "视频时长须为正整数。")
    suffix = ".mp4" if video else ".png"
    output = (workspace / f"project_{pid}" / "assets" / (new_id() + suffix)).resolve()
    db.execute("UPDATE nodes SET status='QUEUED',error_msg=NULL WHERE id=?", (nid,))
    return lookup(db, "nodes", nid, pid), Generation(node["prompt"], params, refs, output)


def execute_generation(database, pid, nid, job: Generation, provider: BaseGenerator, changed):
    with transaction(database, write=True) as db:
        db.execute("UPDATE nodes SET status='RUNNING' WHERE id=? AND status='QUEUED'", (nid,))
        running = lookup(db, "nodes", nid, pid)
    changed(pid, running)
    output = job.output
    asset_id = output.stem
    thumb = output.parents[1] / "thumbs" / (asset_id + ".webp")
    video = output.suffix == ".mp4"
    frame = output.with_name(asset_id + "_last.png") if video else None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        provider.generate(job)
        if frame:
            width, height = video_preview(output, frame, thumb)
        else:
            with Image.open(output) as image:
                if image.format != "PNG":
                    raise ProviderError("生成服务未输出 PNG 图片。")
                image.load()
                width, height = image.size
                make_thumbnail(image, thumb)

        def url(path):
            return f"/media/project_{pid}/{path.parent.name}/{path.name}"

        with transaction(database, write=True) as db:
            db.execute("INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)",
                       (asset_id, pid, "video" if video else "image", url(output),
                        url(thumb), url(frame) if frame else None, width, height))
            db.execute("UPDATE nodes SET status='SUCCEEDED',asset_id=?,error_msg=NULL WHERE id=?",
                       (asset_id, nid))
            node = lookup(db, "nodes", nid, pid)
    except Exception as exc:
        for path in (output, thumb, frame):
            if path:
                path.unlink(missing_ok=True)
        if isinstance(exc, ProviderError):
            message = str(exc)
        elif isinstance(exc, httpx.HTTPStatusError):
            message = f"外部服务返回 HTTP {exc.response.status_code}，请检查凭据、模型和参数。"
        elif isinstance(exc, (subprocess.TimeoutExpired, httpx.TimeoutException)):
            message = "调用生成服务超时。"
        elif isinstance(exc, FileNotFoundError) and frame:
            message = "视频文件或 FFmpeg 不可用，请检查 FFMPEG_BINARY。"
        else:
            message = f"生成或媒体处理失败（{type(exc).__name__}）。"
        with transaction(database, write=True) as db:
            db.execute("UPDATE nodes SET status='FAILED',error_msg=? WHERE id=?", (message, nid))
            node = lookup(db, "nodes", nid, pid)
    changed(pid, node)
