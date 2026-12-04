from django.urls import include, path

from assistance.drawing import DrawingView
from assistance.page import PageView
from assistance import desktop_api
from assistance.views import LocateView, SceneView, health

urlpatterns = [
    path("api/health/", health),
    path("api/v1/scene/", SceneView.as_view()),
    path("api/v1/locate/", LocateView.as_view()),
    path("api/v1/drawing/", DrawingView.as_view()),
    path("api/v1/page/", PageView.as_view()),
    path("api/v1/vision/", desktop_api.Vision.as_view()),
    path("api/v1/vision/sessions/<str:token>/", desktop_api.VisionSession.as_view()),
    path("api/v1/documents/", desktop_api.Documents.as_view()),
    path("api/v1/documents/<str:token>/", desktop_api.Document.as_view()),
    path("api/v1/documents/<str:token>/pages/<int:number>/", desktop_api.DocumentPage.as_view()),
    path("api/v1/documents/<str:token>/pages/<int:number>/transcribe/", desktop_api.Transcribe.as_view()),
    path("api/v1/documents/<str:token>/search/", desktop_api.Search.as_view()),
    path("api/v1/documents/<str:token>/ask/", desktop_api.Ask.as_view()),
    path("api/v1/", include("care.urls")),
]
