import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from fastapi.testclient import TestClient

from conftest import needs_ffmpeg
from reelpilot.engine.director import apply_plan, parse_plan
from reelpilot.engine.models import MediaInfo, Segment, Word
from reelpilot.engine.pipeline import broll_spans
from reelpilot.engine.render import build_command
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.stock import Pexels, Pixabay, best_file
from reelpilot.web.storyboard import _limit


def words(n=30, step=.5):
    return [Word(i * step, i * step + .4, f"w{i}") for i in range(n)]


def test_director_broll_is_validated_and_tagged():
    w = words(60)                                                  # 30 s of speech
    plan = parse_plan({"broll": [
        {"first": 0, "last": 3, "query": "counting cash"},          # inside the first 2 s: dropped
        {"first": 6, "last": 10, "query": "busy cafe!"},           # ok (3.0-5.4 s), punctuation stripped
        {"first": 12, "last": 15, "query": "typing laptop"},       # too close to the previous one
        {"first": 32, "last": 36, "query": "city night"},          # ok (16.0-18.4 s)
        {"first": 40, "last": 40, "query": "short"},               # under a second
        {"first": 54, "last": 59, "query": "thumbs up"},           # over the final line: dropped
    ], "punch": []}, w)
    assert plan.broll == [(6, 10, "busy cafe"), (32, 36, "city night")]
    tagged, _ = apply_plan(w, plan)
    assert tagged[6].broll == "busy cafe" and tagged[10].broll == "busy cafe" and tagged[11].broll == ""


def test_broll_spans_group_words_on_the_output_timeline():
    w = [Word(3.0, 3.4, "a", broll="q"), Word(3.5, 4.0, "b", broll="q"), Word(4.1, 4.6, "c", broll="q"),
         Word(5, 5.4, "d"), Word(8, 8.3, "e", broll="z")]
    assert broll_spans(w) == [(Segment(3.0, 4.75), "q")]


def test_render_overlays_cutaways_under_captions(tmp_path):
    clip = tmp_path / "b.mp4"
    cmd = build_command(Path("in.mp4"), Path("out.mp4"), [Segment(0, 10)], MediaInfo(10, 1080, 1920, True),
                        (1080, 1920), True, captions=tmp_path / "cap.txt", broll=[(Segment(3, 5), clip)])
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[2:v]trim=start=1.0:duration=2.000,setpts=PTS-STARTPTS+3.000/TB" in graph   # head of stock skipped
    assert "[base][br0]overlay" in graph and "between(t,3.000,5.000)" in graph
    assert "[cut0][cap]overlay" in graph
    assert cmd[cmd.index(str(clip)) - 1] == "-i" and "-stream_loop" in cmd


def pixabay_hit(vid, duration=8, large=True):
    base = f"https://cdn.pixabay.com/video/2025/01/01/{vid}"
    return {"id": vid, "duration": duration, "pageURL": f"https://pixabay.com/videos/id-{vid}/", "user": "Ann",
            "tags": "money, cash, finance",
            "videos": {
                "large": {"url": f"{base}_large.mp4" if large else "", "width": 3840, "height": 2160,
                          "size": 40_000_000, "thumbnail": f"{base}_large.jpg"},
                "medium": {"url": f"{base}_medium.mp4", "width": 1920, "height": 1080, "size": 9_000_000,
                           "thumbnail": f"{base}_medium.jpg"},
                "small": {"url": f"{base}_small.mp4", "width": 1280, "height": 720, "size": 3_000_000,
                          "thumbnail": f"{base}_small.jpg"},
                "tiny": {"url": "https://evil.example/x.mp4", "width": 640, "height": 360, "size": 1,
                         "thumbnail": ""}}}


def test_best_file_keeps_a_9x16_crop_sharp_and_trusts_only_the_cdn(tmp_path):
    px = Pixabay("k", tmp_path, http=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"hits": [pixabay_hit(1), pixabay_hit(2, large=False)]}))))
    a, b = px.search("cash")
    assert best_file(a)["link"].endswith("1_large.mp4")        # 2160 tall -> sharp vertical crop
    assert best_file(b)["link"].endswith("2_medium.mp4")       # no 4K: the tallest available
    assert all("evil" not in f["link"] for f in a["files"])
    vertical = {"files": [{"width": 1080, "height": 1920, "link": "x"}, {"width": 2160, "height": 3840, "link": "y"}]}
    assert best_file(vertical)["link"] == "x"


def test_stock_for_edit_downloads_once_never_reuses_and_caches_searches(tmp_path):
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.url.host)
        if r.url.host == "pixabay.com":
            assert r.url.params["key"] == "key" and r.url.params["q"] == "cash"
            return httpx.Response(200, json={"hits": [pixabay_hit(1, 2), pixabay_hit(2, 9)]})
        return httpx.Response(200, content=b"mp4")

    px = Pixabay("key", tmp_path / "cache", http=httpx.Client(transport=httpx.MockTransport(handler)))
    fetch = px.for_edit()
    a = fetch("cash", 3.0, tmp_path)        # clip 2 is long enough
    b = fetch("cash", 3.0, tmp_path)        # clip 2 is used, falls back to clip 1
    assert a.read_bytes() == b"mp4" and a != b
    assert fetch("cash", 3.0, tmp_path) is None
    assert seen.count("pixabay.com") == 1   # searches are cached for 24 hours
    assert px.previews("cash")[0] == {"id": 1, "image": "https://cdn.pixabay.com/video/2025/01/01/1_small.jpg",
                                      "video": "https://cdn.pixabay.com/video/2025/01/01/1_small.mp4", "seconds": 2,
                                      "author": "Ann", "url": "https://pixabay.com/videos/id-1/", "site": "Pixabay"}


def test_pexels_is_normalized_the_same_way(tmp_path):
    item = {"id": 5, "duration": 7, "image": "https://images.pexels.com/p.jpg",
            "url": "https://www.pexels.com/video/people-in-a-busy-cafe-5/",
            "user": {"name": "Bo"}, "video_files": [
                {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "https://videos.pexels.com/5-hd.mp4"},
                {"file_type": "video/mp4", "width": 360, "height": 640, "link": "https://videos.pexels.com/5-sd.mp4"}]}
    px = Pexels("k", tmp_path, http=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"videos": [item]}))))
    v = px.search("cafe")[0]
    assert best_file(v)["link"].endswith("5-hd.mp4") and px.previews("cafe")[0]["author"] == "Bo"


def test_storyboard_route_adds_previews(tmp_path):
    board = _limit({"title": "Цена", "tips": ["Свет из окна"], "shots": [
        {"seconds": 2, "say": "Скажи цену вот так.", "on_screen": "ЦЕНА", "cutaway": "", "query": ""},
        {"seconds": 5, "say": "Клиент ждёт", "on_screen": "", "cutaway": "чат в телефоне", "query": "phone chat <b>"}]})
    assert board["shots"][1]["query"] == "phone chat b"
    stock = SimpleNamespace(previews=MagicMock(return_value=[{"id": 1}]), site="Pixabay")
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, storyboarder=lambda idea: json.loads(json.dumps(board)), stock=stock)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    assert c.get("/api/storyboard").json() == {"available": True, "stock": "Pixabay"}
    r = c.post("/api/storyboard", json={"title": "Цена", "beats": ["a", "b"]})
    assert r.status_code == 200
    shots = r.json()["shots"]
    assert shots[0]["previews"] == [] and shots[1]["previews"] == [{"id": 1}]
    stock.previews.assert_called_once_with("phone chat b")


def test_upload_keeps_broll_choice_and_delete_hides_but_still_counts(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    job = c.post("/api/videos", files={"file": ("a.mp4", b"x", "video/mp4")},
                 data={"broll": "false", "broll_hints": "busy cafe; counting cash!;;"}).json()
    db = app.state.db
    assert json.loads(db.job(job["id"])["broll"]) == {"on": False, "hints": ["busy cafe", "counting cash"]}
    assert c.delete(f"/api/videos/{job['id']}").status_code == 409      # still queued
    db.update_job(job["id"], status="done")
    folder = tmp_path / "uploads" / "1" / job["id"]
    assert folder.is_dir()
    used = c.get("/api/me").json()["left"]
    assert c.delete(f"/api/videos/{job['id']}").json() == {"ok": True}
    assert not folder.exists() and c.get("/api/videos").json() == []
    assert c.get(f"/api/videos/{job['id']}").status_code == 404
    assert c.get("/api/me").json()["left"] == used                      # deleting does not refund the plan


def test_relevance_drops_clips_that_only_share_one_word():
    from reelpilot.web.stock import relevance, relevant
    sparrow = {"id": 1, "tags": ["sparrow", "bird", "house sparrow"]}
    hall = {"id": 2, "tags": ["hallway", "corridor", "interior", "entrance"]}
    assert relevance("house entrance hallway", sparrow["tags"]) < .5
    assert relevant([sparrow, hall], "house entrance hallway") == [hall]
    assert relevance("counting money", ["money", "count", "cash"]) == 1.0


def test_junk_stock_is_never_used():
    from reelpilot.web.stock import relevant
    plate = {"id": 1, "tags": ["phone", "green screen", "hand"], "url": "https://x/phone-green-screen"}
    real = {"id": 2, "tags": ["phone", "hand", "scrolling"], "url": "https://x/phone-scrolling"}
    assert relevant([plate, real], "phone hand") == [real]


def test_at_most_two_cutaways_and_none_at_the_end():
    from reelpilot.engine.director import BROLL_MAX
    w = words(200)                                                 # 100 s of speech
    plan = parse_plan({"broll": [{"first": f, "last": f + 4, "query": "busy cafe"} for f in range(10, 190, 30)],
                       "punch": []}, w)
    assert len(plan.broll) == BROLL_MAX


@needs_ffmpeg
def test_green_screen_plates_are_detected_by_picture(tmp_path):
    import subprocess

    from reelpilot.web.stock import CHROMA_LIMIT, chroma_share
    plate, scene = tmp_path / "plate.mp4", tmp_path / "scene.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xd04040:s=320x180:d=4",
                    "-vf", "drawbox=x=120:y=30:w=60:h=120:color=0x00ff00:t=fill", str(plate)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x4caf50:s=320x180:d=4",   # grass
                    "-vf", "drawbox=x=0:y=0:w=320:h=70:color=0x87ceeb:t=fill", str(scene)], check=True)  # sky
    assert chroma_share(plate) > CHROMA_LIMIT
    assert chroma_share(scene) < CHROMA_LIMIT
