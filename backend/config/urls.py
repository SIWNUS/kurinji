from django.urls import include, path

from core import api

urlpatterns = [path("api/", include([*api.urls()]))]
