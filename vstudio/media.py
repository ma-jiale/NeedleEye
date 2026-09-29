"""Validated private keyframe storage and canonical H3 request construction."""
import hashlib
import io
import re
import secrets
import warnings
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from vstudio.config import settings

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 16_000_000


def image_path(owner, image_id):
    if not re.fullmatch(r'[0-9a-f]{32}', image_id):
        raise ValueError('无效的图片编号')
    # No filenames or filesystem paths are accepted from clients.
    namespace = hashlib.sha256(owner.encode()).hexdigest()
    return Path(settings.data_root) / 'uploads' / namespace / f'{image_id}.png'


def save_image(owner, content):
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError('图片不能超过 15MB')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as source:
                if source.format not in {'PNG', 'JPEG', 'WEBP'}:
                    raise ValueError('仅支持 PNG、JPEG、WebP 图片')
                if getattr(source, 'n_frames', 1) != 1:
                    raise ValueError('请上传静态图片')
                if min(source.size) < 32 or max(source.size) > 8192 or source.width * source.height > MAX_PIXELS:
                    raise ValueError('图片边长需为 32–8192 像素，总像素不超过 1600 万')
                source.load()
                oriented = ImageOps.exif_transpose(source).convert('RGBA')
                clean = Image.new('RGB', oriented.size, 'white')
                clean.paste(oriented, mask=oriented.getchannel('A'))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError('图片无法解码或尺寸过大，请重新选择') from exc
    image_id = secrets.token_hex(16)
    path = image_path(owner, image_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    clean.save(path, format='PNG')
    return {'image_id': image_id, 'width': clean.width, 'height': clean.height}


MAX_AVATAR_BYTES = 5 * 1024 * 1024
AVATAR_SIZE = 256


def avatar_path(user_id):
    if not re.fullmatch(r'usr_[0-9a-f]{12}', user_id):
        raise ValueError('无效的用户标识')
    return Path(settings.data_root) / 'avatars' / f'{user_id}.png'


def save_avatar(user_id, content):
    """Validate an uploaded profile picture and store it as a square 256px PNG."""
    if len(content) > MAX_AVATAR_BYTES:
        raise ValueError('头像不能超过 5MB')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as source:
                if source.format not in {'PNG', 'JPEG', 'WEBP'}:
                    raise ValueError('仅支持 PNG、JPEG、WebP 图片')
                if getattr(source, 'n_frames', 1) != 1:
                    raise ValueError('请上传静态图片')
                if min(source.size) < 32 or max(source.size) > 8192 or source.width * source.height > MAX_PIXELS:
                    raise ValueError('图片边长需为 32–8192 像素，总像素不超过 1600 万')
                source.load()
                oriented = ImageOps.exif_transpose(source).convert('RGB')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError('图片无法解码或尺寸过大，请重新选择') from exc
    # Center-crop to a square, then downscale to the canonical avatar size.
    side = min(oriented.size)
    left = (oriented.width - side) // 2
    top = (oriented.height - side) // 2
    avatar = oriented.crop((left, top, left + side, top + side)).resize(
        (AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS)
    path = avatar_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    avatar.save(path, format='PNG')
    return {'width': AVATAR_SIZE, 'height': AVATAR_SIZE}


def h3_request(task):
    conditions = []
    for image_id, index in [(task.first_frame_id, 0), (task.last_frame_id, -1)]:
        if image_id:
            path = image_path(task.owner_id, image_id)
            if not path.is_file():
                raise ValueError('输入图片不存在，请重新上传')
            conditions.append(dict(type='image', role='keyframe', uri=str(path), frame_index=index))
    if task.last_frame_id and not task.first_frame_id:
        raise ValueError('添加尾帧前需要首帧')
    return dict(task='fl2va' if conditions else 't2va', conditions=conditions,
                target=dict(short_edge=task.short_edge, aspect_ratio=task.aspect_ratio,
                            duration_seconds=task.duration_seconds))
