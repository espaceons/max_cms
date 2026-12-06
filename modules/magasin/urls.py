from django.urls import path
from . import views

app_name = "magasin"

urlpatterns = [
    # Tableau de bord stock, articles et mouvements récents
    path("", views.article_list_view, name="list"),

    # CRUD des articles
    path("articles/new/", views.article_create_view, name="article_create"),
    path("articles/<int:pk>/edit/", views.article_update_view, name="article_update"),
    path("articles/<int:pk>/delete/", views.article_delete_view, name="article_delete"),

    # Mouvements de stock
    path("movements/new/", views.movement_create_view, name="movement_create"),
    path("movements/new/<int:article_pk>/", views.movement_create_view, name="movement_create_for_article"),

    # Gestion des fournisseurs
    path("suppliers/", views.supplier_list_view, name="supplier_list"),
    path("suppliers/new/", views.supplier_create_view, name="supplier_create"),
    path("suppliers/<int:pk>/edit/", views.supplier_update_view, name="supplier_update"),

    # Bons d'approvisionnement multi-lignes
    path("orders/", views.supply_order_list_view, name="supply_order_list"),
    path("orders/new/", views.supply_order_create_view, name="supply_order_create"),
    path("orders/<int:pk>/edit/", views.supply_order_update_view, name="supply_order_update"),
    path("orders/<int:pk>/print/", views.supply_order_print_view, name="supply_order_print"),
    path("orders/<int:pk>/receive/", views.supply_order_receive_view, name="supply_order_receive"),
    path( "orders/<int:pk>/receive-partial/", views.supply_order_receive_partial_view, name="supply_order_receive_partial", ),
    path( "orders/<int:pk>/revert-partial/", views.supply_order_revert_partial_view, name="supply_order_revert_partial", ),
    path("orders/<int:pk>/cancel/", views.supply_order_cancel_view, name="supply_order_cancel"),
]