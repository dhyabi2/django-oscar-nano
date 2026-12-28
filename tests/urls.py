from django.urls import include, path

urlpatterns = [path("nano/", include("oscar_nano.urls"))]
