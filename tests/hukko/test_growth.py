import pytest

from growth.tools import Tools, set_tools
from studio.models import Job, Strategy

pytestmark = pytest.mark.django_db


class FakeTrends:
    def get(self, region):
        return {"region": region, "items": ["тренд"]}


class FakeStoryboard:
    def __call__(self, idea):
        return {"title": idea.title, "shots": [{"seconds": 5, "say": "Привет", "on_screen": "", "cutaway": "",
                                                "query": "city"}], "tips": []}


class FakeStock:
    site = "Pixabay"

    def previews(self, query):
        return [{"url": f"https://stock/{query}.mp4"}]


class FakeStrategist:
    def __init__(self):
        self.calls = []

    def __call__(self, reels, channel, niche, trending, instagram=None):
        self.calls.append(reels)
        return {"ideas": [{"title": "Идея"}]}


@pytest.fixture
def tools():
    t = Tools(trends=FakeTrends(), storyboarder=FakeStoryboard(), stock=FakeStock(), strategist=FakeStrategist())
    set_tools(t)
    yield t
    set_tools(None)


def test_trends(authed, tools):
    assert authed.get("/api/trends", {"region": "US"}).data["items"] == ["тренд"]
    assert authed.get("/api/trends", {"region": "XX"}).status_code == 400


def test_viral_needs_youtube_key(authed, tools):
    assert authed.get("/api/viral/options").data["available"] is False
    res = authed.get("/api/viral")
    assert res.status_code == 404 and "не настроен" in res.data["detail"]


def test_storyboard(authed, tools):
    res = authed.post("/api/storyboard", {"title": "Как снять рилс"}, format="json")
    assert res.status_code == 200
    assert res.data["shots"][0]["previews"] == [{"url": "https://stock/city.mp4"}]
    assert authed.post("/api/storyboard", {"title": "x" * 300}, format="json").status_code == 400


def test_strategy_from_own_reels_and_cooldown(authed, user, tools):
    state = authed.get("/api/strategy").data
    assert state["available"] is True and state["reels"] == 0
    assert authed.post("/api/strategy", {}, format="json").status_code == 400    # nothing to analyse
    Job.objects.create(user=user, status="done", source_name="s", input_path="/i", output_path="/o",
                       result={"transcript": "Сегодня расскажу про бизнес", "output_seconds": 30})
    res = authed.post("/api/strategy", {"niche": "business"}, format="json")
    assert res.status_code == 200 and res.data["data"]["reels"] == 1
    assert tools.strategist.calls[0][0]["transcript"].startswith("Сегодня")
    assert Strategy.objects.count() == 1
    assert authed.post("/api/strategy", {}, format="json").status_code == 429
    assert authed.get("/api/strategy").data["latest"]["data"]["ideas"]


def test_profile_checks(authed, tools):
    assert authed.post("/api/profile", {"platform": "youtube"}, format="json").status_code == 404   # no auditor
    tools.auditor = lambda profile: {}
    assert authed.post("/api/profile", {"platform": "vk"}, format="json").status_code == 400
    res = authed.post("/api/profile", {"platform": "instagram"}, format="json")
    assert res.status_code == 400 and "Instagram" in res.data["detail"]
    assert authed.post("/api/profile/apply", {"platform": "instagram"}, format="json").status_code == 400
