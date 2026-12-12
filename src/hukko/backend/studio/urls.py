from django.urls import path

from . import uploads, views

urlpatterns = [
    path("videos", views.VideoListView.as_view()),
    path("videos/<str:job_id>", views.VideoDetailView.as_view()),
    path("videos/<str:job_id>/reedit", views.ReEditView.as_view()),
    path("videos/<str:job_id>/file", views.VideoFileView.as_view()),
    path("uploads", uploads.UploadStartView.as_view()),
    path("uploads/<str:upload_id>", uploads.UploadPieceView.as_view()),
    path("styles", views.StylesView.as_view()),
    path("plans", views.PlansView.as_view()),
    path("usage", views.UsageView.as_view()),
]
