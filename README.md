# V-Studio (MiniMax H3 Video Generation Studio)

基于 MiniMax-H3 FL2VA 模型的 AI 视频生成服务与可视化创作工作台。

专为**多人共用 GPU 服务器**深度定制：采用**分层流式卸载（Layerwise Offloading）**与**闲时自动关停（Scale-to-Zero）**架构，运行期间仅占约 18~20 GB 显存，闲置超时或手动终止时 **100% 自动释放显存（0 显存底噪）**，绝不干扰同卡其他用户计算任务。

---

## 🌟 核心特性

- **音视频联合生成**：基于 MiniMax-H3 FL2VA 模型，单卡直接生成包含高质量画面（H.264，1344×768，24 fps）与立体声配音（AAC，32kHz）的 MP4 视频。
- **超低显存占用（~18.2 GiB）**：通过 SGLang 分层流式卸载技术，将 134 GiB 庞大模型的大部分权重常驻于 CPU 锁页内存，GPU 仅流式驻留正在计算的层级，彻底杜绝 OOM 爆显存。
- **闲时自动释放（Idle Auto-Shutdown）**：
  - 无任务时网关常驻（仅占用轻量 CPU 内存，**0 显存**）；
  - 用户提交任务时自动拉起推理引擎；
  - 任务处理完成后，闲置超时（默认 15 分钟）自动退出引擎并回收所有 GPU 显存；
  - 支持前端一键手动【⚡ 立即释放显存】。
- **多用户安全隔离**：全流程以普通用户权限运行（无 sudo），内核级进程隔离，进程清理仅定向绑定自身 PID 与用户，绝对不误触、不影响服务器上其他同事的任务。
- **现代化可视化 Web UI**：内置精美暗黑主题工作台，集成实时 GPU 状态监控、空闲关停倒计时、参数调优面板、生成进度日志以及视频在线播放与下载。

---

## 📂 项目结构

```text
v-studio/
├── vstudio/                     # V-Studio 服务端核心模块
│   ├── config.py                # 路径、端口与超时配置
│   ├── engine_manager.py        # 引擎生命周期管理、闲时自动回收、GPU 遥测
│   ├── server.py                # FastAPI 异步网关与 REST 接口
│   ├── task_queue.py            # 任务队列、进度与持久化
│   └── static/                  # Web Studio 前端资产
│       ├── index.html           # 工作台界面
│       └── app.js               # 实时状态轮询与交互逻辑
├── scripts/
│   ├── start-studio.sh          # 一键启动 V-Studio Web 服务（端口 7860）
│   ├── smoke-h3.sh              # 离线单次 Smoke 测试脚本
│   └── h3-smoke.json            # 基础任务参数模板
├── outputs/                     # 生成的 MP4 视频软链及归档
├── HANDOFF.md                   # 详细技术排查与交接记录
└── README.md
```

---

## 🚀 快速启动

### 启动 Web 交互工作台

```bash
bash scripts/start-studio.sh
```

服务启动后默认监听在 `http://0.0.0.0:7860`。  
在浏览器中打开 `http://<服务器IP>:7860` 即可开始创作。

### API 核心端点

- `GET /api/status`：获取当前引擎运行状态、空闲关停剩余倒计时、GPU 实时显存与负载
- `POST /api/tasks`：提交视频生成任务（参数：`prompt`, `aspect_ratio`, `duration_seconds`, `num_inference_steps`, `seed`）
- `GET /api/tasks`：获取所有历史生成任务列表
- `GET /api/tasks/{task_id}/video`：在线流式播放或下载生成的 MP4 文件
- `POST /api/engine/stop`：立即终止推理引擎，100% 释放 GPU 显存