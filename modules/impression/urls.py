from django.urls import path
from . import views

app_name = "impression"

urlpatterns = [
    path("", views.print_request_list_view, name="list"),
    path("new/", views.print_request_create_view, name="create"),
    path("<int:pk>/action/", views.print_request_action_view, name="action"),
    path("pricing/", views.print_pricing_view, name="pricing"),
    path("pricing/<int:institution_id>/", views.print_pricing_view, name="pricing_institution"),
]