from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from accounts.services import is_platform_admin
from .forms import ArticleForm, StockMovementForm, SupplierForm, SupplyOrderForm, SupplyOrderLineFormSet
from .models import SupplyOrder
from .services import (
    cancel_supply_order,
    create_supply_order_with_lines,
    delete_article,
    get_articles_queryset,
    get_magasin_stats,
    get_movements_queryset,
    get_suppliers_queryset,
    get_supply_orders_queryset,
    receive_supply_order,
    receive_supply_order_partial,
    record_stock_movement,
    require_magasin_access,
    resolve_target_institution,
    revert_partial_reception,
    update_supply_order_with_lines,
)


# liste article, liste de mouvement, et aussi pagination :

@login_required
def article_list_view(request):
    """Affiche les statistiques de stock en TND, l'inventaire filtrable et les derniers mouvements paginés."""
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

    movements_qs = get_movements_queryset(request.user)
    paginator = Paginator(movements_qs, 10)
    mv_page_number = request.GET.get("mv_page") or request.GET.get("page")
    movements_page = paginator.get_page(mv_page_number)

    mv_query_params = request.GET.copy()
    mv_query_params.pop("mv_page", None)
    mv_query_params.pop("page", None)

    return render(
        request,
        "magasin/article_list.html",
        {
            "articles": articles,
            "recent_movements": movements_page,
            "movements_page": movements_page,
            "mv_query_string": mv_query_params.urlencode(),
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
    """Liste les bons de commande multi-lignes avec filtres par texte et statut."""
    require_magasin_access(request.user)
    orders = get_supply_orders_queryset(request.user).prefetch_related("lines__article")

    status = request.GET.get("status", "").strip()
    if status in dict(SupplyOrder.Status.choices):
        orders = orders.filter(status=status)

    query = request.GET.get("q", "").strip()
    if query:
        # Recherche sur l'en-tête et les lignes d'articles associées via `lines__article`
        orders = orders.filter(
            Q(reference__icontains=query)
            | Q(supplier__name__icontains=query)
            | Q(lines__article__name__icontains=query)
            | Q(lines__article__sku__icontains=query)
        ).distinct()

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
    """Crée un bon de commande multi-lignes avec pré-remplissage optionnel (?article=<id>)."""
    require_magasin_access(request.user)
    articles_qs = get_articles_queryset(request.user)
    suppliers_qs = get_suppliers_queryset(request.user)

    # Pré-remplissage optionnel depuis une alerte de stock bas (?article=<id>)
    initial_order_data = {}
    initial_lines_data = []
    preselected_article = None

    article_param = request.GET.get("article", "").strip()
    if article_param.isdigit():
        preselected_article = articles_qs.filter(pk=int(article_param), is_active=True).first()
        if preselected_article:
            if preselected_article.supplier_id and preselected_article.supplier.is_active:
                initial_order_data["supplier"] = preselected_article.supplier

            suggested_qty = max(
                preselected_article.min_stock_threshold - preselected_article.quantity_in_stock,
                Decimal("1.00"),
            ).quantize(Decimal("0.01"))

            initial_lines_data.append(
                {
                    "article": preselected_article.pk,
                    "ordered_quantity": suggested_qty,
                    "unit_price_tnd": preselected_article.unit_price_tnd,
                }
            )

    if request.method == "POST":
        form = SupplyOrderForm(
            request.POST,
            actor=request.user,
            suppliers_queryset=suppliers_qs,
        )
        formset = SupplyOrderLineFormSet(
            request.POST,
            articles_queryset=articles_qs,
        )

        if form.is_valid() and formset.is_valid():
            order = form.save(commit=False)
            lines_payload = [
                lf.cleaned_data
                for lf in formset.forms
                if lf.cleaned_data and not lf.cleaned_data.get("DELETE")
            ]
            try:
                saved_order = create_supply_order_with_lines(
                    user=request.user,
                    order=order,
                    lines_data=lines_payload,
                )
                messages.success(
                    request,
                    f"Bon d'approvisionnement « {saved_order.reference} » enregistré ({saved_order.total_amount_tnd} TND).",
                )
                return redirect("magasin:supply_order_list")
            except (PermissionDenied, ValidationError) as exc:
                form.add_error(None, getattr(exc, "message", str(exc)))
    else:
        form = SupplyOrderForm(
            initial=initial_order_data,
            actor=request.user,
            suppliers_queryset=suppliers_qs,
        )
        formset = SupplyOrderLineFormSet(
            initial=initial_lines_data,
            articles_queryset=articles_qs,
        )

    return render(
        request,
        "magasin/supply_order_form.html",
        {
            "form": form,
            "formset": formset,
            "preselected_article": preselected_article,
        },
    )


@login_required
def supply_order_update_view(request, pk: int):
    """Modifie un bon de commande multi-lignes tant qu'il est en brouillon ou commandé."""
    require_magasin_access(request.user)
    orders_qs = get_supply_orders_queryset(request.user).prefetch_related("lines__article")
    order = get_object_or_404(orders_qs, pk=pk)

    if order.status in (
        SupplyOrder.Status.RECEIVED,
        SupplyOrder.Status.CANCELLED,
        SupplyOrder.Status.PARTIAL,
    ):
        messages.warning(
            request,
            f"Le bon « {order.reference} » ({order.get_status_display()}) ne peut plus être modifié.",
        )
        return redirect("magasin:supply_order_list")

    articles_qs = get_articles_queryset(request.user)
    suppliers_qs = get_suppliers_queryset(request.user)

    if request.method == "POST":
        form = SupplyOrderForm(
            request.POST,
            instance=order,
            actor=request.user,
            suppliers_queryset=suppliers_qs,
        )
        formset = SupplyOrderLineFormSet(
            request.POST,
            instance=order,
            articles_queryset=articles_qs,
        )
        if form.is_valid() and formset.is_valid():
            updated_order = form.save(commit=False)
            lines_payload = [
                lf.cleaned_data
                for lf in formset.forms
                if lf.cleaned_data and not lf.cleaned_data.get("DELETE")
            ]
            try:
                saved_order = update_supply_order_with_lines(
                    user=request.user,
                    order_id=order.pk,
                    updated_order=updated_order,
                    lines_data=lines_payload,
                )
                messages.success(
                    request,
                    f"Bon d'approvisionnement « {saved_order.reference} » mis à jour ({saved_order.total_amount_tnd} TND).",
                )
                return redirect("magasin:supply_order_list")
            except (PermissionDenied, ValidationError) as exc:
                form.add_error(None, getattr(exc, "message", str(exc)))
    else:
        form = SupplyOrderForm(
            instance=order,
            actor=request.user,
            suppliers_queryset=suppliers_qs,
        )
        formset = SupplyOrderLineFormSet(
            instance=order,
            articles_queryset=articles_qs,
        )

    return render(
        request,
        "magasin/supply_order_form.html",
        {
            "form": form,
            "formset": formset,
            "order": order,
            "is_update": True,
        },
    )


@require_POST
@login_required
def supply_order_receive_view(request, pk: int):
    """Valide la réception totale du reliquat d'un bon de commande et met à jour le stock."""
    require_magasin_access(request.user)
    try:
        order = receive_supply_order(user=request.user, order_id=pk)
        messages.success(
            request,
            f"Réception validée pour le bon « {order.reference} » ({order.lines_count} ligne(s), statut : {order.get_status_display()}).",
        )
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("magasin:supply_order_list")


@login_required
def supply_order_receive_partial_view(request, pk: int):
    """Écran et traitement d'une réception partielle ou totale approuvée article par article."""
    require_magasin_access(request.user)
    orders_qs = get_supply_orders_queryset(request.user).prefetch_related("lines__article")
    order = get_object_or_404(orders_qs, pk=pk)

    if order.status in (SupplyOrder.Status.RECEIVED, SupplyOrder.Status.CANCELLED):
        messages.warning(
            request,
            f"Le bon « {order.reference} » ({order.get_status_display()}) ne peut plus être réceptionné.",
        )
        return redirect("magasin:supply_order_list")

    if request.method == "POST":
        bl_reference = request.POST.get("bl_reference", "").strip()
        receipts: dict[int, Decimal] = {}
        error_msg = None

        for line in order.lines.all():
            is_approved = request.POST.get(f"approve_{line.pk}") == "1"
            raw_val = (request.POST.get(f"qty_{line.pk}") or "").strip().replace(",", ".")

            if not raw_val:
                if is_approved:
                    remaining = (line.ordered_quantity or Decimal("0.00")) - (
                        line.received_quantity or Decimal("0.00")
                    )
                    if remaining > Decimal("0.00"):
                        receipts[line.pk] = remaining
                continue

            try:
                qty = Decimal(raw_val)
            except InvalidOperation:
                error_msg = f"Quantité invalide pour l'article « {line.article.name} »."
                break

            if qty < Decimal("0.00"):
                error_msg = f"La quantité pour « {line.article.name} » ne peut pas être négative."
                break

            if qty > Decimal("0.00"):
                if not is_approved:
                    error_msg = (
                        f"Veuillez cocher « Approuver » pour l'article « {line.article.name} » "
                        f"avant de valider sa réception."
                    )
                    break
                receipts[line.pk] = qty

        if not error_msg and not receipts:
            error_msg = "Approuvez au moins un article avec une quantité supérieure à zéro."

        if not error_msg:
            try:
                updated_order = receive_supply_order_partial(
                    user=request.user,
                    order_id=order.pk,
                    receipts=receipts,
                    bl_reference=bl_reference,
                )
                messages.success(
                    request,
                    f"Réception approuvée pour {len(receipts)} article(s) sur « {updated_order.reference} » "
                    f"(statut : {updated_order.get_status_display()}).",
                )
                return redirect("magasin:supply_order_list")
            except (PermissionDenied, ValidationError) as exc:
                error_msg = getattr(exc, "message", str(exc))

        if error_msg:
            messages.error(request, error_msg)

    return render(
        request,
        "magasin/supply_order_receive_partial.html",
        {
            "order": order,
            "lines": order.lines.all(),
        },
    )


@require_POST
@login_required
def supply_order_cancel_view(request, pk: int):
    """Annule un bon de commande non réceptionné."""
    require_magasin_access(request.user)
    try:
        order = cancel_supply_order(user=request.user, order_id=pk)
        messages.info(request, f"Bon de commande « {order.reference} » annulé.")
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("magasin:supply_order_list")


@login_required
def supply_order_print_view(request, pk: int):
    """Affiche une fiche imprimable format A4 d'un bon de commande multi-lignes en TND."""
    require_magasin_access(request.user)
    orders_qs = get_supply_orders_queryset(request.user).prefetch_related("lines__article")
    order = get_object_or_404(orders_qs, pk=pk)

    return render(
        request,
        "magasin/supply_order_print.html",
        {
            "order": order,
            "lines": order.lines.all(),
        },
    )



@login_required
def supply_order_revert_partial_view(request, pk: int):
    """Annule la réception partielle d'un bon de commande et le repasse en statut Commandé."""
    require_magasin_access(request.user)

    if request.method != "POST":
        return redirect("magasin:supply_order_list")

    orders_qs = get_supply_orders_queryset(request.user)
    order = get_object_or_404(orders_qs, pk=pk)
    reason = request.POST.get("reason", "").strip()

    try:
        updated_order = revert_partial_reception(
            user=request.user,
            order_id=order.pk,
            reason=reason,
        )
        messages.success(
            request,
            f"Réception partielle annulée pour le bon « {updated_order.reference} » "
            f"(statut remis à : {updated_order.get_status_display()}).",
        )
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("magasin:supply_order_list")