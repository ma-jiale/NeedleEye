# V-Studio (MiniMax H3 Video Generation Studio)

首帧／首尾帧输入的实现、验证结果和部署验收说明见 [KEYFRAMES.md](deploy/KEYFRAMES.md)。支持文字、首帧＋文字、首尾帧＋文字三种任务；图片保存在数据盘，并按账号隔离。真实 GPU 的首尾帧成片验收需单独执行，不能以模拟测试替代。

基于 MiniMax-H3 FL2VA 模型的 AI 视频生成服务与可视化创作工作台。

专为**多人共用 GPU 服务器**深度定制：采用**分层流式卸载（Layerwise Offloading）**与**闲时自动关停（Scale-to-Zero）**架构，运行期间仅占约 18~20 GB 显存，闲置超时或手动终止时 **100% 自动释放显存（0 显存底噪）**，绝不干扰同卡其他用户计算任务。

---

## 🌟 核心特性

- **音视频联合生成**：基于 MiniMax-H3 FL2VA 模型，单卡直接生成包含高质量画面（H.264，1344×768，24 fps）与立体声配音（AAC，32kHz）的 MP4 视频。
- **分层按需流式卸载（Layerwise Offloading）**：通过 SGLang 分层卸载技术，将 134 GiB 模型权重主体保留在内存，GPU 仅流式驻留 4 层正在计算的 DiT/VAE 层级，将 768p 4s 任务的峰值显存压缩至约 18.2 GiB，极大降低单卡爆显存风险（代价为各层往返传输耗时增加，单次冷启动载入约需 20~30 分钟）。
- **任务队列高可靠性调度**：任务状态与引擎状态完全解耦，支持连续提交任务顺序执行；单任务失败（如退出码异常）自动捕获并无缝流转至下一任务，服务重启自动修复遗留任务。
- **精准进程组隔离与停止（P0 Process Isolation）**：每个生成任务采用独立进程组（PGID），取消与停止仅精准定向发送 `SIGTERM`/`SIGKILL` 给自身子进程树，杜绝孤儿进程与误杀系统其他应用。
- **真实状态遥测与容错**：实时呈现真实运行状态（IDLE / BUSY / STOPPING），GPU 驱动或遥测查询异常时自动优雅降级为“GPU 状态不可用”，不使用伪造数据。
- **闲时自动释放（Idle Auto-Shutdown）**：无任务时网关常驻（仅轻量占用 CPU 内存，**0 显存占用**），任务执行完毕后进程自动退出释放全部显存，保障共用服务器同事的任务不受打扰。
- **轻量自动化测试套件**：配套极速 Mock Runner，无需等待真实模型加载即可对队列调度、取消机制与异常恢复进行毫秒级自动化验收（`python -m unittest tests/test_p0.py`）。

---

## 📂 项目结构

```text
v-studio/
├── vstudio/                     # V-Studio 服务端核心模块
│   ├── config.py                # 路径、端口与超时配置
│   ├── engine_manager.py        # 引擎生命周期管理、进程组隔离、GPU 遥测
│   ├── mock_runner.py           # 高性能 Mock 推理器（用于快速单元测试）
│   ├── server.py                # FastAPI 异步网关与 REST 接口
│   ├── task_queue.py            # 任务队列、排队取消与持久化恢复
│   └── static/                  # Web Studio 前端资产
│       ├── index.html           # 工作台界面
│       └── app.js               # 实时状态轮询与交互逻辑
├── tests/
│   └── test_p0.py               # P0 级可靠性自动化测试套件（顺序调度/容错/精准取消/恢复）
├── scripts/
│   ├── start-studio.sh          # 一键启动 V-Studio Web 服务（端口 7860）
│   ├── smoke-h3.sh              # 离线单次 Smoke 测试脚本
│   └── h3-smoke.json            # 基础任务参数模板
├── outputs/                     # 生成的 MP4 视频软链及归档
├── HANDOFF.md                   # 详细技术排查与交接记录
└── README.md
```

---

## 🧪 自动化测试验证 (P0 验收)

无需等待真实模型 30 分钟漫长冷启动，可直接使用独立测试套件快速验证队列可靠性、异常恢复与精准取消：

```bash
/mnt/data/majiale/conda-envs/h3-sglang/bin/python -m unittest tests/test_p0.py
```

测试覆盖内容：
- **P0-1 顺序执行**：连续提交 3 个任务，按提交顺序排队依次完成，无死锁；
- **P0-1 容错推进**：中间任务模拟报错失败（如退出码 2），队列不卡死，后续任务正常完成；
- **P0-1 重启恢复**：服务异常退出后重新加载，自动清理上次遗留的 `PROCESSING` 任务；
- **P0-2 排队取消**：在任务执行前取消，标记为 `CANCELLED`，不执行；
- **P0-2 运行中取消**：在任务运行时精准终止其进程组（PGID），不误杀其他进程，下一任务无缝接续；
- **P0-3 遥测降级**：GPU 查询不可用时优雅回退并给出明确错误标识。

---

## 🚀 快速启动

### 启动 Web 交互工作台

```bash
bash scripts/start-studio.sh
```

服务启动后默认监听在 `http://0.0.0.0:7860`。  
在浏览器中打开 `http://<服务器IP>:7860` 即可开始创作。

### API 核心端点

- `GET /api/status` 或 `/api/engine/status`：获取当前引擎运行状态、GPU 实时显存与负载
- `POST /api/tasks`：提交视频生成任务（参数：`prompt`, `aspect_ratio`, `duration_seconds`, `num_inference_steps`, `seed`）
- `GET /api/tasks`：获取所有历史生成任务列表
- `POST /api/tasks/{task_id}/cancel`：取消指定排队中或运行中的任务
- `GET /api/tasks/{task_id}/video`：在线流式播放或下载生成的 MP4 文件
- `POST /api/engine/stop`：立即终止当前任务并释放 GPU 显存
