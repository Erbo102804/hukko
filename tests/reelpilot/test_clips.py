import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from conftest import needs_ffmpeg
from reelpilot.engine.clips import join_clips, target_size
from reelpilot.engine.media import probe
from reelpilot.engine.models import MediaInfo, Word
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings


def clip(path, size="640x360", seconds=2, audio=True):
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=25:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest"]
    subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_target_size_keeps_first_frame_and_caps_long_side():
    assert target_size(MediaInfo(5, 3840, 2160, True)) == (1920, 1080)
    assert target_size(MediaInfo(5, 1080, 1920, True)) == (1080, 1920)


@needs_ffmpeg
def test_join_mixed_sizes_and_silent_clip(tmp_path):
    a = clip(tmp_path / "a.mp4", "640x360", 2)
    b = clip(tmp_path / "b.mov", "360x640", 1, audio=False)   # vertical, no sound
    out = join_clips([a, b], tmp_path / "joined.mp4")
    info = probe(out)
    assert (info.width, info.height) == (640, 360) and info.has_audio
    assert 2.8 < info.duration < 3.3


@needs_ffmpeg
def test_upload_several_files_makes_one_reel(tmp_path):
    a = clip(tmp_path / "a.mp4", "640x360", 2).read_bytes()
    b = clip(tmp_path / "b.mp4", "640x360", 2).read_bytes()

    def transcriber(path, language):
        return [Word(0.2, 0.6, "раз"), Word(2.2, 2.6, "два")], "ru"

    app = create_app(Settings(data_dir=tmp_path / "data", secret_key="k" * 32), transcriber, start_worker=False)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    r = c.post("/api/videos", files=[("files", ("take1.mp4", a, "video/mp4")), ("files", ("take2.mp4", b, "video/mp4"))])
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["source_name"].startswith("2 файла: take1.mp4, take2.mp4")
    assert c.get("/api/me").json()["used"] == 1                       # counts as one video
    row = app.state.db.job(job["id"])
    assert len(json.loads(row["parts"])) == 2
    app.state.worker.process(job["id"])
    done = c.get(f"/api/videos/{job['id']}").json()
    assert done["status"] == "done", done["error"]
    assert done["result"]["source_seconds"] == pytest.approx(4.0, abs=0.3)


def test_upload_limits(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), start_worker=False)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    eleven = [("files", (f"{i}.mp4", b"x", "video/mp4")) for i in range(11)]
    assert c.post("/api/videos", files=eleven).status_code == 400
    mixed = [("files", ("a.mp4", b"x", "video/mp4")), ("files", ("notes.txt", b"x", "text/plain"))]
    assert c.post("/api/videos", files=mixed).status_code == 400
    assert c.post("/api/videos", data={"language": "ru"}).status_code == 400
