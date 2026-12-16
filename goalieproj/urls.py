from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [path("", include("goalies.urls"))]

# The admin panel is only switched on for local development (DJANGO_DEBUG=1), never on the public site.
if settings.DEBUG:
    urlpatterns.insert(0, path("admin/", admin.site.urls))
