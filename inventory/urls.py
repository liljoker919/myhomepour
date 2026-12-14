from django.urls import path

from . import views

urlpatterns = [
    path("bottles/", views.BottleListView.as_view(), name="bottle_list"),
    path("bottles/<int:pk>/", views.BottleDetailView.as_view(), name="bottle_detail"),
]
