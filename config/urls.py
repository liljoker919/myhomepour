from django.contrib import admin
from django.urls import include, path

from core.views import healthz, home, manifest

admin.site.site_header = "myhomepour admin"
admin.site.site_title = "myhomepour"
admin.site.index_title = "Home bar"

urlpatterns = [
    path("", home, name="home"),
    # At the site root, not under /static/, so the installed app's scope is "/".
    path("manifest.webmanifest", manifest, name="manifest"),
    path("healthz/", healthz, name="healthz"),
    path("accounts/", include("accounts.urls")),
    path("", include("inventory.urls")),
    path("admin/", admin.site.urls),
]
