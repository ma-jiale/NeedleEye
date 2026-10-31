"""Size H3 residency from checkpoint headers and measured, per-workload peaks.

No torch import or tensor reads in the web process. GPU values are MiB, matching
nvidia-smi. The budget is advisory on a GPU shared with unrelated processes.
"""
import hashlib
from importlib.metadata import version
import json
import logging
import math
import os
import re
import struct
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from vstudio.config import settings

logger = logging.getLogger("vstudio.memory")
MIB = 1024 ** 2
GIB = 1024 ** 3


@dataclass
class GPUReading:
    uuid: str
    total_mib: int
    used_mib: int
    free_mib: int
    own_mib: int = 0
    device_index: int = 0


def read_gpu(pgid=None):
    """Count only compute processes in the process group owned by this runtime."""
    output = subprocess.check_output([
        "nvidia-smi", "-i", settings.gpu_device,
        "--query-gpu=uuid,memory.total,memory.used,memory.free,index",
        "--format=csv,noheader,nounits"], text=True, timeout=3)
    rows = list(filter(None, output.strip().splitlines()))
    if len(rows) != 1:
        raise RuntimeError("自动显存配置需要明确选择一张 GPU")
    uuid, total, used, free, index = [p.strip() for p in rows[0].split(",")]
    reading = GPUReading(uuid, int(total), int(used), int(free), device_index=int(index))
    if pgid is not None:
        processes = subprocess.check_output([
            "nvidia-smi", "-i", uuid,
            "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            text=True, timeout=3)
        for row in processes.strip().splitlines():
            pid, memory = [p.strip() for p in row.split(",")]
            try:
                if os.getpgid(int(pid)) == pgid:
                    reading.own_mib += int(memory)
            except ProcessLookupError:
                continue
    return reading


def host_available_bytes():
    values = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, value = line.split(':', 1)
        values[key] = int(value.split()[0]) * 1024
    available = values['MemAvailable']
    # Respect limits on this cgroup and all its parents, not just host RAM.
    for line in Path('/proc/self/cgroup').read_text().splitlines():
        if line.startswith('0::'):
            group = Path('/sys/fs/cgroup') / line[3:].lstrip('/')
            while str(group).startswith('/sys/fs/cgroup'):
                try:
                    limit = (group / 'memory.max').read_text().strip()
                    if limit != 'max':
                        used = int((group / 'memory.current').read_text())
                        available = min(available, max(0, int(limit) - used))
                except FileNotFoundError:
                    pass
                if group == Path('/sys/fs/cgroup'):
                    break
                group = group.parent
    return available


@dataclass
class ModelLayout:
    fingerprint: str
    layers_mib: list
    total_weight_bytes: int

    def resident_mib(self, count):
        return sum(self.layers_mib[:count])


def inspect_weights(root):
    """Read only safetensors JSON headers, never the tensor payloads on SSD."""
    root = Path(root).resolve()
    variant = root / 'FL2VA' if (root / 'FL2VA').is_dir() else root
    layers = {}
    total = 0
    identity = [str(root), 'h3-memory-v1', version('sglang')]
    for component in ('transformer', 'text_encoder', 'video_vae', 'audio_vae'):
        files = sorted((variant / component).glob('*.safetensors'))
        if component == 'video_vae' and not files:
            files = sorted((variant / component / 'source').glob('*.safetensors'))
        if not files:
            raise ValueError(f'找不到 {component} 的 safetensors 权重清单')
        for file in files:
            stat = file.stat()
            identity.append((str(file.relative_to(root)), stat.st_size, stat.st_mtime_ns))
            with file.open('rb') as handle:
                header_size = struct.unpack('<Q', handle.read(8))[0]
                if not 2 <= header_size <= min(stat.st_size - 8, 64 * MIB):
                    raise ValueError(f'权重文件头无效：{file.name}')
                header = json.loads(handle.read(header_size))
            for name, tensor in header.items():
                if name == '__metadata__':
                    continue
                begin, end = tensor['data_offsets']
                if not 0 <= begin <= end <= stat.st_size - 8 - header_size:
                    raise ValueError(f'权重范围无效：{file.name}')
                total += end - begin
                match = re.match(r'(?:transformer_blocks|blocks)\.(\d+)\.', name)
                if component == 'transformer' and match:
                    index = int(match[1])
                    layers[index] = layers.get(index, 0) + end - begin
    if not layers or sorted(layers) != list(range(len(layers))):
        raise ValueError('无法识别连续的 DiT 主层，不能推算显存')
    digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
    return ModelLayout(digest, [layers[i] / MIB for i in range(len(layers))], total)


def workload_key(task):
    # Inference steps change runtime, but not tensor dimensions. Input type does.
    if task is None:
        return '768:16:9:4:0:0'
    return f'{task.short_edge}:{task.aspect_ratio}:{task.duration_seconds}:{int(bool(task.first_frame_id))}:{int(bool(task.last_frame_id))}'


def unmeasured_working_mib(task):
    if task is None:
        return settings.gpu_working_gib * 1024
    ratios = {'21:9': 21/9, '16:9': 16/9, '4:3': 4/3, '1:1': 1,
              '3:4': 4/3, '9:16': 16/9, 'auto': 21/9}
    volume = (task.short_edge / 768) ** 2 * (task.duration_seconds / 4)
    volume *= ratios.get(task.aspect_ratio, 21/9) / (16/9)
    return settings.gpu_working_gib * 1024 * max(1, volume)


@dataclass
class MemoryPlan:
    mode: str
    resident_layers: int
    total_layers: int
    layer_weights_mib: float
    working_mib: float
    margin_mib: float
    reserve_mib: float
    budget_mib: float
    expected_peak_mib: float
    free_mib: int
    gpu_uuid: str
    gpu_index: int
    profile_key: str
    measured: bool
    pin_cpu_memory: bool
    other_peak_mib: float = 0

    def peak_for(self, weight_mib):
        return max(self.working_mib + weight_mib, self.other_peak_mib) + self.margin_mib

    def to_dict(self):
        return asdict(self)


class MemoryPolicy:
    def __init__(self):
        self.layout = None

    @property
    def profile_file(self):
        return Path(settings.data_root) / 'memory-profiles.json'

    def profiles(self):
        try:
            data = json.loads(self.profile_file.read_text())
            if data.get('version') in (1, 2) and isinstance(data.get('profiles'), dict):
                return data['profiles']
        except (OSError, ValueError, AttributeError):
            pass
        return {}

    def key(self, task, gpu_uuid):
        return f'{self.layout.fingerprint}:{gpu_uuid}:{workload_key(task)}'

    def measurement(self, profile):
        """Return separate DiT working memory and the other-stage peak.

        Legacy working_mib was max(other_peak, dit_peak - resident weights).
        The recorded overall peak bounds the DiT peak, and legacy working_mib
        bounds the other peak. Those two bounds can be migrated separately.
        """
        if not isinstance(profile, dict):
            return None
        working = profile.get('working_mib')
        if not isinstance(working, (int, float)) or not math.isfinite(working) or working <= 0:
            return None
        if profile.get('measurement_model') == 'stage-max-v2':
            other = profile.get('other_peak_mib')
            if not isinstance(other, (int, float)) or not math.isfinite(other) or other < 0:
                return None
            return working, other
        peak = profile.get('peak_mib')
        count = profile.get('resident_layers')
        if (not isinstance(peak, (int, float)) or not math.isfinite(peak) or peak <= 0
                or not isinstance(count, int) or not 0 <= count <= len(self.layout.layers_mib)):
            return None
        return max(4096, peak - self.layout.resident_mib(count)), min(working, peak)

    def select(self, readings, task=None):
        if not readings or len({r.uuid for r in readings}) != 1:
            raise RuntimeError('GPU 显存遥测不可用或采样设备发生变化')
        if self.layout is None:
            self.layout = inspect_weights(settings.h3_root)
        if settings.gpu_memory_mode not in ('auto', 'fixed'):
            raise ValueError('VSTUDIO_GPU_MEMORY_MODE 必须为 auto 或 fixed')
        for value in (settings.gpu_reserve_gib, settings.gpu_working_gib,
                      settings.gpu_margin_gib, settings.host_reserve_gib):
            if not math.isfinite(value) or value <= 0:
                raise ValueError('显存和主机内存预算必须为正数')
        # Own allocations are reusable, not somebody else's free memory.
        capacity = min(r.free_mib + r.own_mib for r in readings)
        reserve = settings.gpu_reserve_gib * 1024
        budget = max(0, capacity - reserve)
        profile = self.profiles().get(self.key(task, readings[-1].uuid))
        working = unmeasured_working_mib(task)
        other_peak = 0
        measured = False
        measurement = self.measurement(profile)
        if measurement:
            working, other_peak = measurement
            measured = True
        margin = max(settings.gpu_margin_gib * 1024, max(working, other_peak) * 0.1)
        count = None
        choices = (range(len(self.layout.layers_mib), -1, -1) if settings.gpu_memory_mode == 'auto'
                   else [min(max(0, settings.dit_resident_layers), len(self.layout.layers_mib))])
        for n in choices:
            if max(working + self.layout.resident_mib(n), other_peak) + margin <= budget:
                count = n
                break
        if count is None:
            raise RuntimeError(f'可用显存不足：当前空闲 {min(r.free_mib for r in readings)/1024:.1f} GiB，'
                               f'需保留 {reserve/1024:.1f} GiB 共用余量及视频计算空间，请稍后再试')
        weights = self.layout.resident_mib(count)
        return MemoryPlan(settings.gpu_memory_mode, count, len(self.layout.layers_mib),
                          weights, working, margin, reserve, budget, max(working + weights, other_peak) + margin,
                          readings[-1].free_mib, readings[-1].uuid, readings[-1].device_index,
                          self.key(task, readings[-1].uuid), measured,
                          settings.pin_cpu_memory, other_peak)

    def prepare(self, task=None, pgid=None):
        first = read_gpu(pgid)
        time.sleep(0.2)
        return self.select([first, read_gpu(pgid)], task)

    def check_host(self, loading=False):
        reserve = settings.host_reserve_gib * GIB
        # Host weights and loader staging can exceed checkpoint bytes; account
        # for both. This is a preflight estimate, not a hard RAM reservation.
        required = reserve + (self.layout.total_weight_bytes * 1.25 if loading else 0)
        available = host_available_bytes()
        if available < required:
            raise RuntimeError(f'主机内存不足：可用 {available/GIB:.1f} GiB，'
                               f'当前阶段预算需要 {required/GIB:.1f} GiB，请稍后再试')

    def record(self, task, plan, denoise_peak, other_peak):
        if not denoise_peak or not other_peak:
            return  # Never train the planner on missing or failed telemetry.
        working = max(4096, denoise_peak - plan.layer_weights_mib)
        profiles = self.profiles()
        previous = profiles.get(plan.profile_key, {})
        if not isinstance(previous, dict):
            previous = {}
        old_working, old_other = self.measurement(previous) or (0, 0)
        old_samples = previous.get('samples', 0)
        if not isinstance(old_samples, int) or old_samples < 0:
            old_samples = 0
        profiles[plan.profile_key] = {
            'working_mib': max(working, old_working),
            'other_peak_mib': max(other_peak, old_other),
            'denoise_peak_mib': denoise_peak,
            'measurement_model': 'stage-max-v2',
            'peak_mib': max(denoise_peak, other_peak),
            'resident_layers': plan.resident_layers,
            'task_id': task.task_id, 'updated_at': time.time(),
            'samples': old_samples + 1,
        }
        path = self.profile_file
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix('.tmp')
        partial.write_text(json.dumps({'version': 2, 'profiles': profiles}, ensure_ascii=False, indent=2))
        partial.replace(path)
