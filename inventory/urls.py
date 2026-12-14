from django.urls import path

from . import views

urlpatterns = [
    path("bottles/", views.BottleListView.as_view(), name="bottle_list"),
    path("bottles/<int:pk>/", views.BottleDetailView.as_view(), name="bottle_detail"),
    path("bottles/add/", views.BottleCreateView.as_view(), name="bottle_add"),
    path("bottles/<int:pk>/edit/", views.BottleUpdateView.as_view(), name="bottle_edit"),
    path("bottles/<int:pk>/sipping/", views.bottle_set_sipping, name="bottle_set_sipping"),
    path("bottles/<int:pk>/fill/", views.bottle_set_fill, name="bottle_set_fill"),
    path("bottles/<int:pk>/status/", views.bottle_set_status, name="bottle_set_status"),
    # htmx product picker partials for the bottle form
    path("products/search/", views.product_search, name="product_search"),
    path("products/picker/", views.product_picker, name="product_picker"),
    path("products/new-fields/", views.product_new_fields, name="product_new_fields"),
    path("products/<int:pk>/choose/", views.product_choose, name="product_choose"),
]
