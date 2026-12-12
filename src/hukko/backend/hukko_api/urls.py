from django.http import JsonResponse
from django.urls import include, path

from social.urls import api as social_api, public as social_public

urlpatterns = [
    path("api/", include("accounts.urls")),
    path("api/", include(social_api)),
    path("api/", include("studio.urls")),
    path("api/", include("growth.urls")),
    path("api/", include("billing.urls")),
    *social_public,
    path("health", lambda request: JsonResponse({"ok": True})),
]
