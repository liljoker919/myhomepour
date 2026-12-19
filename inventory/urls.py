from django.urls import path

from . import views

urlpatterns = [
    path("photos/<path:path>", views.bottle_photo, name="bottle_photo"),
    path("bottles/", views.BottleListView.as_view(), name="bottle_list"),
    path("bottles/<int:pk>/", views.BottleDetailView.as_view(), name="bottle_detail"),
    path("bottles/add/", views.BottleCreateView.as_view(), name="bottle_add"),
    path("bottles/move/", views.bottle_move, name="bottle_move"),
    path("bottles/<int:pk>/edit/", views.BottleUpdateView.as_view(), name="bottle_edit"),
    path("bottles/<int:pk>/sipping/", views.bottle_set_sipping, name="bottle_set_sipping"),
    path("bottles/<int:pk>/fill/", views.bottle_set_fill, name="bottle_set_fill"),
    path("bottles/<int:pk>/status/", views.bottle_set_status, name="bottle_set_status"),
    path(
        "bottles/<int:bottle_pk>/tastings/add/",
        views.TastingCreateView.as_view(),
        name="tasting_add",
    ),
    path("tastings/<int:pk>/edit/", views.TastingUpdateView.as_view(), name="tasting_edit"),
    path("tastings/<int:pk>/delete/", views.TastingDeleteView.as_view(), name="tasting_delete"),
    path("pantry/", views.PantryListView.as_view(), name="pantry_list"),
    path("pantry/add/", views.PantryItemCreateView.as_view(), name="pantry_add"),
    path("pantry/<int:pk>/edit/", views.PantryItemUpdateView.as_view(), name="pantry_edit"),
    path("pantry/<int:pk>/stock/", views.pantry_set_stock, name="pantry_set_stock"),
    path("locations/", views.LocationListView.as_view(), name="location_list"),
    path("locations/add/", views.LocationCreateView.as_view(), name="location_add"),
    path("locations/<int:pk>/edit/", views.LocationUpdateView.as_view(), name="location_edit"),
    path("locations/<int:pk>/delete/", views.LocationDeleteView.as_view(), name="location_delete"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product_detail"),
    path("products/<int:pk>/edit/", views.ProductUpdateView.as_view(), name="product_edit"),
    path("review/", views.review_queue, name="review_queue"),
    path("review/bottles/<int:pk>/done/", views.review_bottle_done, name="review_bottle_done"),
    path("review/pantry/<int:pk>/done/", views.review_pantry_done, name="review_pantry_done"),
    path("export/inventory.csv", views.inventory_export, name="inventory_export"),
    # htmx product picker partials for the bottle form
    path("products/search/", views.product_search, name="product_search"),
    path("products/picker/", views.product_picker, name="product_picker"),
    path("products/new-fields/", views.product_new_fields, name="product_new_fields"),
    path("products/<int:pk>/choose/", views.product_choose, name="product_choose"),
]
