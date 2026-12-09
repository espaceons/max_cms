from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.services import (
    is_institution_active_for_user,
    is_institution_admin,
    is_module_enabled_for_user,
    is_platform_admin,
    user_has_feature,
)
from core.models import Institution
from .models import PrintPricing, PrintRequest


def can_request_print(user) -> bool:
    """Indique si l'utilisateur peut soumettre des demandes d'impression."""
    return user_has_feature(user, "can_request_print", module_name="print_service")


def can_process_print(user) -> bool:
    """Indique si l'utilisateur peut traiter (démarrer, terminer, rejeter) les tirages."""
    return user_has_feature(user, "can_process_print", module_name="print_service")


def can_manage_print_pricing(user, institution: Institution | None = None) -> bool:
    """Autorise le Super Admin ou l'INST_ADMIN de l'établissement si print_service est actif."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if is_platform_admin(user):
        return True
    target_institution = institution or getattr(user, "institution", None)
    if not target_institution:
        return False
    if not is_institution_admin(user):
        return False
    if getattr(user, "institution_id", None) != target_institution.id:
        return False
    return is_module_enabled_for_user(user, "print_service")


def require_impression_access(user):
    """Vérifie que l'utilisateur a accès au module Impression (demandeur ou opérateur)."""
    if not (can_request_print(user) or can_process_print(user)):
        raise PermissionDenied("Vous n'avez pas l'autorisation d'accéder au module Impression.")


def get_print_requests_queryset(user):
    """
    Retourne les demandes d'impression visibles selon le profil :
    - Super Admin : toutes les demandes.
    - Opérateur (`can_process_print`) : toutes les demandes de son établissement actif.
    - Demandeur (`can_request_print`, ex. Formateur) : uniquement ses propres demandes.
    """
    require_impression_access(user)
    qs = PrintRequest.objects.select_related("institution", "requester", "processed_by")

    if is_platform_admin(user):
        return qs
    if not is_institution_active_for_user(user):
        return qs.none()

    qs = qs.filter(institution=user.institution)
    if can_process_print(user):
        return qs
    return qs.filter(requester=user)


@transaction.atomic
def get_or_create_print_pricing(*, user, institution: Institution | None = None) -> tuple[PrintPricing, Institution]:
    """Vérifie les droits et retourne l'objet PrintPricing de l'établissement cible."""
    target_institution = institution or getattr(user, "institution", None)
    if not target_institution:
        raise PermissionDenied("Aucun établissement associé pour configurer les tarifs d'impression.")
    if not can_manage_print_pricing(user, target_institution):
        raise PermissionDenied("Vous n'avez pas l'autorisation de modifier les tarifs d'impression.")

    pricing, _ = PrintPricing.objects.get_or_create(institution=target_institution)
    return pricing, target_institution


@transaction.atomic
def create_print_request(*, user, print_req: PrintRequest) -> PrintRequest:
    """Crée une demande d'impression en statut PENDING avec calcul du coût en TND."""
    if not can_request_print(user):
        raise PermissionDenied("Vous n'avez pas l'autorisation de soumettre une demande d'impression.")

    if not is_platform_admin(user):
        if not is_institution_active_for_user(user) or not getattr(user, "institution", None):
            raise PermissionDenied("Aucun établissement actif associé à votre compte.")
        print_req.institution = user.institution
    elif not getattr(print_req, "institution_id", None):
        raise ValidationError("Veuillez rattacher la demande à un établissement.")

    if (print_req.page_count or 0) < 1 or (print_req.copies or 0) < 1:
        raise ValidationError("Le nombre de pages et le nombre d'exemplaires doivent être supérieurs à zéro.")

    print_req.requester = user
    print_req.processed_by = None
    print_req.completed_at = None
    print_req.rejection_reason = ""
    print_req.status = PrintRequest.Status.PENDING
    print_req.compute_cost_tnd()
    print_req.save()
    return print_req


@transaction.atomic
def update_print_request_status(
    *,
    user,
    request_id: int,
    new_status: str,
    rejection_reason: str = "",
) -> PrintRequest:
    """
    Met à jour le statut d'une demande d'impression de manière atomique :
    - CANCELLED : autorisé pour le demandeur (ou un opérateur) tant que le statut est PENDING.
    - IN_PROGRESS / COMPLETED / REJECTED : réservé aux utilisateurs ayant `can_process_print`.
    """
    require_impression_access(user)

    req = (
        PrintRequest.objects.select_for_update()
        .select_related("institution", "requester", "processed_by")
        .filter(pk=request_id)
        .first()
    )
    if not req:
        raise ValidationError("Demande d'impression introuvable.")

    if not is_platform_admin(user):
        if not is_institution_active_for_user(user) or req.institution_id != getattr(user, "institution_id", None):
            raise PermissionDenied("Cette demande appartient à un autre établissement.")

    if new_status == PrintRequest.Status.CANCELLED:
        if req.requester_id != user.id and not can_process_print(user) and not is_platform_admin(user):
            raise PermissionDenied("Vous ne pouvez annuler que vos propres demandes.")
        if req.status != PrintRequest.Status.PENDING:
            raise ValidationError("Seule une demande en attente peut être annulée.")
        req.status = PrintRequest.Status.CANCELLED
        req.save(update_fields=["status"])
        return req

    if not (can_process_print(user) or is_platform_admin(user)):
        raise PermissionDenied("Seul le service d'impression peut modifier l'avancement d'un tirage.")

    if new_status == PrintRequest.Status.IN_PROGRESS:
        if req.status != PrintRequest.Status.PENDING:
            raise ValidationError("La demande doit être en attente pour démarrer le tirage.")
        req.status = PrintRequest.Status.IN_PROGRESS
        req.processed_by = user
        req.save(update_fields=["status", "processed_by"])

    elif new_status == PrintRequest.Status.COMPLETED:
        if req.status not in (PrintRequest.Status.PENDING, PrintRequest.Status.IN_PROGRESS):
            raise ValidationError("Cette demande ne peut pas être marquée comme terminée.")
        req.status = PrintRequest.Status.COMPLETED
        req.processed_by = user
        req.completed_at = timezone.now()
        req.save(update_fields=["status", "processed_by", "completed_at"])

    elif new_status == PrintRequest.Status.REJECTED:
        if req.status not in (PrintRequest.Status.PENDING, PrintRequest.Status.IN_PROGRESS):
            raise ValidationError("Cette demande ne peut plus être rejetée.")
        req.status = PrintRequest.Status.REJECTED
        req.processed_by = user
        req.rejection_reason = (rejection_reason or "").strip()
        req.save(update_fields=["status", "processed_by", "rejection_reason"])

    else:
        raise ValidationError("Statut de demande d'impression invalide.")

    return req