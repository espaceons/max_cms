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
from .models import Article, StockMovement, Supplier, SupplyOrder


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
    """Retourne les bons d'approvisionnement isolés par établissement."""
    require_magasin_access(user)
    queryset = SupplyOrder.objects.select_related("institution", "supplier", "article", "created_by")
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
def receive_supply_order(*, user, order_id: int) -> SupplyOrder:
    """
    Réceptionne un bon d'approvisionnement : met à jour le prix unitaire TND si renseigné,
    crée un mouvement d'entrée IN dans StockMovement et passe la commande en RECEIVED.
    """
    require_magasin_access(user)
    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier", "article")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon d'approvisionnement appartient à un autre établissement.")

    if order.status == SupplyOrder.Status.RECEIVED:
        raise ValidationError("Ce bon d'approvisionnement a déjà été réceptionné.")
    if order.status == SupplyOrder.Status.CANCELLED:
        raise ValidationError("Impossible de réceptionner un bon annulé.")

    locked_article = Article.objects.select_for_update().get(pk=order.article.pk)
    if order.unit_price_tnd > Decimal("0.000"):
        locked_article.unit_price_tnd = order.unit_price_tnd
    locked_article.save(update_fields=["unit_price_tnd", "updated_at"])

    record_stock_movement(
        user=user,
        article=locked_article,
        movement_type=StockMovement.MovementType.IN,
        quantity=order.ordered_quantity,
        supplier=order.supplier,
        reference_doc=order.reference,
        note=order.note or f"Réception commande {order.reference}",
    )

    order.status = SupplyOrder.Status.RECEIVED
    order.received_at = timezone.now()
    order.save(update_fields=["status", "received_at"])
    return order


@transaction.atomic
def cancel_supply_order(*, user, order_id: int) -> SupplyOrder:
    """Annule un bon d'approvisionnement non réceptionné sans modifier le stock."""
    require_magasin_access(user)
    order = (
        SupplyOrder.objects.select_for_update()
        .select_related("institution", "supplier", "article")
        .get(pk=order_id)
    )

    if not is_platform_admin(user) and order.institution_id != getattr(user, "institution_id", None):
        raise PermissionDenied("Ce bon d'approvisionnement appartient à un autre établissement.")

    if order.status == SupplyOrder.Status.RECEIVED:
        raise ValidationError("Impossible d'annuler un bon déjà réceptionné.")
    if order.status == SupplyOrder.Status.CANCELLED:
        raise ValidationError("Ce bon d'approvisionnement est déjà annulé.")

    order.status = SupplyOrder.Status.CANCELLED
    order.save(update_fields=["status"])
    return order