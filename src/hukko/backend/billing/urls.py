from django.urls import path

from . import views

urlpatterns = [
    path("billing/options", views.OptionsView.as_view()),
    path("billing/checkout/<str:plan>", views.CheckoutView.as_view()),
    path("billing/webhook", views.WebhookView.as_view()),
]
