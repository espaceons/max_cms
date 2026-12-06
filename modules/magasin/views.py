from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.services import is_platform_admin
from .forms import ArticleForm, StockMovementForm, SupplierForm, SupplyOrderForm
from .models import SupplyOrder
from .services import (
    cancel_supply_order,
    delete_article,
    get_articles_queryset,
    get_magasin_stats,
    get_movements_queryset,
    get_suppliers_queryset,
    get_supply_orders_queryset,
    receive_supply_order,
    record_stock_movement,
    require_magasin_access,
    resolve_target_institution,
)


@login_required
def article_list_view(request):
    """Affiche les statistiques de stock en TND, l'inventaire filtrable et les derniers mouvements."""
    require_magasin_access(request.user)
    base_articles = get_articles_queryset(request.user).order_by("name", "sku")
    stats = get_magasin_stats(base_articles)

    articles = base_articles
    query = request.GET.get("q", "").strip()
    if query:
        articles = articles.filter(
            Q(name__icontains=query)
            | Q(sku__icontains=query)
            | Q(category__icontains=query)
            | Q(location__icontains=query)
        )

    only_low_stock = request.GET.get("low_stock") == "1"
    if only_low_stock:
        low_ids = [art.pk for art in articles if art.is_low_stock]
        articles = articles.filter(pk__in=low_ids)

    recent_movements = get_movements_queryset(request.user)[:15]

    return render(
        request,
        "magasin/article_list.html",
        {
            "articles": articles,
            "recent_movements": recent_movements,
            "query": query,
            "only_low_stock": only_low_stock,
            "stats": stats,
        },
    )


@login_required
def article_create_view(request):
    """Crée un nouvel article rattaché à l'établissement résolu."""
    require_magasin_access(request.user)

    if request.method == "POST":
        form = ArticleForm(request.POST, actor=request.user)
        if form.is_valid():
            article = form.save(commit=False)
            try:
                article.institution = resolve_target_institution(
                    request.user,
                    form.cleaned_data.get("institution"),
                )
                article.save()
                messages.success(request, f"Article « {article.name} » ajouté au magasin.")
                return redirect("magasin:list")
            except ValidationError as exc:
                form.add_error(None, exc.message)
    else:
        form = ArticleForm(actor=request.user)

    return render(request, "magasin/article_form.html", {"form": form, "is_create": True})


@login_required
def article_update_view(request, pk: int):
    """Modifie un article existant en préservant son établissement d'origine hors Super Admin."""
    require_magasin_access(request.user)
    queryset = get_articles_queryset(request.user)
    article = get_object_or_404(queryset, pk=pk)

    if request.method == "POST":
        form = ArticleForm(request.POST, instance=article, actor=request.user)
        if form.is_valid():
            updated = form.save(commit=False)
            if not is_platform_admin(request.user):
                updated.institution = article.institution
            updated.save()
            messages.success(request, f"Article « {updated.name} » mis à jour.")
            return redirect("magasin:list")
    else:
        form = ArticleForm(instance=article, actor=request.user)

    return render(
        request,
        "magasin/article_form.html",
        {"form": form, "article": article, "is_create": False},
    )


@require_POST
@login_required
def article_delete_view(request, pk: int):
    """Supprime un article via le service sécurisé."""
    require_magasin_access(request.user)
    queryset = get_articles_queryset(request.user)
    article = get_object_or_404(queryset, pk=pk)

    try:
        deleted_label = delete_article(user=request.user, article=article)
        messages.success(request, f"Article « {deleted_label} » supprimé.")
    except PermissionDenied as exc:
        messages.error(request, str(exc))

    return redirect("magasin:list")


@login_required
def movement_create_view(request, article_pk: int | None = None):
    """Enregistre une entrée, sortie ou ajustement de stock avec bon, fournisseur et bénéficiaire."""
    require_magasin_access(request.user)
    articles_qs = get_articles_queryset(request.user)
    suppliers_qs = get_suppliers_queryset(request.user)
    initial_article = get_object_or_404(articles_qs, pk=article_pk) if article_pk else None

    if request.method == "POST":
        form = StockMovementForm(
            request.POST,
            articles_queryset=articles_qs,
            suppliers_queryset=suppliers_qs,
            initial_article=initial_article,
        )
        if form.is_valid():
            try:
                movement = record_stock_movement(
                    user=request.user,
                    article=form.cleaned_data["article"],
                    movement_type=form.cleaned_data["movement_type"],
                    quantity=form.cleaned_data["quantity"],
                    supplier=form.cleaned_data.get("supplier"),
                    reference_doc=form.cleaned_data.get("reference_doc", ""),
                    recipient=form.cleaned_data.get("recipient", ""),
                    note=form.cleaned_data.get("note", ""),
                )
                messages.success(
                    request,
                    f"Mouvement enregistré ({movement.get_movement_type_display()}) sur « {movement.article.name} ».",
                )
                return redirect("magasin:list")
            except ValidationError as exc:
                form.add_error(None, exc.message)
    else:
        form = StockMovementForm(
            articles_queryset=articles_qs,
            suppliers_queryset=suppliers_qs,
            initial_article=initial_article,
        )

    return render(
        request,
        "magasin/movement_form.html",
        {"form": form, "initial_article": initial_article},
    )


@login_required
def supplier_list_view(request):
    """Liste les fournisseurs de l'établissement."""
    require_magasin_access(request.user)
    suppliers = get_suppliers_queryset(request.user).order_by("name")
    return render(request, "magasin/supplier_list.html", {"suppliers": suppliers})


@login_required
def supplier_create_view(request):
    """Crée un nouveau fournisseur pour l'établissement."""
    require_magasin_access(request.user)

    if request.method == "POST":
        form = SupplierForm(request.POST, actor=request.user)
        if form.is_valid():
            supplier = form.save(commit=False)
            try:
                supplier.institution = resolve_target_institution(
                    request.user,
                    form.cleaned_data.get("institution"),
                )
                supplier.save()
                messages.success(request, f"Fournisseur « {supplier.name} » ajouté.")
                return redirect("magasin:supplier_list")
            except ValidationError as exc:
                form.add_error(None, exc.message)
    else:
        form = SupplierForm(actor=request.user)

    return render(request, "magasin/supplier_form.html", {"form": form, "is_create": True})


@login_required
def supplier_update_view(request, pk: int):
    """Modifie un fournisseur existant."""
    require_magasin_access(request.user)
    queryset = get_suppliers_queryset(request.user)
    supplier = get_object_or_404(queryset, pk=pk)

    if request.method == "POST":
        form = SupplierForm(request.POST, instance=supplier, actor=request.user)
        if form.is_valid():
            updated = form.save(commit=False)
            if not is_platform_admin(request.user):
                updated.institution = supplier.institution
            updated.save()
            messages.success(request, f"Fournisseur « {updated.name} » mis à jour.")
            return redirect("magasin:supplier_list")
    else:
        form = SupplierForm(instance=supplier, actor=request.user)

    return render(
        request,
        "magasin/supplier_form.html",
        {"form": form, "supplier": supplier, "is_create": False},
    )


@login_required
def supply_order_list_view(request):
    """Liste les bons d'approvisionnement avec filtres par texte et statut."""
    require_magasin_access(request.user)
    orders = get_supply_orders_queryset(request.user)

    status = request.GET.get("status", "").strip()
    if status in dict(SupplyOrder.Status.choices):
        orders = orders.filter(status=status)

    query = request.GET.get("q", "").strip()
    if query:
        orders = orders.filter(
            Q(reference__icontains=query)
            | Q(supplier__name__icontains=query)
            | Q(article__name__icontains=query)
            | Q(article__sku__icontains=query)
        )

    return render(
        request,
        "magasin/supply_order_list.html",
        {
            "orders": orders,
            "status_filter": status,
            "status_choices": SupplyOrder.Status.choices,
            "query": query,
        },
    )


@login_required
def supply_order_create_view(request):
    """Crée un bon d'approvisionnement en vérifiant la cohérence d'établissement."""
    require_magasin_access(request.user)
    articles_qs = get_articles_queryset(request.user)
    suppliers_qs = get_suppliers_queryset(request.user)

    if request.method == "POST":
        form = SupplyOrderForm(
            request.POST,
            actor=request.user,
            suppliers_queryset=suppliers_qs,
            articles_queryset=articles_qs,
        )
        if form.is_valid():
            order = form.save(commit=False)
            try:
                order.institution = resolve_target_institution(
                    request.user,
                    form.cleaned_data.get("institution"),
                )
                if (
                    order.article.institution_id != order.institution_id
                    or order.supplier.institution_id != order.institution_id
                ):
                    raise ValidationError(
                        "L'article et le fournisseur doivent appartenir à l'établissement sélectionné."
                    )
                if order.status == SupplyOrder.Status.RECEIVED:
                    order.status = SupplyOrder.Status.ORDERED
                order.created_by = request.user
                order.save()
                messages.success(
                    request,
                    f"Bon d'approvisionnement « {order.reference} » enregistré ({order.total_amount_tnd} TND).",
                )
                return redirect("magasin:supply_order_list")
            except ValidationError as exc:
                form.add_error(None, exc.message)
    else:
        form = SupplyOrderForm(
            actor=request.user,
            suppliers_queryset=suppliers_qs,
            articles_queryset=articles_qs,
        )

    return render(request, "magasin/supply_order_form.html", {"form": form})


@require_POST
@login_required
def supply_order_receive_view(request, pk: int):
    """Valide la réception d'un bon d'approvisionnement et met à jour le stock."""
    require_magasin_access(request.user)
    try:
        order = receive_supply_order(user=request.user, order_id=pk)
        messages.success(
            request,
            f"Réception validée pour « {order.reference} » : +{order.ordered_quantity} sur « {order.article.name} ».",
        )
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("magasin:supply_order_list")


@require_POST
@login_required
def supply_order_cancel_view(request, pk: int):
    """Annule un bon d'approvisionnement non réceptionné."""
    require_magasin_access(request.user)
    try:
        order = cancel_supply_order(user=request.user, order_id=pk)
        messages.info(request, f"Bon d'approvisionnement « {order.reference} » annulé.")
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("magasin:supply_order_list")