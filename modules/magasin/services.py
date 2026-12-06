from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from accounts.services import (
    is_institution_active_for_user,
    is_platform_admin,
    user_has_feature,
)
from core.models import Institution
from .models import Article, StockMovement, Supplier, SupplyOrder, SupplyOrderLine


def require_magasin_access(user):
    """Vérifie que l'utilisateur dispose du droit d'accéder au module Magasin."""
    if not user_has_feature(user, "can_manage_magasin", module_name="magasin"):
        raise PermissionDenied("Vous n'avez pas l'autorisation d'accéder au module Magasin / Stock.")


def get_articles_queryset(user):
    """Retourne les articles visibles pour l'utilisateur (tous si Super Admin, sinon son établissement)."""
    require_magasin_access(user)
    queryset = Article.objects.select_related("institution", "supplier")
    if is_platform_admin(user):
        return queryset
    if not is_institution_active_for_user(user):
        return queryset.none()
    return queryset.filter(institution=user.institution)


def get_suppliers_queryset(user):
    """Retourne les fournisseurs isolés par établissement."""
    require_magasin_access(user)
    queryset = Supplier.objects.select_related("institution")
    if is_platform_admin(user):
        return queryset
    if not is_institution_active_for_user(user):
        return queryset.none()
    return queryset.filter(institution=user.institution)


def get_movements_queryset(user):
    """Retourne l'historique des mouvements de stock isolé par établissement."""
    require_magasin_access(user)
    queryset = StockMovement.objects.select_related("institution", "article", "supplier", "created_by")
    if is_platform_admin(user):
        return queryset
    if not is_institution_active_for_user(user):
        return queryset.none()
    return queryset.filter(institution=user.institution)


def get_supply_orders_queryset(user):
    """Retourne les bons de commande multi-lignes isolés par établissement."""
    require_magasin_access(user)
    queryset = SupplyOrder.objects.select_related("institution", "supplier", "created_by")
    if is_platform_admin(user):
        return queryset
    if not is_institution_active_for_user(user):
        return queryset.none()
    return queryset.filter(institution=user.institution)


def get_magasin_stats(articles_qs) -> dict:
    """Calcule le nombre d'articles, les alertes de stock et la valorisation totale en TND."""
    total_articles = articles_qs.count()
    out_of_stock_count = articles_qs.filter(quantity_in_stock__lte=Decimal("0.00")).count()
    low_stock_count = articles_qs.filter(quantity_in_stock__lte=F("min_stock_threshold")).count()

    # Calcul SQL direct : somme de (quantité en stock * prix unitaire en TND)
    valuation = (
        articles_qs.aggregate(
            total=Sum(
                ExpressionWrapper(
                    F("quantity_in_stock") * F("unit_price_tnd"),
                    output_field=DecimalField(max_digits=14, decimal_places=3),
                )
            )
        )["total"]
        or Decimal("0.000")
    )

    return {
        "total_articles": total_articles,
        "out_of_stock_count": out_of_stock_count,
        "low_stock_count": low_stock_count,
        "total_valuation_tnd": valuation.quantize(Decimal("0.001")),
    }


def resolve_target_institution(user, form_institution: Institution | None = None) -> Institution:
    """
    Détermine l'établissement cible lors d'une création :
    - Le Super Admin peut choisir l'établissement du formulaire.
    - Un utilisateur d'établissement est toujours forcé sur son propre établissement actif.
    """
    if is_platform_admin(user):
        if not form_institution:
            raise ValidationError("Veuillez sélectionner un établissement.")
        return form_institution
    if not is_institution_active_for_user(user) or not getattr(user, "institution", None):
        raise PermissionDenied("Aucun établissement actif n'est associé à ce compte.")
    return user.institution


def _validate_and_normalize_order_lines(
    *,
    lines_data: list[dict],
    target_institution: Institution,
) -> list[dict]:
    """
    Valide chaque ligne d'un bon de commande multi-lignes :
    - Ignore les lignes vides sans article ni quantité.
    - Vérifie que l'article appartient bien à l'établissement cible.
    - Contrôle que la quantité est strictement positive et le prix TND non négatif.
    """
    valid_lines = []
    for line in lines_data:
        article: Article | None = line.get("article")
        qty: Decimal | None = line.get("ordered_quantity")
        price: Decimal = (
            line.get("unit_price_tnd")
            if line.get("unit_price_tnd") is not None
            else Decimal("0.000")
        )

        # Ignore les lignes vides laissées par l'utilisateur
        if not article and (not qty or qty <= Decimal("0.00")):
            continue

        if not article:
            raise ValidationError("Chaque ligne avec une quantité doit sélectionner un article.")

        if article.institution_id != target_institution.id:
            raise ValidationError(
                f"L'article « {article.name} » n'appartient pas à l'établissement sélectionné."
            )

        if qty is None or qty <= Decimal("0.00"):
            raise ValidationError(
                f"La quantité commandée pour « {article.name} » doit être supérieure à zéro."
            )

        if price < Decimal("0.000"):
            raise ValidationError(
                f"Le prix unitaire en TND pour « {article.name} » ne peut pas être négatif."
            )

        valid_lines.append(
            {
                "article": article,
                "ordered_quantity": qty,
                "unit_price_tnd": price.quantize(Decimal("0.001")),
            }
        )

    if not valid_lines:
        raise ValidationError("Ajoutez au moins une ligne d'article valide au bon de commande.")

    return valid_lines


@transaction.atomic
def delete_article(*, user, article: Article) -> str:
    """Supprime un article après verrouillage ligne et contrôle d'appartenance à l'établissement."""
    require_magasin_access(user)
    locked_article = (
        Article.objects.select_for_update()
        .select_related("institution")
        .get(pk=article.pk)
    )
    if not is_platform_admin(user) and locked_article.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Cet article appartient à un autre établissement.")

    label = str(locked_article)
    locked_article.delete()
    return label


@transaction.atomic
def record_stock_movement(
    *,
    user,
    article: Article,
    movement_type: str,
    quantity: Decimal,
    supplier: Supplier | None = None,
    reference_doc: str = "",
    recipient: str = "",
    note: str = "",
) -> StockMovement:
    """
    Met à jour le stock d'un article de façon atomique et enregistre un StockMovement :
    - IN : ajoute `quantity` au stock actuel.
    - OUT : retire `quantity` si le stock est suffisant.
    - ADJUST : fixe le stock actuel directement à `quantity`.
    """
    require_magasin_access(user)

    # Verrouille la ligne article pour éviter les conditions de concurrence
    locked_article = (
        Article.objects.select_for_update()
        .select_related("institution")
        .get(pk=article.pk)
    )

    if not is_platform_admin(user) and locked_article.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Cet article appartient à un autre établissement.")

    if supplier and supplier.institution_id != locked_article.institution_id:
        raise ValidationError("Le fournisseur sélectionné n'appartient pas au même établissement.")

    if quantity is None or quantity <= Decimal("0.00"):
        raise ValidationError("La quantité doit être strictement supérieure à zéro.")

    stock_before = locked_article.quantity_in_stock

    if movement_type == StockMovement.MovementType.IN:
        locked_article.quantity_in_stock += quantity
    elif movement_type == StockMovement.MovementType.OUT:
        if locked_article.quantity_in_stock < quantity:
            raise ValidationError(
                f"Stock insuffisant pour « {locked_article.name} » "
                f"(disponible : {locked_article.quantity_in_stock})."
            )
        locked_article.quantity_in_stock -= quantity
    elif movement_type == StockMovement.MovementType.ADJUST:
        locked_article.quantity_in_stock = quantity
    else:
        raise ValidationError("Type de mouvement de stock invalide.")

    stock_after = locked_article.quantity_in_stock
    locked_article.save(update_fields=["quantity_in_stock", "updated_at"])

    return StockMovement.objects.create(
        institution=locked_article.institution,
        article=locked_article,
        # Le fournisseur n'est conservé que sur les mouvements d'entrée
        supplier=supplier if movement_type == StockMovement.MovementType.IN else None,
        movement_type=movement_type,
        quantity=quantity,
        stock_before=stock_before,
        stock_after=stock_after,
        reference_doc=(reference_doc or "").strip(),
        recipient=(recipient or "").strip(),
        note=(note or "").strip(),
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )


@transaction.atomic
def create_supply_order_with_lines(
    *,
    user,
    order: SupplyOrder,
    lines_data: list[dict],
) -> SupplyOrder:
    """
    Crée un bon de commande multi-lignes (SupplyOrder + SupplyOrderLine) en transaction atomique.
    Le stock n'est modifié qu'au moment de la réception via `receive_supply_order` ou `receive_supply_order_partial`.
    """
    require_magasin_access(user)

    target_institution = resolve_target_institution(user, order.institution)
    order.institution = target_institution

    if order.supplier.institution_id != target_institution.id:
        raise ValidationError("Le fournisseur doit appartenir à l'établissement sélectionné.")

    if order.status in (SupplyOrder.Status.RECEIVED, SupplyOrder.Status.PARTIAL):
        order.status = SupplyOrder.Status.ORDERED

    valid_lines = _validate_and_normalize_order_lines(
        lines_data=lines_data,
        target_institution=target_institution,
    )

    order.created_by = user if getattr(user, "is_authenticated", False) else None
    order.save()

    for line_item in valid_lines:
        SupplyOrderLine.objects.create(
            order=order,
            article=line_item["article"],
            ordered_quantity=line_item["ordered_quantity"],
            unit_price_tnd=line_item["unit_price_tnd"],
        )

    return order


@transaction.atomic
def update_supply_order_with_lines(
    *,
    user,
    order_id: int,
    updated_order: SupplyOrder,
    lines_data: list[dict],
) -> SupplyOrder:
    """
    Modifie un bon de commande multi-lignes tant qu'il n'est ni partiellement réceptionné,
    ni réceptionné, ni annulé.
    """
    require_magasin_access(user)

    existing_order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and existing_order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon de commande appartient à un autre établissement.")

    if existing_order.status in (
        SupplyOrder.Status.RECEIVED,
        SupplyOrder.Status.CANCELLED,
        SupplyOrder.Status.PARTIAL,
    ):
        raise ValidationError(
            "Impossible de modifier un bon déjà partiellement réceptionné, réceptionné ou annulé."
        )

    target_institution = (
        resolve_target_institution(user, updated_order.institution)
        if is_platform_admin(user)
        else existing_order.institution
    )

    if updated_order.supplier.institution_id != target_institution.id:
        raise ValidationError("Le fournisseur doit appartenir à l'établissement sélectionné.")

    new_status = updated_order.status
    if new_status in (SupplyOrder.Status.RECEIVED, SupplyOrder.Status.PARTIAL):
        new_status = existing_order.status

    valid_lines = _validate_and_normalize_order_lines(
        lines_data=lines_data,
        target_institution=target_institution,
    )

    existing_order.institution = target_institution
    existing_order.supplier = updated_order.supplier
    existing_order.reference = updated_order.reference
    existing_order.status = new_status
    existing_order.expected_date = updated_order.expected_date
    existing_order.note = updated_order.note
    existing_order.save()

    # Remplace l'ensemble des lignes de façon atomique
    existing_order.lines.all().delete()
    for line_item in valid_lines:
        SupplyOrderLine.objects.create(
            order=existing_order,
            article=line_item["article"],
            ordered_quantity=line_item["ordered_quantity"],
            unit_price_tnd=line_item["unit_price_tnd"],
        )

    return existing_order


@transaction.atomic
def receive_supply_order_partial(
    *,
    user,
    order_id: int,
    receipts: dict[int, Decimal],
    bl_reference: str = "",
) -> SupplyOrder:
    """
    Réceptionne partiellement ou totalement une ou plusieurs lignes d'un bon de commande :
    - `receipts` : dictionnaire `{line_id: quantite_a_receptionner_maintenant}`.
    - Met à jour `received_quantity` sur chaque ligne et crée un mouvement `IN` en stock.
    - Passe le bon en `RECEIVED` si toutes les lignes sont soldées, ou en `PARTIAL` sinon.
    """
    require_magasin_access(user)

    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier")
        .prefetch_related("lines__article")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon de commande appartient à un autre établissement.")

    if order.status == SupplyOrder.Status.RECEIVED:
        raise ValidationError("Ce bon de commande est déjà entièrement réceptionné.")
    if order.status == SupplyOrder.Status.CANCELLED:
        raise ValidationError("Impossible de réceptionner un bon annulé.")

    lines_by_id = {line.id: line for line in order.lines.all()}
    if not lines_by_id:
        raise ValidationError("Ce bon de commande ne contient aucune ligne d'article.")

    doc_ref = (bl_reference or "").strip() or order.reference
    applied_any = False

    for raw_line_id, qty_to_receive in (receipts or {}).items():
        line_id = int(raw_line_id)
        if qty_to_receive is None or qty_to_receive <= Decimal("0.00"):
            continue

        line = lines_by_id.get(line_id)
        if not line:
            raise ValidationError(f"Ligne de commande introuvable (ID {line_id}).")

        locked_line = SupplyOrderLine.objects.select_for_update().get(pk=line.pk)
        current_received = locked_line.received_quantity or Decimal("0.00")
        remaining = (locked_line.ordered_quantity or Decimal("0.00")) - current_received

        if remaining <= Decimal("0.00"):
            raise ValidationError(
                f"L'article « {locked_line.article.name} » est déjà entièrement réceptionné."
            )
        if qty_to_receive > remaining:
            raise ValidationError(
                f"Quantité saisie ({qty_to_receive}) supérieure au reliquat restant ({remaining}) "
                f"pour l'article « {locked_line.article.name} »."
            )

        locked_article = Article.objects.select_for_update().get(pk=locked_line.article.pk)
        if locked_line.unit_price_tnd > Decimal("0.000"):
            locked_article.unit_price_tnd = locked_line.unit_price_tnd
            locked_article.save(update_fields=["unit_price_tnd", "updated_at"])

        record_stock_movement(
            user=user,
            article=locked_article,
            movement_type=StockMovement.MovementType.IN,
            quantity=qty_to_receive,
            supplier=order.supplier,
            reference_doc=doc_ref,
            note=order.note or f"Réception BC {order.reference}",
        )

        locked_line.received_quantity = (current_received + qty_to_receive).quantize(
            Decimal("0.01")
        )
        locked_line.save(update_fields=["received_quantity"])
        applied_any = True

    if not applied_any:
        raise ValidationError("Saisissez une quantité supérieure à zéro sur au moins une ligne.")

    refreshed_lines = list(SupplyOrderLine.objects.filter(order=order))
    all_done = all(
        (l.received_quantity or Decimal("0.00")) >= (l.ordered_quantity or Decimal("0.00"))
        for l in refreshed_lines
    )
    any_received = any(
        (l.received_quantity or Decimal("0.00")) > Decimal("0.00")
        for l in refreshed_lines
    )

    now = timezone.now()
    if all_done:
        order.status = SupplyOrder.Status.RECEIVED
        order.received_at = now
        order.save(update_fields=["status", "received_at"])
    elif any_received:
        order.status = SupplyOrder.Status.PARTIAL
        order.received_at = now
        order.save(update_fields=["status", "received_at"])

    return order

@transaction.atomic
def receive_supply_order(*, user, order_id: int) -> SupplyOrder:
    """Réceptionne immédiatement la totalité du reliquat restant sur toutes les lignes."""
    require_magasin_access(user)
    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier")
        .prefetch_related("lines__article")
        .get(pk=order_id)
    )
    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon de commande appartient à un autre établissement.")
    if order.status == SupplyOrder.Status.RECEIVED:
        raise ValidationError("Ce bon de commande a déjà été réceptionné.")
    if order.status == SupplyOrder.Status.CANCELLED:
        raise ValidationError("Impossible de réceptionner un bon annulé.")

    receipts = {
        line.id: (line.ordered_quantity - line.received_quantity)
        for line in order.lines.all()
        if (line.ordered_quantity - line.received_quantity) > Decimal("0.00")
    }
    return receive_supply_order_partial(
        user=user,
        order_id=order.pk,
        receipts=receipts,
        bl_reference=order.reference,
    )

# Annule un bon de commande sans réception en cours ni réception complète.

@transaction.atomic
def cancel_supply_order(*, user, order_id: int) -> SupplyOrder:
    """Annule un bon de commande sans réception en cours ni réception complète."""
    require_magasin_access(user)
    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier")
        .prefetch_related("lines")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon de commande appartient à un autre établissement.")

    if order.status == SupplyOrder.Status.RECEIVED:
        raise ValidationError("Impossible d'annuler un bon déjà réceptionné.")
    if order.status == SupplyOrder.Status.CANCELLED:
        raise ValidationError("Ce bon de commande est déjà annulé.")
    if order.status == SupplyOrder.Status.PARTIAL or any(
        line.received_quantity > Decimal("0.00") for line in order.lines.all()
    ):
        raise ValidationError(
            "Impossible d'annuler un bon ayant déjà fait l'objet d'une réception partielle."
        )

    order.status = SupplyOrder.Status.CANCELLED
    order.save(update_fields=["status"])
    return order

# Annule la réception partielle d'un bon de commande

@transaction.atomic
def revert_partial_reception(*, user, order_id: int, reason: str = "") -> SupplyOrder:
    """
    Annule la réception partielle d'un bon de commande :
    - Enregistre un mouvement `OUT` pour retirer les quantités déjà réceptionnées.
    - Remet `received_quantity` à 0.00 sur chaque ligne.
    - Repasse le bon en `ORDERED` afin de pouvoir le modifier ou l'annuler.
    """
    require_magasin_access(user)

    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier")
        .prefetch_related("lines__article")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon de commande appartient à un autre établissement.")

    if order.status != SupplyOrder.Status.PARTIAL:
        raise ValidationError("Seule une réception partielle peut être annulée par cette action.")

    note_txt = (reason or "").strip() or f"Annulation réception partielle BC {order.reference}"

    for line in order.lines.all():
        locked_line = SupplyOrderLine.objects.select_for_update().get(pk=line.pk)
        qty_received = locked_line.received_quantity or Decimal("0.00")
        if qty_received <= Decimal("0.00"):
            continue

        locked_article = Article.objects.select_for_update().get(pk=locked_line.article.pk)
        if locked_article.quantity_in_stock < qty_received:
            raise ValidationError(
                f"Impossible d'annuler la réception pour « {locked_article.name} » : "
                f"le stock actuel ({locked_article.quantity_in_stock}) est inférieur à la quantité reçue ({qty_received})."
            )

        record_stock_movement(
            user=user,
            article=locked_article,
            movement_type=StockMovement.MovementType.OUT,
            quantity=qty_received,
            reference_doc=f"ANNUL-{order.reference}",
            note=note_txt,
        )

        locked_line.received_quantity = Decimal("0.00")
        locked_line.save(update_fields=["received_quantity"])

    order.status = SupplyOrder.Status.ORDERED
    order.received_at = None
    order.save(update_fields=["status", "received_at"])
    return order