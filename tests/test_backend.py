# Protect persisted canvas data, graph constraints and video frame extraction.
import subprocess
from io import BytesIO

import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.database import SCHEMA, transaction
from backend.main import create_app
from backend.media import video_preview


@pytest.fixture
def canvas(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post("/api/projects", json={"name": "Film"})
        assert response.status_code == 201
        yield client, "/api/projects/" + response.json()["id"]


def node(client, project, kind):
    response = client.post(project + "/nodes", json={"node_type": kind})
    assert response.status_code == 201
    return response.json()["id"]


def upload(client, url):
    stream = BytesIO()
    Image.new("RGB", (800, 400), "blue").save(stream, "PNG")
    return client.post(url + "/upload", files={"file": ("source.png", stream.getvalue())})


def test_upload_broadcast_and_persistence(canvas, tmp_path):
    client, project = canvas
    nid = node(client, project, "source_image")
    url = project + "/nodes/" + nid
    assert client.post(url + "/upload", files={"file": ("bad.png", b"invalid")}).status_code == 422
    assert client.get(url).json()["status"] == "DRAFT"
    with client.websocket_connect(project.replace("/api/", "/ws/")) as ws:
        result = upload(client, url)
        assert result.status_code == 200
        event = ws.receive_json()
        assert event["type"] == "NODE_UPDATED"
        assert event["node"] == result.json()
        assert event["node"]["status"] == "SUCCEEDED"
    with TestClient(create_app(tmp_path)) as reopened:
        graph = reopened.get(project).json()
        asset, = graph["assets"]
        assert asset["id"] == graph["nodes"][0]["asset_id"]
        assert (asset["width"], asset["height"]) == (800, 400)
        for key, size, fmt in [("file_path", (800, 400), "PNG"),
                               ("thumb_path", (384, 192), "WEBP")]:
            with Image.open(BytesIO(reopened.get(asset[key]).content)) as image:
                assert (image.size, image.format) == (size, fmt)
        assert reopened.delete(url).status_code == 204
        assert reopened.get(asset["file_path"]).status_code == 404
        assert not list(tmp_path.rglob("*.png"))


def test_crud_ports_and_atomic_rewire(canvas):
    client, project = canvas
    assert client.patch(project, json={"name": "Scene 2"}).json()["name"] == "Scene 2"
    src = node(client, project, "source_image")
    video = node(client, project, "gen_video")
    edges = project + "/edges"
    body = {"source_node_id": src, "target_node_id": video, "port_type": "ref_image"}
    assert client.post(edges, json=body).status_code == 409
    assert upload(client, project + "/nodes/" + src).status_code == 200
    created = client.post(edges, json=body)
    assert created.status_code == 201
    edge = edges + "/" + created.json()["id"]
    assert client.post(edges, json=body).status_code == 409
    assert client.put(edge, json={**body, "port_type": "start_frame"}).status_code == 422
    assert client.get(edge).json()["port_type"] == "ref_image"
    assert client.put(edge, json={**body, "port_type": "end_frame"}).status_code == 422
    second = node(client, project, "gen_video")
    assert client.put(edge, json={**body, "target_node_id": second}).status_code == 200
    assert client.get(edge).json()["target_node_id"] == second
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    foreign = node(client, "/api/projects/" + other, "gen_video")
    assert client.post(edges, json={**body, "target_node_id": foreign}).status_code == 404
    assert client.delete(edge).status_code == 204
    assert client.delete(project).status_code == 204
    assert client.get(project).status_code == 404
    assert len(client.get("/api/projects").json()) == 1


def test_legacy_completed_node_keeps_asset_and_renamed_label_after_restart(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        project = "/api/projects/" + client.post("/api/projects", json={"name": "Film"}).json()["id"]
        url = project + "/nodes/" + node(client, project, "source_image")
        asset = upload(client, url).json()["asset_id"]
    with transaction(tmp_path / "canvas.sqlite3", write=True) as db:
        db.execute("ALTER TABLE nodes DROP COLUMN display_name")
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(url).json()["display_name"] == ""
        assert client.patch(url, json={"display_name": " 雨夜街口 "}).json()["display_name"] == "雨夜街口"
        assert client.patch(url, json={"display_name": "invalid", "prompt": "changed"}).status_code == 409
    with TestClient(create_app(tmp_path)) as client:
        shot, = client.get(project).json()["nodes"]
        assert (shot["display_name"], shot["status"], shot["asset_id"]) == ("雨夜街口", "SUCCEEDED", asset)
        assert client.patch(url, json={"display_name": "  "}).json()["display_name"] == ""


def test_completed_node_and_fork(canvas, tmp_path):
    client, project = canvas
    src = node(client, project, "source_image")
    image = node(client, project, "gen_image")
    source_url = project + "/nodes/" + src
    image_url = project + "/nodes/" + image
    asset = upload(client, source_url).json()["asset_id"]
    edge = client.post(project + "/edges", json={
        "source_node_id": src, "target_node_id": image, "port_type": "ref_image"
    }).json()
    # Seed the result of a future provider without exposing status writes to clients.
    with transaction(tmp_path / "canvas.sqlite3", write=True) as db:
        db.execute("""INSERT INTO assets SELECT 'generated',project_id,media_type,file_path,
                   thumb_path,last_frame_path,width,height FROM assets WHERE id=?""", (asset,))
        db.execute("UPDATE nodes SET status='SUCCEEDED',asset_id='generated' WHERE id=?", (image,))
    assert client.patch(image_url, json={"prompt": "changed"}).status_code == 409
    assert client.patch(image_url, json={"pos_x": 10}).status_code == 200
    assert client.delete(project + "/edges/" + edge["id"]).status_code == 409
    assert client.delete(source_url).status_code == 409
    clone = client.post(image_url + "/fork").json()
    assert (clone["status"], clone["asset_id"], clone["pos_x"], clone["pos_y"]) == (
        "DRAFT", None, 50, 320)
    clone_url = project + "/nodes/" + clone["id"]
    assert client.patch(clone_url, json={"prompt": "alternate"}).status_code == 200
    assert client.get(image_url).json()["prompt"] == ""
    assert {(e["source_node_id"], e["target_node_id"]) for e in client.get(project).json()["edges"]} == {
        (src, image), (src, clone["id"])}


def test_video_requires_references_and_rejects_removed_modes(canvas):
    client, project = canvas
    nodes = project + "/nodes"
    source = node(client, project, "source_image")
    upload(client, nodes + "/" + source)
    video = node(client, project, "gen_video")
    url = nodes + "/" + video
    for mode in ("text", "frames"):
        params = {"params_json": {"video_mode": mode}}
        assert client.post(nodes, json={"node_type": "gen_video", **params}).status_code == 422
        assert client.patch(url, json=params).status_code == 422
    assert client.post(url + "/generate", json={"prompt": "Pan left"}).status_code == 422
    edge = {"source_node_id": source, "target_node_id": video}
    assert client.post(project + "/edges", json={**edge, "port_type": "end_frame"}).status_code == 422
    assert client.post(project + "/edges", json={**edge, "port_type": "ref_image"}).status_code == 201
    second = node(client, project, "source_image")
    upload(client, nodes + "/" + second)
    assert client.post(project + "/edges", json={**edge, "source_node_id": second,
                       "port_type": "ref_image"}).status_code == 201


def test_cycle_guard(canvas, tmp_path):
    client, project = canvas
    first = node(client, project, "gen_image")
    second = node(client, project, "gen_image")
    src = node(client, project, "source_image")
    asset = upload(client, project + "/nodes/" + src).json()["asset_id"]
    # Exercise the DAG guard independently of the completed-input lock.
    with transaction(tmp_path / "canvas.sqlite3", write=True) as db:
        db.execute("UPDATE nodes SET status='SUCCEEDED',asset_id=? WHERE id=?", (asset, second))
        db.execute("INSERT INTO edges VALUES('old',?,?,?,'ref_image')",
                   (project.split("/")[-1], first, second))
    response = client.post(project + "/edges", json={
        "source_node_id": second, "target_node_id": first, "port_type": "ref_image"})
    assert response.status_code == 409
    assert "cycle" in response.json()["detail"]


def test_video_final_frame(tmp_path, monkeypatch):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    monkeypatch.setenv("FFMPEG_BINARY", ffmpeg)
    video = tmp_path / "sample.mp4"
    last = tmp_path / "last.png"
    thumb = tmp_path / "thumb.webp"
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "color=red:s=64x32:r=4:d=1", "-f", "lavfi", "-i",
                    "color=blue:s=64x32:r=4:d=1", "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(video)],
                   check=True, timeout=30)
    assert video_preview(video, last, thumb) == (64, 32)
    for path, fmt in [(last, "PNG"), (thumb, "WEBP")]:
        with Image.open(path) as image:
            assert image.format == fmt
            red, _, blue = image.convert("RGB").getpixel((32, 16))
            assert blue > 220 and red < 30


def test_minimax_ports_and_limits(canvas):
    client, project = canvas
    params = {"video_mode": "ref2va", "duration": 4}
    url = project + "/nodes"
    target = client.post(url, json={"node_type": "gen_video", "provider": "minimax_ref2va",
                                   "params_json": params, "prompt": "A wave"}).json()["id"]
    assert client.post(f"{url}/{target}/generate", json={}).status_code == 422
    for index in range(10):
        src = node(client, project, "source_image")
        upload(client, url + "/" + src).raise_for_status()
        edge = {"source_node_id": src, "target_node_id": target}
        if index == 0:
            assert client.post(project + "/edges", json={**edge, "port_type": "start_frame"}).status_code == 422
        r = client.post(project + "/edges", json={**edge, "port_type": "ref_image"})
        assert r.status_code == (201 if index < 9 else 422)
    for invalid in ({"duration": 16}, {"steps": 0}, {"short_edge": 0}, {"seed": "9223372036854775808"}, {"quality": "standard"}, {"flow_shift": 0}):
        assert client.post(f"{url}/{target}/generate", json={"params_json": {**params, **invalid}}).status_code == 422
    assert client.patch(f"{url}/{target}", json={"provider": "video_api"}).status_code == 422


def test_restart_preserves_legacy_video_and_both_frame_connections(tmp_path):
    with transaction(tmp_path / "canvas.sqlite3", write=True) as db:
        db.executescript(SCHEMA.replace("port_type = 'ref_image'",
                                       "port_type IN ('ref_image','start_frame','end_frame')"))
        db.execute("INSERT INTO projects(id,name) VALUES('p','Film')")
        for nid, kind, provider in [('s','source_image',None), ('v','gen_video','video_api')]:
            db.execute("""INSERT INTO nodes(id,project_id,node_type,pos_x,pos_y,provider,prompt,params_json)
                          VALUES(?,'p',?,0,0,?,'pan','{}')""", (nid,kind,provider))
        for port in ('start_frame','end_frame'):
            db.execute("INSERT INTO edges VALUES(?,'p','s','v',?)", (port,port))
    for _ in range(2):
        with TestClient(create_app(tmp_path)) as client:
            graph = client.get("/api/projects/p").json()
            assert graph["nodes"][1]["provider"] == "minimax_ref2va"
            assert graph["nodes"][1]["prompt"] == "pan"
            assert [(e["id"], e["port_type"]) for e in graph["edges"]] == [
                ("start_frame","ref_image"), ("end_frame","ref_image")]
