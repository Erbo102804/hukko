from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import views

urlpatterns = [
    path("auth/signup", views.SignupView.as_view()),
    path("auth/login", views.LoginView.as_view()),
    path("auth/refresh", TokenRefreshView.as_view()),
    path("me", views.MeView.as_view()),
    path("2fa", views.TwoFactorView.as_view()),
    path("2fa/setup", views.TwoFactorSetupView.as_view()),
    path("2fa/enable", views.TwoFactorEnableView.as_view()),
    path("2fa/disable", views.TwoFactorDisableView.as_view()),
]
