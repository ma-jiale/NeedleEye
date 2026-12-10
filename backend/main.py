import json
import shutil
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from dotenv import load_dotenv
from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from .database import initialize, transaction
from .generation import execute_generation, queue_generation
from .graph import (
    editable_inputs,
    insert_edge,
    lookup,
    new_id,
    row_data,
    switch_video_inputs,
    validate_provider,
)
from .media import save_image
from .models import (
    Canvas,
    Edge,
    EdgeRecord,
    Node,
    NodeEdit,
    NodeRecord,
    Project,
    ProjectRecord,
)
from .providers.codex_cli import CodexProvider
from .providers.external_api import ExternalAPIProvider
from .providers.minimax import MiniMaxRef2VAProvider
from .ref2va import validate_settings

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = "/api/projects"
PROJECT = PROJECTS + "/{pid}"
NODES = PROJECT + "/nodes"
NODE = NODES + "/{nid}"
EDGES = PROJECT + "/edges"
EDGE = EDGES + "/{eid}"


def create_app(workspace: Path = ROOT / "workspace", *, providers=None):
    load_dotenv(ROOT / ".env")
    if providers is None:
        external = ExternalAPIProvider()
        providers = {"codex": CodexProvider(), "image_api": external, "video_api": external,
                     "minimax_ref2va": MiniMaxRef2VAProvider()}
    database = workspace / "canvas.sqlite3"
    clients = defaultdict(set)

    @asynccontextmanager
    async def lifespan(app):
        initialize(database)
        with transaction(database, write=True) as db:
            db.execute("""UPDATE nodes SET status='FAILED',error_msg='本机服务中断，可重新生成。'
                          WHERE status IN ('QUEUED','RUNNING')""")
        yield

    app = FastAPI(title="NeedleEye", lifespan=lifespan)

    async def broadcast(pid, event):
        for ws in tuple(clients.get(pid, ())):
            try:
                await ws.send_json({"project_id": pid, **event})
            except (OSError, WebSocketDisconnect, RuntimeError):
                clients[pid].discard(ws)

    def changed(pid, node):
        anyio.from_thread.run(broadcast, pid, {"type": "NODE_UPDATED", "node": node})
        return node

    def graph_changed(pid):
        anyio.from_thread.run(broadcast, pid, {"type": "GRAPH_UPDATED"})

    def rows(db, table, pid):
        return [row_data(r) for r in db.execute(
            f"SELECT * FROM {table} WHERE project_id=? ORDER BY rowid", (pid,))]

    @app.websocket("/ws/projects/{pid}")
    async def subscribe(ws: WebSocket, pid: str):
        with transaction(database) as db:
            exists = db.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone()
        if not exists:
            await ws.close(code=1008)
            return
        await ws.accept()
        clients[pid].add(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            clients[pid].discard(ws)
            if not clients[pid]:
                del clients[pid]

    @app.post(PROJECTS, status_code=201)
    def create_project(body: Project) -> ProjectRecord:
        with transaction(database, write=True) as db:
            pid = new_id()
            db.execute("INSERT INTO projects(id,name) VALUES(?,?)", (pid, body.name))
            return lookup(db, "projects", pid)

    @app.get(PROJECTS)
    def projects() -> list[ProjectRecord]:
        with transaction(database) as db:
            return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY rowid")]

    @app.get(PROJECT)
    def project(pid: str) -> Canvas:
        with transaction(database) as db:
            result = lookup(db, "projects", pid)
            for table in ("nodes", "edges", "assets"):
                result[table] = rows(db, table, pid)
            return result

    @app.patch(PROJECT)
    def rename_project(pid: str, body: Project) -> ProjectRecord:
        with transaction(database, write=True) as db:
            db.execute("UPDATE projects SET name=? WHERE id=?", (body.name, pid))
            return lookup(db, "projects", pid)

    @app.delete(PROJECT, status_code=204)
    def delete_project(pid: str):
        with transaction(database, write=True) as db:
            lookup(db, "projects", pid)
            if db.execute("SELECT 1 FROM nodes WHERE project_id=? AND status IN ('QUEUED','RUNNING')",
                          (pid,)).fetchone():
                raise HTTPException(409, "请等待生成任务结束后再删除项目。")
            db.execute("DELETE FROM projects WHERE id=?", (pid,))
        folder = workspace / f"project_{pid}"
        if folder.exists():
            shutil.rmtree(folder)

    @app.post(NODES, status_code=201)
    def create_node(pid: str, body: Node) -> NodeRecord:
        defaults = {"gen_image": "codex", "gen_video": "video_api"}
        provider = body.provider or defaults.get(body.node_type)
        validate_provider(body.node_type, provider)
        if provider == "minimax_ref2va":
            body.params_json = validate_settings(body.params_json)
        elif body.node_type == "gen_video" and "video_mode" in body.params_json:
            raise HTTPException(422, "Only image-to-video generation is supported")
        with transaction(database, write=True) as db:
            lookup(db, "projects", pid)
            nid = new_id()
            db.execute("""INSERT INTO nodes(id,project_id,node_type,pos_x,pos_y,
                       provider,prompt,params_json) VALUES(?,?,?,?,?,?,?,?)""",
                       (nid, pid, body.node_type, body.pos_x, body.pos_y, provider,
                        body.prompt, json.dumps(body.params_json)))
            node = lookup(db, "nodes", nid, pid)
        return changed(pid, node)

    @app.get(NODES)
    def list_nodes(pid: str) -> list[NodeRecord]:
        with transaction(database) as db:
            lookup(db, "projects", pid)
            return rows(db, "nodes", pid)

    @app.get(NODE)
    def node(pid: str, nid: str) -> NodeRecord:
        with transaction(database) as db:
            return lookup(db, "nodes", nid, pid)

    def apply_edit(db, pid, nid, body):
        changes = body.model_dump(exclude_unset=True)
        if changes:
            node = lookup(db, "nodes", nid, pid)
            if changes.keys() - {"pos_x", "pos_y", "display_name"}:
                editable_inputs(node)
            if any(v is None for k, v in changes.items() if k != "provider"):
                raise HTTPException(422, "Null field value")
            if "display_name" in changes:
                changes["display_name"] = changes["display_name"].strip()
            if "provider" in changes:
                validate_provider(node["node_type"], changes["provider"])
            provider = changes.get("provider", node["provider"])
            if node["node_type"] == "gen_video" and provider != node["provider"]:
                switch_video_inputs(db, nid, provider)
                changes.setdefault("params_json", {})
            if "params_json" in changes:
                if provider == "minimax_ref2va":
                    changes["params_json"] = validate_settings(changes["params_json"])
                elif node["node_type"] == "gen_video" and "video_mode" in changes["params_json"]:
                    raise HTTPException(422, "Only image-to-video generation is supported")
                changes["params_json"] = json.dumps(changes["params_json"])
            fields = ", ".join(f"{key}=?" for key in changes)
            db.execute(f"UPDATE nodes SET {fields} WHERE id=?", (*changes.values(), nid))
        return lookup(db, "nodes", nid, pid)

    @app.patch(NODE)
    def edit_node(pid: str, nid: str, body: NodeEdit) -> NodeRecord:
        with transaction(database, write=True) as db:
            node = apply_edit(db, pid, nid, body)
        return changed(pid, node)

    @app.post(NODE + "/generate", status_code=202)
    def generate(pid: str, nid: str, tasks: BackgroundTasks, body: NodeEdit) -> NodeRecord:
        with transaction(database, write=True) as db:
            apply_edit(db, pid, nid, body)
            node, job = queue_generation(db, workspace, pid, nid)
        tasks.add_task(execute_generation, database, pid, nid, job, providers[node["provider"]], changed)
        return changed(pid, node)

    @app.delete(NODE, status_code=204)
    def delete_node(pid: str, nid: str):
        with transaction(database, write=True) as db:
            node = lookup(db, "nodes", nid, pid)
            if node["status"] in ("QUEUED", "RUNNING"):
                raise HTTPException(409, "请等待生成任务结束后再删除节点。")
            if db.execute("""SELECT 1 FROM edges e JOIN nodes n ON n.id=e.target_node_id
                          WHERE e.source_node_id=? AND n.status IN
                          ('SUCCEEDED','RUNNING','QUEUED')""", (nid,)).fetchone():
                raise HTTPException(409, "Dependent node inputs are locked")
            db.execute("DELETE FROM nodes WHERE id=?", (nid,))
            if node["asset_id"]:
                asset = lookup(db, "assets", node["asset_id"], pid)
                db.execute("DELETE FROM assets WHERE id=?", (asset["id"],))
        if node["asset_id"]:
            for key in ("file_path", "thumb_path", "last_frame_path"):
                if asset[key]:
                    (workspace / asset[key].removeprefix("/media/")).unlink(missing_ok=True)
        graph_changed(pid)

    @app.post(NODE + "/fork", status_code=201)
    def fork_node(pid: str, nid: str) -> NodeRecord:
        with transaction(database, write=True) as db:
            original = lookup(db, "nodes", nid, pid)
            if original["node_type"] == "source_image" or original["status"] != "SUCCEEDED":
                raise HTTPException(409, "Fork requires a completed generation")
            clone = new_id()
            db.execute("""INSERT INTO nodes(id,project_id,node_type,pos_x,pos_y,
                       provider,prompt,params_json,display_name)
                       SELECT ?,project_id,node_type,pos_x+40,pos_y+320,provider,prompt,
                       params_json,display_name FROM nodes WHERE id=?""", (clone, nid))
            for e in db.execute("SELECT * FROM edges WHERE target_node_id=? ORDER BY rowid", (nid,)).fetchall():
                db.execute("INSERT INTO edges VALUES(?,?,?,?,?)",
                           (new_id(), pid, e["source_node_id"], clone, e["port_type"]))
            node = lookup(db, "nodes", clone, pid)
        return changed(pid, node)

    @app.post(EDGES, status_code=201)
    def create_edge(pid: str, body: Edge) -> EdgeRecord:
        with transaction(database, write=True) as db:
            edge = insert_edge(db, pid, body, new_id())
        graph_changed(pid)
        return edge

    @app.get(EDGES)
    def list_edges(pid: str) -> list[EdgeRecord]:
        with transaction(database) as db:
            lookup(db, "projects", pid)
            return rows(db, "edges", pid)

    @app.get(EDGE)
    def edge(pid: str, eid: str) -> EdgeRecord:
        with transaction(database) as db:
            return lookup(db, "edges", eid, pid)

    def remove_edge(db, pid, eid):
        e = lookup(db, "edges", eid, pid)
        editable_inputs(lookup(db, "nodes", e["target_node_id"], pid))
        db.execute("DELETE FROM edges WHERE id=?", (eid,))

    @app.put(EDGE)
    def replace_edge(pid: str, eid: str, body: Edge) -> EdgeRecord:
        with transaction(database, write=True) as db:
            remove_edge(db, pid, eid)
            edge = insert_edge(db, pid, body, eid)
        graph_changed(pid)
        return edge

    @app.delete(EDGE, status_code=204)
    def delete_edge(pid: str, eid: str):
        with transaction(database, write=True) as db:
            remove_edge(db, pid, eid)
        graph_changed(pid)

    @app.post(NODE + "/upload")
    def upload(pid: str, nid: str, file: UploadFile) -> NodeRecord:
        aid = new_id()
        folder = workspace / f"project_{pid}"
        target = folder / "assets" / f"{aid}.png"
        thumb = folder / "thumbs" / f"{aid}.webp"
        with transaction(database, write=True) as db:
            node = lookup(db, "nodes", nid, pid)
            if node["node_type"] != "source_image" or node["asset_id"]:
                raise HTTPException(409, "Upload requires an empty source image node")
            target.parent.mkdir(parents=True, exist_ok=True)
            thumb.parent.mkdir(exist_ok=True)
            try:
                width, height = save_image(file.file, target, thumb)
                def url(path):
                    return "/media/" + path.relative_to(workspace).as_posix()
                db.execute("""INSERT INTO assets VALUES(?,?,'image',?,?,NULL,?,?)""",
                           (aid, pid, url(target), url(thumb), width, height))
                db.execute("UPDATE nodes SET status='SUCCEEDED', asset_id=? WHERE id=?", (aid, nid))
                node = lookup(db, "nodes", nid, pid)
                db.commit()
            except Exception as exc:
                target.unlink(missing_ok=True)
                thumb.unlink(missing_ok=True)
                if isinstance(exc, (Image.DecompressionBombError, OSError, ValueError, SyntaxError)):
                    raise HTTPException(422, "Unable to process image") from exc
                raise
        return changed(pid, node)

    @app.get("/media/{project_folder}/{kind}/{filename}")
    def media(project_folder: str, kind: str, filename: str):
        url = f"/media/{project_folder}/{kind}/{filename}"
        with transaction(database) as db:
            found = db.execute("""SELECT 1 FROM assets WHERE file_path=? OR thumb_path=?
                               OR last_frame_path=?""", (url, url, url)).fetchone()
        if not found:
            raise HTTPException(404, "Unknown media")
        path = workspace / project_folder / kind / filename
        if not path.is_file():
            raise HTTPException(404, "Missing media")
        media_types = {".webp": "image/webp", ".png": "image/png", ".mp4": "video/mp4"}
        return FileResponse(path, media_type=media_types.get(path.suffix))

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
