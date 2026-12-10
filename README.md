# NeedleEye

[![Version](https://img.shields.io/github/v/release/ma-jiale/NeedleEye?include_prereleases&label=version)](https://github.com/ma-jiale/NeedleEye/releases)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)

NeedleEye is a local-first, node-based infinite canvas for AI short-film production. 

<!-- TODO: Add a screenshot or demo GIF at docs/preview.png and uncomment the line below -->
<!-- ![NeedleEye Canvas Preview](docs/preview.png) -->

## Features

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

Set `MINIMAX_BASE_URL` in the backend's `.env` to the HTTP or HTTPS address of your video service, for example `http://127.0.0.1:8000`. Replace the example port with the actual port. Include any deployment path prefix, stopping before `/v1/videos`. In a container, use the service address reachable from the backend container. Restart NeedleEye after editing the file.

### Local MiniMax reference-image video

Choose **添加节点 → 图生视频** and connect one to nine image outputs or video last frames. Use `<Picture 1>`, `<Picture 2>` and so on in connection order. The backend submits `MiniMax/MiniMax-H3` jobs with task `ref2va` to `POST /v1/videos`, polls `GET /v1/videos/{id}` and downloads the completed MP4 from `GET /v1/videos/{id}/content`. Reference images are sent as PNG data URLs, with oversized uploads resized in memory.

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
