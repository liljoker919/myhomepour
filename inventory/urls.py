from django.urls import path

from . import views

urlpatterns = [
    path("bottles/", views.BottleListView.as_view(), name="bottle_list"),
    path("bottles/<int:pk>/", views.BottleDetailView.as_view(), name="bottle_detail"),
    path("bottles/<int:pk>/edit/", views.BottleEditPlaceholderView.as_view(), name="bottle_edit"),
    path("bottles/<int:pk>/sipping/", views.bottle_set_sipping, name="bottle_set_sipping"),
]
