# NeedleEye

[![Version](https://img.shields.io/github/v/release/ma-jiale/NeedleEye?include_prereleases&label=version)](https://github.com/ma-jiale/NeedleEye/releases)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)

NeedleEye is a local-first, node-based infinite canvas for AI short-film production. 

<!-- TODO: Add a screenshot or demo GIF at docs/preview.png and uncomment the line below -->
<!-- ![NeedleEye Canvas Preview](docs/preview.png) -->

## Features

- **Local-First Workspace**: Projects, node graphs, thumbnails, and original media are stored locally in `workspace/` with automatic persistence.
- **Native Codex CLI Image Generation**: Launches an isolated `codex exec` session per run, attaching connected reference images and writing output directly to your target PNG path.
- **Multi-Provider Image & Video Pipeline**: Supports OpenAI-compatible image endpoints (`/images/generations` and `/images/edits`) alongside Volcengine Ark Seedance for text-to-video and start/end-frame video generation.
- **Automatic Shot Chaining**: Extracts the final frame of every completed video with FFmpeg so downstream image or video nodes can continue seamlessly from the last frame.
- **Non-Destructive Branching**: Fork any completed generation node into a new draft while preserving all upstream connections for rapid shot iteration.
- **Real-Time Sync & Open API**: Pushes live `queued`, `running`, `succeeded`, and `failed` node updates over WebSockets, backed by a documented REST API at `/docs`.

## Build from source

### Prerequisites

- **Python 3.11+**
- **Node.js 22.12+**
- **FFmpeg** on your `PATH` (or configured via `FFMPEG_BINARY`)
- **Codex CLI** (optional; required only for local Codex image generation)

### 1. Clone and configure

```bash
git clone https://github.com/ma-jiale/NeedleEye.git
cd NeedleEye
cp .env.example .env
```

*(Windows PowerShell: `Copy-Item .env.example .env`)*

Fill in the provider endpoints, API keys, and model names you plan to use in `.env`. Optional runtime overrides include `CODEX_BINARY`, `FFMPEG_BINARY`, and `ASSET_UPLOAD_URL` (if your video provider requires public HTTPS URLs instead of data URLs).

### Remote MiniMax reference-image video

Copy the MotionAPI fields from `.env.example` into the local backend’s `.env`. Set `MOTIONAPI_BASE_URL=https://ixd.sjtu.edu.cn/motionAPI` and enter the gateway’s Basic Auth username and password. Restart the local backend after updating its environment.

On the canvas, choose **添加节点 → 参考图生视频 · MiniMax**. Connect one to nine image outputs or video last frames to its reference input. Use `<Picture 1>`, `<Picture 2>` and so on in connection order. For a first run, select 4 seconds, 480 px and 8 steps. Click **生成** to upload the images through HTTPS. The backend polls the remote job, saves the video in the local project and extracts its final frame for downstream shots. The existing Seedance nodes use their own provider settings.

The reference-image node accepts durations from 4 to 15 seconds, including fractions. The model aligns them to its 24 fps frame grid. Choose a finite aspect ratio or `auto` (16:9), a positive short edge (768 px is the model recipe), and a positive inference step count (50 is the base model default). The node starts with the tested 480 px / 8-step preset.

Advanced settings include a random or fixed non-negative signed 64-bit seed, image resize policy, video and audio flow shifts, and image-conditioning noise. The sampling quality control selects `exact`, `lossless` or `high`. Each node produces one video with audio. Connected videos supply their extracted last frame as an image reference.

### 2. Build the frontend

```bash
npm --prefix frontend ci
npm --prefix frontend run build
```

Re-run the build after editing frontend code, or run `npm --prefix frontend run dev` alongside the backend for live Vite development.

### 3. Start the backend

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
.\.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 6990
```

**macOS / Linux:**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 6990
```

Once running, open **[http://localhost:6990](http://localhost:6990)** for the canvas UI and **[http://localhost:6990/docs](http://localhost:6990/docs)** for the interactive REST/WebSocket API documentation.

### 4. Run tests (optional)

```bash
.venv/bin/python -m pip install -r backend/requirements-test.txt
.venv/bin/python -m pytest -q
```

*(On Windows, replace `.venv/bin/python` with `.\.venv\Scripts\python`.)*

## Support

NeedleEye is in active early development, and community feedback directly shapes where it goes next:

- **Star this repository** if you find NeedleEye useful or want to follow its progress.
- **Open an [Issue](https://github.com/ma-jiale/NeedleEye/issues)** to report bugs, request providers/features, or share workflow ideas.

## License

This project is licensed under the **[GNU General Public License v3.0](LICENSE)** 
