# NeedleEye

面向 AI 短片前期制作的本地画布。后端使用 Python 3.11+、FastAPI 和 SQLite。

## 本地运行

画布前端需要 Node.js 22.12+。首次启动或修改前端后，在仓库根目录构建浏览器原型，再启动下方的后端服务。

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
```

在浏览器打开 [本地画布](http://localhost:6990)。点击“新建项目”输入名称即可打开独立画布。节点和连线自动保存到本机，通过“保存项目”可确认或修改名称，通过项目列表可重新打开已有画布。

“添加节点”提供素材图片、生成图片、文生视频和首尾帧生视频。点击节点上传图片、编辑草稿或查看原件。文生视频使用提示词，首尾帧生视频另有两个静态图片输入端口。已完成的生成节点可在详情中创建分支。开发时也可以在后端运行期间执行 `npm --prefix frontend run dev`，使用 Vite 打印的开发地址。

在仓库根目录执行以下 PowerShell 命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
.\.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 6990
```

打开 [API 文档](http://localhost:6990/docs) 可直接调用接口。项目和媒体保存在 `workspace/`。如果存在 `frontend/dist/`，启动服务时会把这个目录挂载到首页。

## 使用画布 API

1. 向 `POST /api/projects` 提交 `{"name":"短片"}`。以下路径中的 `{pid}` 为返回的项目 ID。
2. 向 `POST /api/projects/{pid}/nodes` 提交 `{"node_type":"source_image"}`，然后向 `.../nodes/{nid}/upload` 上传 multipart 表单字段 `file`。成功后，节点状态变为 `SUCCEEDED`。
3. 在同一项目创建 `gen_image` 或 `gen_video` 节点。视频节点创建时通过 `params_json.video_mode` 指定 `text` 或 `frames`，省略时沿用首尾帧模式。向 `.../edges` 提交 `source_node_id`、`target_node_id` 和 `port_type`。图像节点接受 `ref_image`，首尾帧视频节点接受 `start_frame` 和 `end_frame`，文生视频节点无输入端口。
4. `GET /api/projects/{pid}` 返回完整画布。按节点的 `asset_id` 查找资产，用 `thumb_path` 显示缩略图，用 `file_path` 加载原件。这两个字段均可直接用作同源 URL。
5. 连接 `/ws/projects/{pid}` 接收含 `type`、`project_id`、`node` 的 `NODE_UPDATED` 消息。重新连接后读取完整画布可恢复当前状态。

## 生成图片与视频

打开节点详情，填写提示词并点击“生成”。参数与排队状态在一个事务中保存；画布通过 WebSocket 接收排队、运行和完成状态。失败原因显示在详情里，修正配置或参数后可重试。已完成的生成节点点击“创建分支”可继承上游连线，在新草稿上继续生成。

- **Codex 图片**使用本机已登录的 Codex CLI，每次启动独立的 `codex exec` 会话，附上所有参考图，并把目标 PNG 路径传给 CLI。机器需支持 Codex 图片生成。若服务进程找不到命令，可指定 `CODEX_BINARY`。
- **外部图片**使用 OpenAI Images 兼容接口。无参考图时请求 `/images/generations`，有参考图时通过 multipart 调用 `/images/edits`。模型须支持所选操作。
- **外部视频**使用火山方舟 Seedance 任务接口，提交后轮询并下载 MP4。文生视频使用提示词；首尾帧模式需至少连接一个静态帧，具体帧组合取决于所选模型。视频完成后由 FFmpeg 提取末帧，供下游节点连接。

将仓库根目录的 `.env.example` 复制为 `.env`，填写所用服务的地址、密钥和模型并重启后端。视频需要安装 FFmpeg 或设置 `FFMPEG_BINARY`。默认通过 data URL 传送视频参考帧，若服务要求公网 HTTPS 地址，可设置 `ASSET_UPLOAD_URL` 指向自己的中转接口，或注入自定义 `AssetUploader`。

API 调用 `POST /api/projects/{pid}/nodes/{nid}/generate` 接收与节点 PATCH 相同的 JSON 字段，可传 `{}` 使用已保存参数，成功入队返回 202。当前本地服务使用单个 Uvicorn worker；重启后被中断的任务会标为失败，供手动重试。

## 验证

```powershell
.\.venv\Scripts\python -m pip install -r backend/requirements-test.txt
.\.venv\Scripts\python -m pytest -q
```

媒体测试使用测试依赖内置的 FFmpeg 生成双色 MP4，并检查抽出的 PNG 和 WebP 是否包含最后一帧。运行时媒体模块默认从 PATH 调用 `ffmpeg`，也可通过 `FFMPEG_BINARY` 指定可执行文件。

