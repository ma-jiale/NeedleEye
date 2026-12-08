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
git clone [https://github.com/ma-jiale/NeedleEye.git](https://github.com/ma-jiale/NeedleEye.git)
cd NeedleEye
cp .env.example .env
```

*(Windows PowerShell: `Copy-Item .env.example .env`)*

Fill in the provider endpoints, API keys, and model names you plan to use in `.env`. Optional runtime overrides include `CODEX_BINARY`, `FFMPEG_BINARY`, and `ASSET_UPLOAD_URL` (if your video provider requires public HTTPS URLs instead of data URLs).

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
