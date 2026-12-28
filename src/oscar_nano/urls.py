from django.urls import path

from .views import NanoStatusView

app_name = "oscar_nano"

urlpatterns = [
    path("<str:order_number>/<str:hash>/", NanoStatusView.as_view(), name="status"),
]
