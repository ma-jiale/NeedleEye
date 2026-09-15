# V Studio 交接记录（2026-09-15）

## 当前目标与结论

- **Stage 1 状态**：**已圆满完成**。单张 H200 NVL 使用 MiniMax H3 FL2VA 成功生成首个包含完整音频与视频流的 MP4 样本。
- **Stage 2 状态**：**已圆满完成**。上线基于“空闲自动关停（Scale-to-Zero）”特性的 V-Studio Web 服务与 API，并经过用户实际任务闭环验证。
- **输出与验证成果**：
  1. 样本 1 (`run-kRWD1b1P`)：“小橘猫漫步海滩”，50 步，4.48 秒，1344×768，AAC 双声道，完整可播放。
  2. 样本 2 (`run-6c1b8c4ecfad`)：“赛博朋克雨夜繁华街道”，35 步，去噪耗时 368 秒（约 6 分钟），峰值显存 18.2 GiB，生成完成后显存立即 100% 释放。
- **共用服务器安全验证**：
  - 代码全程普通用户运行（无 sudo），内核权限隔离。
  - 进程停止精准限定当前 PID 与 `majiale` 用户名，绝不误触同卡其他用户任务。
  - 显存回收彻底，闲置状态 GPU VRAM 占用降回 14 MiB 底噪。

## 路径与环境

- 当前仓库：`/home/majiale/workspace/v-studio`
- 模型路径：`/mnt/data/majiale/MiniMax-H3`，分区 `FL2VA`
- Conda 环境：`/mnt/data/majiale/conda-envs/h3-sglang`
- 用户数据目录：`/mnt/data/majiale/v-studio-data`
- 缓存目录：`/mnt/data/majiale/v-studio-data/cache`
- GPU：NVIDIA H200 NVL（140 GiB 显存）
- 驱动版本：595.71.05；nvidia-smi 显示 CUDA 13.2
- Python：3.12.14，SGLang 0.5.19，PyTorch 2.13.0+cu130

## 核心技术排查与根因沉淀

### 1. PTX 版本冲突 (`fatal: Unsupported .version 9.4; current version is '9.0'`)
- **根因**：此前环境仅将 `nvidia-cuda-nvcc` 降级为 13.0.88，底层负责将 CUDA C++ 编译为 PTX 的 `cicc`（来自 `nvidia-nvvm`）仍为 13.4.59，生成了 PTX 9.4，导致 `ptxas` 9.0 无法汇编。
- **解决**：统一对齐 `nvidia-cuda-crt==13.0.88`、`nvidia-nvvm==13.0.88`、`nvidia-nvjitlink==13.0.88`、`nvidia-cuda-cccl==13.0.85`。

### 2. 运行时报错 (`CUDA error: invalid resource handle`)
- **根因**：SGLang JIT 工具链硬编码 `-L{cuda_home()}/lib64 -lcudart`，pip 安装的 wheel 仅有 `lib` 且缺少 `libcudart.so` 软链，回退至宿主机的 CUDA 11 运行时，旧运行时不识别 CUDA 13 句柄。
- **解决**：
  1. 创建软链接 `$CUDA_HOME/lib64 -> lib`；
  2. 创建 `$CUDA_HOME/lib/libcudart.so -> libcudart.so.13` 等软链；
  3. 脚本中导出 `LD_LIBRARY_PATH="$CUDA_HOME/lib:$CUDA_HOME/lib64:${LD_LIBRARY_PATH:-}"`。

### 3. 多人共用显卡下的按需隔离与资源调度架构
- **轻量网关**：FastAPI 服务占用 0 显存，提供 Web 界面（7860 端口）、REST API 与任务状态追踪。
- **分层按需流式卸载（Layerwise Offloading）**：将 134 GiB 参数主体放于 CPU 锁页内存，GPU 上仅流式驻留 4 层 DiT/VAE 计算块，将 768p 4s 任务峰值显存降至约 18.2 GiB（相比常驻模式的大显存占用极大降低了 OOM 风险，以冷启动约 20~30 分钟和各层往返传输耗时为权衡代价）。
- **任务队列解耦与容错**：队列与引擎状态彻底分离，支持连续多任务提交、异常单任务自动隔离跳过、重启自动清理遗留任务。
- **精准进程组隔离（P0 Process Isolation）**：每个推理任务由 `start_new_session=True` 创建独立会话组（PGID），取消任务或停止服务时仅向自身 PGID 发送 `SIGTERM`/`SIGKILL`，杜绝孤儿子进程，不影响同系统其他应用。
- **Mock 快速测试套件**：提供 `tests/test_p0.py`，结合 mock 推理器实现毫秒级自动化验证。

## 服务与启动方式

```bash
bash scripts/start-studio.sh
```

- Web 控制台：`http://<IP>:7860`
- 接口文档：`http://<IP>:7860/docs`
