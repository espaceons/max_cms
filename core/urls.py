# core/urls.py
from django.urls import path
from . import views

app_name = "core"

urlpatterns = [
    path("", views.landing_page_view, name="landing"),

    path("dashboard/", views.dashboard_view, name="dashboard"),

    path("institutions/", views.institution_list_view, name="institution_list"),
    path("institutions/new/", views.institution_create_view, name="institution_create"),
    path("institutions/<int:pk>/edit/", views.institution_update_view, name="institution_update"),
    path("institutions/<int:pk>/toggle/", views.institution_toggle_active_view, name="institution_toggle"),

    path("demo/", views.demo_access_view, name="demo_access"),
    path("demo-requests/", views.demo_request_list_view, name="demo_request_list"),
    path("demo-requests/<int:pk>/toggle-processed/", views.demo_request_toggle_processed_view, name="demo_request_toggle_processed"),
    path("demo-requests/<int:pk>/provision/", views.demo_request_provision_view, name="demo_request_provision"),
    path("demo-requests/<int:pk>/delete/", views.demo_request_delete_view, name="demo_request_delete"),
]