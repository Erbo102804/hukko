from django.urls import path

from . import strategy_views, views

urlpatterns = [
    path("trends", views.TrendsView.as_view()),
    path("viral/options", views.ViralOptionsView.as_view()),
    path("viral", views.ViralView.as_view()),
    path("storyboard", views.StoryboardView.as_view()),
    path("strategy", strategy_views.StrategyView.as_view()),
    path("strategy/channels", strategy_views.ChannelSearchView.as_view()),
    path("profile", strategy_views.ProfileView.as_view()),
    path("profile/apply", strategy_views.ProfileApplyView.as_view()),
]
