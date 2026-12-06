from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.CMSLoginView.as_view(), name="login"),
    path("logout/", views.cms_logout_view, name="logout"),
    path("users/", views.user_list_view, name="user_list"),
    path("users/new/", views.user_create_view, name="user_create"),
    path("roles/", views.role_list_view, name="role_list"),
    path("roles/new/", views.role_create_view, name="role_create"),
    path("roles/<int:pk>/edit/", views.role_update_view, name="role_update"),

    path("admins/new/", views.principal_admin_create_view, name="principal_admin_create"),
]