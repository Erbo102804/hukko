"""Celery app: the API only queues work, editing and publishing run in workers.

    celery -A hukko_api worker -l info --concurrency 1
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hukko_api.settings")

app = Celery("hukko")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
