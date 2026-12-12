import pytest
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def isolated(settings, tmp_path, monkeypatch):
    """Files go to a temp folder, Celery runs inline, rate-limit counters start at zero."""
    from django.core.cache import cache

    from hukko_api.celery import app

    settings.MEDIA_ROOT = tmp_path / "media"
    app.conf.task_always_eager = True
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user("a@b.co", "password123", birth_date="1990-01-01")


@pytest.fixture
def authed(api, user):
    res = api.post("/api/auth/login", {"email": "a@b.co", "password": "password123"}, format="json")
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
    return api
