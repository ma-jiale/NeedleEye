# AGENTS.md — AI Short-Film Node Canvas (MVP)

## 1. Project Overview & Core Philosophy
A local-first, single-user infinite-canvas web application (`localhost`) dedicated to AI short-film pre-production and shot generation.
- **First Principles:** Keep the data model flat, deterministic, and strictly scoped to the MVP. Avoid premature abstractions, unnecessary third-party SaaS dependencies, or complex state management frameworks.
- **Runtime:** Accessed via browser at `http://localhost:6990` (a single FastAPI server hosting both REST/WebSocket APIs and the built frontend static files; Vite dev server may be used during development).

## 2. Hard Scope Boundaries (DO NOT BUILD)
Strictly exclude the following features in this version; do not implement them unprompted:
- **NO** multi-track timeline editor, video trimming, audio tracks, or video stitching/exporting.
- **NO** Video-to-Video (V2V) motion reference inputs. Video nodes only output their automatically extracted `last_frame` PNG static image for downstream image or video nodes to reference.
- **NO** multi-turn or resumed (`--resume`) Codex sessions. Every image generation via Codex **MUST** start a brand-new, isolated Codex conversation.
- **NO** in-place multi-version stacks inside a single node. Versioning is handled exclusively via **Graph Forking**.
- **NO** user authentication, multi-user workspaces, or cloud database dependencies.

## 3. Tech Stack & Directory Structure
- **Backend:** Python 3.11+, FastAPI, Uvicorn, SQLite (`aiosqlite` or standard library `sqlite3`), Pillow (thumbnail generation), FFmpeg CLI (extracting video last frames).
- **Frontend:** React 18+, TypeScript, Vite, `@xyflow/react` (React Flow), Tailwind CSS.
- **Repository Layout:**
  ```text
  /
  ├── AGENTS.md
  ├── backend/
  │   ├── main.py              # FastAPI entry point, WebSocket manager, static file serving
  │   ├── database.py          # SQLite connection & schema initialization
  │   ├── models.py            # Pydantic request & response schemas
  │   ├── providers/
  │   │   ├── base.py          # BaseGenerator unified abstract interface
  │   │   ├── codex_cli.py     # Stateless one-shot `codex exec` subprocess runner
  │   │   └── external_api.py  # Pluggable HTTP adapters for external Image/Video APIs
  │   └── media.py             # Local disk I/O, WebP thumbnailer, FFmpeg frame extractor
  ├── frontend/
  │   └── src/
  │       ├── components/nodes/ # SourceImageNode, GenImageNode, GenVideoNode
  │       ├── hooks/            # WebSocket real-time listener & API client
  │       └── App.tsx           # React Flow main canvas & toolbar
  └── workspace/               # Local project media storage directory (add to .gitignore)
      └── project_{id}/
          ├── assets/          # Full-resolution PNG / MP4 files
          └── thumbs/          # Lightweight WebP thumbnails for canvas rendering
## 4. Domain Model & SQLite Schema

All graph edges transmit **static image paths** (`image` or `last_frame`). A `gen_video` node automatically exports its final frame as a PNG upon completion so downstream nodes can reference it seamlessly.

### Tables

1. `projects`: `id (TEXT PK)`, `name (TEXT)`, `created_at (DATETIME)`
2. `nodes`: `id (TEXT PK)`, `project_id (TEXT FK)`, `node_type (TEXT: 'source_image' | 'gen_image' | 'gen_video')`, `pos_x (REAL)`, `pos_y (REAL)`, `provider (TEXT: 'codex' | 'image_api' | 'video_api' | 'minimax_ref2va')`, `prompt (TEXT)`, `params_json (TEXT)`, `status (TEXT: 'DRAFT' | 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED')`, `error_msg (TEXT)`, `asset_id (TEXT FK NULLABLE)`, `created_at (DATETIME)`
3. `edges`: `id (TEXT PK)`, `project_id (TEXT FK)`, `source_node_id (TEXT FK)`, `target_node_id (TEXT FK)`, `port_type (TEXT: 'ref_image' | 'start_frame' | 'end_frame')`
4. `assets`: `id (TEXT PK)`, `project_id (TEXT FK)`, `media_type (TEXT: 'image' | 'video')`, `file_path (TEXT)`, `thumb_path (TEXT)`, `last_frame_path (TEXT NULLABLE)`, `width (INT)`, `height (INT)`

## 5. Critical Behavioral Rules

### A. Node Types & Port Validation

1. **`source_image`:** Local image upload or drag-and-drop. Input ports: None. Output port: `image`.
2. **`gen_image`:** Inputs: `ref_image` (0 to N incoming edges from any completed node's image or video last frame), `prompt`, `aspect_ratio`, `provider` (`codex` or external image API). Output port: `image`.
3. **`gen_video`:** The video mode is fixed at creation. Frame-guided Seedance nodes accept at most one `start_frame` and one `end_frame`. Text-only Seedance nodes take a prompt without image inputs. MiniMax Ref2VA nodes use `provider=minimax_ref2va` and require one to nine static `ref_image` connections at generation time. Their connection order defines `<Picture 1>`, `<Picture 2>`, and subsequent references, and is preserved when forking. All video modes produce a video preview and a connectable `last_frame`.

* Enforce Directed Acyclic Graph (DAG) acyclicity (reject connections that create cycles) and port cardinality limits (`start_frame` and `end_frame` each accept at most 1 incoming edge).

### B. Immutability & Graph Forking (Non-Destructive Branching)

* Once a `gen_image` or `gen_video` node reaches `SUCCEEDED`, its `prompt`, `provider`, `params_json`, and all incoming `edges` become **strictly read-only** in both the UI and backend API.
* Clicking **"Fork / Branch"** on a completed node clones it into a new node in `DRAFT` status positioned slightly offset (e.g., `pos_x + 40, pos_y + 320`), duplicating all upstream incoming edges from the original node so the user can edit the prompt and regenerate while preserving full branch lineage.

### C. Codex Provider Execution Contract

* When `provider == "codex"`, the backend launches a **stateless, one-shot CLI subprocess** (e.g., `codex exec ...` without `--resume`), ensuring every image generation spawns a fresh, independent conversation visible in Codex Desktop.
* Pass the prompt, the absolute local file paths of all connected reference images (`image` or `last_frame`), and the exact target output file path (`workspace/project_{id}/assets/{asset_id}.png`).
* Upon subprocess exit, verify the target image file exists on disk, generate a corresponding WebP thumbnail in `thumbs/`, update SQLite state, and broadcast a `NODE_UPDATED` event via WebSocket.

### D. External Model API Contract

* Implement `ExternalAPIProvider` using a clean adapter pattern (e.g., an OpenAI/Flux-compatible image endpoint + an async polling video generation endpoint), configured via `.env` (`IMAGE_API_KEY`, `IMAGE_API_BASE_URL`, `VIDEO_API_KEY`, `VIDEO_API_BASE_URL`).
* Include a pluggable `AssetUploader` hook (e.g., S3/OSS or a temporary file relay) to automatically convert local reference image paths into public HTTPS URLs when required by cloud model APIs.

* The MiniMax adapter sends the reference images to MotionAPI over HTTPS, polls the remote job, and downloads the completed video into the local project. The optional `MOTIONAPI_BASE_URL` setting overrides the gateway address.

### E. Canvas Performance Guardrail

* **NEVER** render full-resolution images or autoplaying `<video>` tags directly inside React Flow node cards.
* Node cards must render only lightweight `thumb_path` (WebP) thumbnails by default. Clicking a node opens a lightweight preview modal (Lightbox Modal) that loads the full-resolution `file_path` (`<img>` or `<video controls>`).

## 6. Execution Milestones & Verification Rules

Implement this project strictly in the following order. Do not advance to the next milestone until the current one passes verification:

1. **Milestone 1 (Backend Core & Media Pipeline):** Implement SQLite schema initialization, project/node/edge CRUD endpoints, local image upload, Pillow WebP thumbnail generation, FFmpeg video last-frame extraction, and WebSocket status broadcasting. Write `pytest` unit tests using a dummy image and sample MP4 and verify all tests pass.
2. **Milestone 2 (Infinite Canvas UI):** Build the React Flow canvas with the 3 custom node types, typed port validation, Graph Forking interaction, full-resolution preview modal, and real-time WebSocket state synchronization. Verify the frontend builds cleanly (`npm run build`) with zero TypeScript errors.
3. **Milestone 3 (Providers Integration & End-to-End Verification):** Implement `CodexProvider` (one-shot `codex exec` image generation) and `ExternalAPIProvider` (with mockable HTTP adapters). Verify the end-to-end flow: upload source image -> fork & generate image via Codex -> feed output into a video node to generate video.
