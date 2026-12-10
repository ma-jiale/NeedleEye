import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
    media_type TEXT NOT NULL CHECK(media_type IN ('image','video')),
    file_path TEXT NOT NULL, thumb_path TEXT NOT NULL, last_frame_path TEXT,
    width INTEGER NOT NULL, height INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
    node_type TEXT NOT NULL CHECK(node_type IN ('source_image','gen_image','gen_video')),
    pos_x REAL NOT NULL, pos_y REAL NOT NULL, provider TEXT,
    display_name TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL, params_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT'
        CHECK(status IN ('DRAFT','QUEUED','RUNNING','SUCCEEDED','FAILED')),
    error_msg TEXT, asset_id TEXT REFERENCES assets ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS edges (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
    source_node_id TEXT NOT NULL REFERENCES nodes ON DELETE CASCADE,
    target_node_id TEXT NOT NULL REFERENCES nodes ON DELETE CASCADE,
    port_type TEXT NOT NULL CHECK(port_type = 'ref_image'),
    UNIQUE(source_node_id,target_node_id,port_type)
);
"""

@contextmanager
def transaction(path: Path, *, write=False):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def initialize(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path) as db:
        db.executescript(SCHEMA)
    with transaction(path, write=True) as db:
        if "display_name" not in {row["name"] for row in db.execute("PRAGMA table_info(nodes)")}:
            db.execute("ALTER TABLE nodes ADD COLUMN display_name TEXT NOT NULL DEFAULT ''")
        db.execute("""UPDATE nodes SET provider='minimax_ref2va',
                   params_json=json_remove(params_json,'$.video_mode')
                   WHERE node_type='gen_video' AND provider='video_api'""")
