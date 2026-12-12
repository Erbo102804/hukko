from django.urls import path

from . import views

api = [
    path("accounts", views.AccountsView.as_view()),
    path("accounts/tiktok/creator", views.TikTokCreatorView.as_view()),
    path("accounts/<str:key>/connect", views.ConnectView.as_view()),
    path("accounts/<str:key>", views.DisconnectView.as_view()),
    path("videos/<str:job_id>/publish", views.PublishView.as_view()),
]

public = [
    path("oauth/<str:key>/callback", views.OAuthCallbackView.as_view()),
    path("media/tiktok/<str:post_id>", views.TikTokMediaView.as_view()),
]
