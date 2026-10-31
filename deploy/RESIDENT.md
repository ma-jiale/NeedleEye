# Resident H3 runtime

Default: `ENGINE_MODE=server`, loopback port `30010`, idle timeout 1800 seconds.
The worker starts `sglang serve` on demand using the existing CUDA environment and
memory/offload options. `/health` must return 200 before a request is submitted.
H3 requests use canonical `task`, `conditions`, and `target` fields via
`POST /v1/videos`, poll `GET /v1/videos/{id}`, and download `/content`.
The H3 timing comes from `target.duration_seconds`; do not send fps or num_frames.

The server remains alive between jobs. Idle release uses a monotonic clock and
rechecks queue/busy state under the same lock used for generation. A running
request never times out just because the idle interval has passed.

Cancellation, a failed request, startup failure, or generation timeout closes the
owned process group before permitting another job. This intentionally causes the
next job to cold-start: the installed API does not establish safe in-flight
cancellation. No unrelated process is attached to or killed. An occupied server
port causes startup failure.

Startup timeout is 90 minutes, generation timeout 60 minutes. These are separate
from the idle release interval. Model logs are copied only into the current
job's log. Cold-start time is still expected on first use after release.

## Rollout

Never restart the existing Studio while it has a PROCESSING task. Wait for the
queue to drain. Restart Studio using `scripts/start-studio.sh`; no Nginx change
is required. Confirm two consecutive real jobs reuse the same server PID and
that the second log does not reload weights. Then verify idle shutdown and wake.
Mock tests do not prove real GPU model compatibility or memory release.

Rollback: after the current task finishes, restart Studio with `ENGINE_MODE=job`.
That restores per-job `sglang generate`; it does not retain a loaded model.

## 自动使用剩余显存

从 SSD 开始的流程：

1. 只读取权重文件头，统计 DiT 每层大小和全部权重体积，不在网关中读取张量。
2. 两次查询指定 GPU，取较低的可用空间。扣除 16 GiB 共用余量、视频计算空间和至少 4 GiB 估算误差后，计算能常驻的最大 DiT 层数。
3. 检查主机可用内存（含 cgroup 限制）：加载前需要容纳权重大小的 1.25 倍，并额外保留 32 GiB。预算不足则明确报错，避免开始漫长加载。
4. SGLang 从 SSD 加载权重，CPU 保留卸载的权重，GPU 按计算结果保留常驻层。默认不锁定大规模 CPU 内存。该设置允许系统回收/换页，但可能降低传输速度，不能保证避免所有主机内存压力。
5. 同一服务复用模型；编码、去噪、解码阶段继续使用 SGLang 自带的阶段释放机制。每个新任务先复查 GPU 和主机预算。预算缩小时在任务之间重载；空间增多时优先热态复用，不为了多放几层反复冷启动。
6. 每秒左右查询本服务进程组的显存，分别记录去噪和其他阶段峰值。成功保存成片后，按模型指纹、SGLang 版本、GPU、分辨率、画幅、时长、首尾帧类型保存 `memory-profiles.json`。后续冷加载采用实测预算。失败任务不用于学习。

规划公式（统一使用 MiB）：

```text
本服务可用容量 = min(每次采样的整卡空闲 + 本服务已占用)
去噪需求(层数) = 去噪计算空间 + 该层数的常驻权重
预计峰值(层数) = max(去噪需求, 其他阶段峰值) + 估算余量
允许的层数 = 预计峰值 + 共用余量 <= 本服务可用容量
```

首次遇到的任务默认以 32 GiB 去噪计算空间估算，大于 768p/4s 的任务按像素和时长保守放大。完成测量后，去噪计算空间取 `去噪峰值 - 常驻主层权重`，其他阶段峰值单独保留，两者分别估算后取最大值，避免把其他阶段峰值与 DiT 常驻权重重复相加。旧版记录按已记录的整体峰值和层数转换为两个阶段的保守上界。其他进程可随时申请显存，以上是规划预算，不是硬件显存预留。

| 环境变量 | 默认值 | 含义 |
| --- | --- | --- |
| `VSTUDIO_GPU_MEMORY_MODE` | `auto` | 自动计算；`fixed` 使用固定层数，仍检查预算 |
| `VSTUDIO_GPU_DEVICE` | 首个可见 GPU 或 `0` | 查询和运行使用同一张卡 |
| `VSTUDIO_GPU_RESERVE_GIB` | `16` | 给共用 GPU 保留的余量 |
| `VSTUDIO_GPU_WORKING_GIB` | `32` | 未测量任务的基础计算空间 |
| `VSTUDIO_GPU_MARGIN_GIB` | `4` | 估算误差余量下限 |
| `VSTUDIO_DIT_RESIDENT_LAYERS` | `4` | 固定模式的常驻层数 |
| `VSTUDIO_HOST_RESERVE_GIB` | `32` | 主机内存余量 |
| `VSTUDIO_PIN_CPU_MEMORY` | `0` | 是否启用 CPU 锁页权重 |

模型面板显示整卡剩余显存、本模型占用、本次采样峰值、常驻层数和共用余量。采样峰值可能漏掉小于采样间隔的瞬时尖峰。任务目录中的 `gpu-memory.json` 每约五次采样保存一次，保留异常退出前的观测值。

GPU UUID 用于核对设备和区分测量记录，传给当前 SGLang 的 `CUDA_VISIBLE_DEVICES` 使用 NVML 查询出的数字编号，因为这个版本的设备识别函数会对该值调用 `int()`。每次装入的完整引擎输出（包括手动装入）保存在 `DATA_ROOT/runtime-logs/load-*.log`，启动失败信息包含对应日志文件名。

回到固定层数：设置 `VSTUDIO_GPU_MEMORY_MODE=fixed` 和 `VSTUDIO_DIT_RESIDENT_LAYERS=4`，在队列排空后重启服务。不要通过禁用 systemd-oomd 解决主机内存压力。

当前机器按用户要求使用 [30-memory-policy.conf](30-memory-policy.conf)：固定 **43 层**，保留 16 GiB 共用余量；未测量任务的基础去噪计算空间取 19 GiB（向上取整自此次 768p/4s 实测约 18.6 GiB），更大任务继续按像素和时长放大。固定层数也必须通过预算检查，资源不足会拒绝开始。安装到用户服务的 `vstudio.service.d/30-memory-policy.conf`，执行 `systemctl --user daemon-reload`，在队列空闲时重启并重新装入模型后生效。

## Tests (isolated data, no GPU generation)

```
DATA_ROOT=/tmp/vstudio-tests OUTPUTS_DIR=/tmp/vstudio-tests/outputs \
  /mnt/data/majiale/conda-envs/h3-sglang/bin/python -m unittest discover -s tests -v
```
