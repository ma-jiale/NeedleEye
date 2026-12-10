from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

Kind = Literal["source_image", "gen_image", "gen_video"]
Provider = Literal["codex", "image_api", "video_api", "minimax_ref2va"]
Port = Literal["ref_image", "start_frame", "end_frame"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Project(Input):
    name: str = Field(min_length=1)


class Node(Input):
    node_type: Kind
    pos_x: float = 0
    pos_y: float = 0
    provider: Provider | None = None
    prompt: str = ""
    params_json: dict[str, JsonValue] = Field(default_factory=dict)


class NodeEdit(Input):
    display_name: str | None = None
    pos_x: float | None = None
    pos_y: float | None = None
    provider: Provider | None = None
    prompt: str | None = None
    params_json: dict[str, JsonValue] | None = None


class Edge(Input):
    source_node_id: str
    target_node_id: str
    port_type: Port


class ProjectRecord(Project):
    id: str
    created_at: str


class NodeRecord(Node):
    display_name: str
    id: str
    project_id: str
    status: Literal["DRAFT", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
    asset_id: str | None
    error_msg: str | None
    created_at: str


class EdgeRecord(Edge):
    id: str
    project_id: str


class AssetRecord(BaseModel):
    id: str
    project_id: str
    media_type: Literal["image", "video"]
    file_path: str
    thumb_path: str
    last_frame_path: str | None
    width: int
    height: int


class Canvas(ProjectRecord):
    nodes: list[NodeRecord]
    edges: list[EdgeRecord]
    assets: list[AssetRecord]
