"""Editing jobs, social accounts, publications, strategies and profile audits."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


def _hex_id() -> str:
    return uuid.uuid4().hex


class Job(models.Model):
    """One uploaded video (or several clips joined) and the reel edited from it."""

    STATUSES = [("queued", "В очереди"), ("processing", "Монтируется"), ("done", "Готово"), ("failed", "Ошибка")]

    id = models.CharField(primary_key=True, max_length=32, default=_hex_id, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    stage = models.CharField(max_length=200, null=True, blank=True)
    source_name = models.CharField(max_length=200)
    input_path = models.TextField()
    output_path = models.TextField()
    parts = models.JSONField(default=list, blank=True)           # several clips, joined before editing
    language = models.CharField(max_length=8, null=True, blank=True)
    edit_style = models.CharField(max_length=40, default="classic")
    broll = models.JSONField(default=dict, blank=True)           # {"on": bool, "hints": [stock queries]}
    result = models.JSONField(null=True, blank=True)             # EditResult json
    error = models.TextField(null=True, blank=True)
    deleted = models.BooleanField(default=False)                 # files erased, still counts toward the plan
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "jobs"
        indexes = [models.Index(fields=["user", "created_at"])]
        ordering = ["-created_at"]


class SocialAccount(models.Model):
    """A connected Instagram / TikTok / YouTube account. Tokens are stored encrypted."""

    PLATFORMS = [("youtube", "YouTube"), ("instagram", "Instagram"), ("tiktok", "TikTok")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="social_accounts")
    platform = models.CharField(max_length=20, choices=PLATFORMS)
    name = models.CharField(max_length=200, null=True, blank=True)
    access_token = models.TextField(null=True, blank=True)
    refresh_token = models.TextField(null=True, blank=True)
    expires_at = models.FloatField(null=True, blank=True)        # unix time, as the platform clients expect
    external_id = models.CharField(max_length=200, null=True, blank=True)

    class Meta:
        db_table = "accounts"
        constraints = [models.UniqueConstraint(fields=["user", "platform"], name="one_account_per_platform")]


class Post(models.Model):
    """A reel published (or being published) to one platform."""

    STATUSES = [("queued", "В очереди"), ("uploading", "Загружается"), ("published", "Опубликовано"),
                ("failed", "Ошибка"), ("unknown", "Неизвестно")]

    id = models.CharField(primary_key=True, max_length=32, default=_hex_id, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="posts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="posts")
    platform = models.CharField(max_length=20, choices=SocialAccount.PLATFORMS)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    title = models.CharField(max_length=300)
    description = models.TextField(default="", blank=True)
    privacy = models.CharField(max_length=40)
    external_id = models.CharField(max_length=200, null=True, blank=True)
    url = models.URLField(max_length=500, null=True, blank=True)
    error = models.TextField(null=True, blank=True)
    options = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "posts"
        ordering = ["created_at"]


class Strategy(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="strategies")
    channel = models.CharField(max_length=200, default="", blank=True)
    niche = models.CharField(max_length=200, default="", blank=True)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "strategies"


class Audit(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="audits")
    platform = models.CharField(max_length=20)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audits"
