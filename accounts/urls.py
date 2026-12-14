from django.urls import include, path

from . import views

urlpatterns = [
    path("household/new/", views.household_create, name="household_create"),
    # login, logout, password_change(_done), password_reset(_done/_confirm/_complete)
    path("", include("django.contrib.auth.urls")),
]
