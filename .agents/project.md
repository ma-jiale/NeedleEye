# NeedleEye — AI 短片节点画布

## 1. 概述
本地优先、单用户的无限画布 Web 应用，用于 AI 短片生成。

## 2. 范围边界（不要做）
- 不做多轨时间轴、视频剪辑、音轨处理、视频拼接或导出。
- 不做视频生视频（V2V）动态参考输入；视频节点仅输出自动提取的末帧静态图 `last_frame`（PNG）。
- 不做多轮或 `--resume` Codex 会话；每次 Codex 生图必须开启全新独立会话。
- 不做单节点内多版本原地堆叠；版本管理一律通过图分支（Graph Forking）实现。
- 不做用户认证、多用户空间或云端数据库。

## 3. 技术栈与验证

- 后端：Python 3.11+、FastAPI、Uvicorn、SQLite（sqlite3）、Pillow（缩略图）、FFmpeg CLI（抽末帧）。
- 前端：React 18+、TypeScript、Vite、`@xyflow/react`、Tailwind CSS。

在仓库根目录用 PowerShell 执行（需已安装前端与测试依赖）：
- 类型检查：`.\frontend\node_modules\.bin\tsc.cmd --noEmit -p frontend\tsconfig.json`
- 前端构建：`npm.cmd --prefix frontend run build`
- 运行测试：`.\.venv\Scripts\python.exe -m pytest -q`
- Python 检查：`.\.venv\Scripts\python.exe tools\lint.py`（对 `backend/`、`tests/`、`tools/` 运行 Ruff 并统计行数）
- 前端检查：`npm.cmd --prefix frontend run lint`（ESLint）
单函数超 50 行或单文件超 300 行仅警告不阻断通过；汇报完成前必须修复所有报错。

## 4. 数据模型（SQLite）

所有连线只传静态图路径（`image` 或 `last_frame`）。`gen_video` 完成后自动导出末帧 PNG 供下游引用。

1. `projects`：`id (TEXT PK)`、`name (TEXT)`、`created_at (DATETIME)`
2. `nodes`：`id (TEXT PK)`、`project_id (TEXT FK)`、`node_type (TEXT: 'source_image' | 'gen_image' | 'gen_video')`、`pos_x (REAL)`、`pos_y (REAL)`、`provider (TEXT: 'codex' | 'image_api' | 'video_api' | 'minimax_ref2va')`、`prompt (TEXT)`、`params_json (TEXT)`、`status (TEXT: 'DRAFT' | 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED')`、`error_msg (TEXT)`、`asset_id (TEXT FK NULLABLE)`、`created_at (DATETIME)`
3. `edges`：`id (TEXT PK)`、`project_id (TEXT FK)`、`source_node_id (TEXT FK)`、`target_node_id (TEXT FK)`、`port_type (TEXT: 'ref_image' | 'start_frame')`
4. `assets`：`id (TEXT PK)`、`project_id (TEXT FK)`、`media_type (TEXT: 'image' | 'video')`、`file_path (TEXT)`、`thumb_path (TEXT)`、`last_frame_path (TEXT NULLABLE)`、`width (INT)`、`height (INT)`

## 5. 核心规则

### 节点与端口

- `source_image`：本地上传或拖拽入图；无输入；输出 `image`。
- `gen_image`：输入 `ref_image`（0–N 条已完成节点的图片或视频末帧）、`prompt`、`aspect_ratio`、`provider`（`codex` 或外部生图 API）；输出 `image`。
- `gen_video`：图生视频，Video API 使用一张 `start_frame` 首帧图，MiniMax 使用 1 至 9 张按连线顺序排列的 `ref_image` 参考图。其他输入包括 `prompt`、`duration`、`provider`（外部视频 API）；输出 `video`（仅预览）和 `last_frame`（可连下游 `ref_image` 或 `start_frame`）。
- 强制保证 DAG 无环；`start_frame` 最多接 1 条入边。

### 不可变性与图分支

- `gen_image` / `gen_video` 进入 `SUCCEEDED` 后，`prompt`、`provider`、`params_json` 及所有入边在前后端均只读。
- 对已完成节点点「Fork / Branch」时，克隆为新的 `DRAFT` 节点（位置偏移如 `pos_x + 40, pos_y + 320`），并复制全部上游入边。

### Codex 执行约定

- `provider == "codex"` 时启动无状态一次性子进程（不带 `--resume` 的 `codex exec ...`），确保每次生图在 Codex Desktop 中为全新独立会话。
- 传入提示词、所有参考图（`image` / `last_frame`）本地绝对路径及目标输出路径（`workspace/project_{id}/assets/{asset_id}.png`）。
- 退出后校验目标图片已落盘，在 `thumbs/` 生成 WebP 缩略图，更新 SQLite，并通过 WebSocket 广播 `NODE_UPDATED`。

### 外部 API 约定

- 用适配器模式实现 `ExternalAPIProvider`（兼容 OpenAI/Flux 生图接口 + 异步轮询视频接口），从 `.env` 读取 `IMAGE_API_KEY`、`IMAGE_API_BASE_URL`、`VIDEO_API_KEY`、`VIDEO_API_BASE_URL`。

