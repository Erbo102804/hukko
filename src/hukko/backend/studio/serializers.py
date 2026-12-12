"""What the API shows about jobs and posts (never server file paths)."""
from __future__ import annotations

import json

from rest_framework import serializers

from reelpilot.engine.styles import STYLES

from .models import Job, Post


class PostSerializer(serializers.ModelSerializer):
    class Meta:
        model = Post
        fields = ["id", "platform", "status", "title", "privacy", "url", "error"]


class JobSerializer(serializers.ModelSerializer):
    style_name = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    posts = PostSerializer(many=True, read_only=True)

    class Meta:
        model = Job
        fields = ["id", "status", "stage", "edit_style", "style_name", "source_name", "error",
                  "created_at", "result", "posts"]

    def get_style_name(self, job: Job) -> str:
        style = STYLES.get(job.edit_style)
        return style.name if style else job.edit_style

    def get_result(self, job: Job):
        if not job.result:
            return None
        return {k: v for k, v in job.result.items() if k != "output"}


class UploadSerializer(serializers.Serializer):
    LANGS = ["ru", "en", "uk", "kk", "ky", "uz", "es", "de", "fr", "tr"]

    language = serializers.ChoiceField(choices=LANGS, required=False, allow_blank=True, default="")
    edit_style = serializers.CharField(required=False, default="classic", max_length=40)
    broll = serializers.BooleanField(required=False, default=True)
    broll_hints = serializers.CharField(required=False, allow_blank=True, default="", max_length=600)
    uploads = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)

    def validate_uploads(self, value: str) -> list[str]:
        """JSON list of ids from /api/uploads (big phone videos sent in pieces)."""
        if not value.strip():
            return []
        try:
            ids = json.loads(value)
        except ValueError:
            raise serializers.ValidationError("Неверный список загрузок") from None
        if not isinstance(ids, list):
            raise serializers.ValidationError("Неверный список загрузок")
        return [str(x) for x in ids]

    def validate_edit_style(self, value: str) -> str:
        if value not in STYLES:
            raise serializers.ValidationError("Выберите один из доступных стилей монтажа")
        return value


class ReEditSerializer(serializers.Serializer):
    edit_style = serializers.CharField(required=False, allow_blank=True, default="", max_length=40)
