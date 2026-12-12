"""Regional trends, viral clips in a niche, and the storyboard (idea → shot list)."""
from __future__ import annotations

from pydantic import ValidationError as PydanticError
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from reelpilot.web.storyboard import Idea, StoryboardError
from reelpilot.web.trends import REGIONS
from reelpilot.web.viral import NICHES, REGIONS as VIRAL_REGIONS, ViralError

from .common import Unavailable, Upstream, not_configured
from .tools import tools


class TrendsView(APIView):
    def get(self, request):
        region = request.query_params.get("region", "US")
        if region not in REGIONS:
            raise ValidationError({"detail": "Неизвестная страна"})
        try:
            return Response(tools().trends.get(region))
        except RuntimeError as exc:
            raise Unavailable(str(exc)) from exc


class ViralOptionsView(APIView):
    def get(self, request):
        t = tools()
        return Response({"available": t.viral is not None, "ai": t.coach is not None,
                         "niches": [{"id": k, "name": v[0]} for k, v in NICHES.items()],
                         "regions": list(VIRAL_REGIONS)})


class ViralView(APIView):
    def get(self, request):
        t = tools()
        if t.viral is None:
            not_configured("Анализ трендов ещё не настроен на сервере")
        niche = request.query_params.get("niche", "business")
        region = request.query_params.get("region", "KZ")
        q = request.query_params.get("q", "")[:100]
        topic = q.strip() or (NICHES[niche][0] if niche in NICHES else "")
        analyze = (lambda clips, lang: t.coach(clips, lang, topic)) if t.coach else None
        try:
            return Response(t.viral.get(niche, region, q, analyze=analyze))
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        except ViralError as exc:
            raise Unavailable(str(exc)) from exc


class StoryboardView(APIView):
    throttle_scope = "storyboard"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def get(self, request):
        t = tools()
        return Response({"available": t.storyboarder is not None, "stock": t.stock.site if t.stock else None})

    def post(self, request):
        t = tools()
        if t.storyboarder is None:
            not_configured("Раскадровка включится, когда на сервере подключат Claude")
        try:
            idea = Idea(**{k: v for k, v in request.data.items() if k in Idea.model_fields})
        except PydanticError as exc:
            raise ValidationError({"detail": "Проверьте идею: название до 200 символов, до 8 пунктов"}) from exc
        try:
            board = t.storyboarder(idea)
        except StoryboardError as exc:
            raise Upstream(str(exc)) from exc
        board["stock"] = t.stock.site if t.stock else None
        for shot in board["shots"]:
            shot["previews"] = []
            if t.stock is not None and shot.get("query"):
                try:
                    shot["previews"] = t.stock.previews(shot["query"])
                except Exception:  # previews are a bonus; the storyboard itself is what matters
                    pass
        return Response(board)
