# V Studio 交接记录（2026-09-14）

## 当前目标与结论

- **Stage 1 状态**：**已圆满完成**。
- **验证成果**：单张 H200 NVL 使用 MiniMax H3 FL2VA 成功生成首个包含完整音频与视频流的 MP4 样本。
- **输出位置**：`/mnt/data/majiale/v-studio-data/stage1/run-kRWD1b1P/cat-beach.mp4`
- **验证结果**：
  - 视频流：H.264，1344×768 分辨率，24 fps。
  - 音频流：AAC，32000 Hz，双声道立体声（stereo）。
  - 时长与大小：4.482 秒，1.23 MB。
  - 解码完整性：`ffmpeg -v error -i cat-beach.mp4 -f null -` 完整无损解码通过，无任何 warning/error。
  - 进程与显存回收：生成进程已正常退出，显存已完全释放（恢复至闲置状态，未影响同卡其他用户进程）。

## 路径与环境

- 当前仓库：`/home/majiale/workspace/v-studio`
- 模型路径：`/mnt/data/majiale/MiniMax-H3`，分区 `FL2VA`
- Conda 环境：`/mnt/data/majiale/conda-envs/h3-sglang`
- 用户数据目录：`/mnt/data/majiale/v-studio-data`
- 缓存目录：`/mnt/data/majiale/v-studio-data/cache`
- GPU：NVIDIA H200 NVL（140 GiB 显存）
- 驱动版本：595.71.05；nvidia-smi 显示 CUDA 13.2
- Python：3.12.14，SGLang 0.5.19，PyTorch 2.13.0+cu130

## 核心排查与解决记录（JIT 编译与执行根因）

在进入去噪（Denoising）阶段时，SGLang JIT 编译及执行原先遭遇两次失败，根因已彻底排查并根治：

### 1. PTX 版本冲突 (`fatal: Unsupported .version 9.4; current version is '9.0'`)
- **根因**：此前环境仅将 `nvidia-cuda-nvcc` 降级为 13.0.88（内置 `ptxas` 仅支持 PTX 9.0），但底层的 `nvidia-nvvm`（负责将 CUDA C++ 编译为 PTX 的 `cicc` 编译器）和 `nvidia-cuda-crt` 仍为 13.4.59，导致 `cicc` 生成了高版本的 PTX 9.4，`ptxas` 无法汇编。
- **解决**：安装对齐的 `nvidia-cuda-crt==13.0.88`、`nvidia-nvvm==13.0.88`、`nvidia-nvjitlink==13.0.88`、`nvidia-cuda-cccl==13.0.85`。

### 2. 运行时报错 (`CUDA error: invalid resource handle`)
- **根因**：SGLang JIT 编译工具链（`sglang/kernels/jit/utils/compile/toolchain.py`）硬编码了链接标志 `-L{cuda_home()}/lib64 -lcudart`。然而 pip 安装的 CUDA 13 wheel 仅有 `lib` 目录（无 `lib64`），且只有 `libcudart.so.13`（缺少无版本号的 `libcudart.so` 软链）。导致编译器找不到 CUDA 13 的 cudart，悄悄回退到了宿主机系统路径 `/lib/x86_64-linux-gnu/libcudart.so.11.0`（CUDA 11 运行时）。旧运行时无法识别 CUDA 13 上下文与 H200 硬件句柄，导致在执行 `cudaLaunchKernelEx` 时抛出 `invalid resource handle`。
- **解决**：
  1. 在 `$CUDA_HOME`（`/mnt/data/majiale/conda-envs/h3-sglang/lib/python3.12/site-packages/nvidia/cu13`）下建立软链接 `lib64 -> lib`；
  2. 在 `lib` 目录下建立 `libcudart.so -> libcudart.so.13` 等软链接；
  3. 在运行脚本及环境中导出 `LD_LIBRARY_PATH="$CUDA_HOME/lib:$CUDA_HOME/lib64:${LD_LIBRARY_PATH:-}"`。
- **单测验证**：通过独立的 `fused_inplace_qknorm` 和 `rmsnorm` 单元测试，确认编译与 GPU 执行全部通过（PASS）。

## 运行与输出记录

- 脚本：[scripts/smoke-h3.sh](file:///home/majiale/workspace/v-studio/scripts/smoke-h3.sh)
- 配置文件：[scripts/h3-smoke.json](file:///home/majiale/workspace/v-studio/scripts/h3-smoke.json)
- 运行实例：`/mnt/data/majiale/v-studio-data/stage1/run-kRWD1b1P`
- 生成日志：`/mnt/data/majiale/v-studio-data/stage1/run-kRWD1b1P/generate.log`
- 关键耗时：
  - 组件权重读取加载：约 13 分 53 秒
  - 分层卸载初始化配置：Transformer 643 秒、Text Encoder 51 秒、Video VAE 66 秒
  - Denoising 49 步去噪计算：911 秒（约 15 分钟）
  - Decoding 解码与 MP4 封装：约 19 秒
  - 显存峰值（分层卸载模式）：18.21 GiB（安全在卡内运行，未发生 OOM）

## 后续阶段规划建议（供后续工作参考）

Stage 1 目标已达成，下一步可根据用户需求进入 Stage 2：
1. 模型生成参数与 Prompt 测试 / 质量调优；
2. 服务化封装（REST API / 异步队列 / 前端 Web 交互等）。
