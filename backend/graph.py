import json
import sqlite3
from uuid import uuid4

from fastapi import HTTPException

from .models import Edge


def new_id():
    return uuid4().hex


def row_data(row):
    data = dict(row)
    if "params_json" in data:
        data["params_json"] = json.loads(data["params_json"])
    return data


def lookup(db, table, key, project_id=None):
    sql = f"SELECT * FROM {table} WHERE id=?"
    args = [key]
    if project_id is not None:
        sql += " AND project_id=?"
        args.append(project_id)
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise HTTPException(404, f"Unknown {table} ID")
    return row_data(row)


def validate_provider(kind, provider):
    allowed = {"source_image": (None,), "gen_image": ("codex", "image_api"),
               "gen_video": ("minimax_ref2va", "video_api")}
    if provider not in allowed[kind]:
        raise HTTPException(422, "Invalid provider for this node type")


def editable_inputs(node):
    if node["status"] in ("RUNNING", "QUEUED", "SUCCEEDED"):
        raise HTTPException(409, "Node inputs are locked")


def insert_edge(db, project_id, edge: Edge, edge_id):
    source = lookup(db, "nodes", edge.source_node_id, project_id)
    target = lookup(db, "nodes", edge.target_node_id, project_id)
    editable_inputs(target)
    ports = {"source_image": (), "gen_image": ("ref_image",),
             "gen_video": ("start_frame",)}
    if target["provider"] == "minimax_ref2va":
        ports["gen_video"] = ("ref_image",)
        count = db.execute("SELECT count(*) FROM edges WHERE target_node_id=?", (target["id"],)).fetchone()[0]
        if count >= 9:
            raise HTTPException(422, "MiniMax 最多支持 9 张参考图。")
    if edge.port_type not in ports[target["node_type"]]:
        raise HTTPException(422, "Invalid target port")
    if source["status"] != "SUCCEEDED" or not source["asset_id"]:
        raise HTTPException(409, "Source needs a completed asset")
    asset = lookup(db, "assets", source["asset_id"], project_id)
    if asset["media_type"] == "video" and not asset["last_frame_path"]:
        raise HTTPException(409, "Video has no last frame")
    cycle = db.execute("""
        WITH RECURSIVE downstream(id) AS (
            SELECT ? UNION SELECT e.target_node_id FROM edges e
            JOIN downstream d ON e.source_node_id=d.id
        ) SELECT 1 FROM downstream WHERE id=?
    """, (target["id"], source["id"])).fetchone()
    if cycle:
        raise HTTPException(409, "Edge creates a cycle")
    try:
        db.execute("INSERT INTO edges VALUES(?,?,?,?,?)",
                   (edge_id, project_id, source["id"], target["id"], edge.port_type))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Duplicate connection or occupied frame port") from exc
    return lookup(db, "edges", edge_id, project_id)


def switch_video_inputs(db, nid, provider):
    rows = db.execute("SELECT source_node_id FROM edges WHERE target_node_id=?", (nid,)).fetchall()
    mini = provider == "minimax_ref2va"
    if not mini and len(rows) > 1:
        raise HTTPException(422, "此模型仅支持一张首帧图，请先移除多余连线。")
    if len({row[0] for row in rows}) != len(rows):
        raise HTTPException(422, "请先移除重复的参考图连线。")
    db.execute("UPDATE edges SET port_type=? WHERE target_node_id=?",
               ("ref_image" if mini else "start_frame", nid))
