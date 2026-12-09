from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.utils import timezone

User = get_user_model()

MODULE_FIELD_MAP = {
    "students": "enable_students",
    "finance": "enable_finance",
    "hr": "enable_hr",
    "library": "enable_library",
    "print_service": "enable_print_service",
    "impression": "enable_print_service",  # Alias sécurisé vers enable_print_service
    "magasin": "enable_magasin",
}


def is_platform_admin(user) -> bool:
    """Retourne True si l'utilisateur est superuser ou Super Admin de la plateforme."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and (getattr(user, "is_superuser", False) or getattr(user, "is_super_admin", False))
    )


def is_demo_account_expired(user) -> bool:
    """Vérifie si un compte démo a dépassé sa date d'expiration."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not getattr(user, "is_demo", False):
        return False
    if hasattr(user, "is_demo_expired") and callable(user.is_demo_expired):
        return bool(user.is_demo_expired())
    expires_at = getattr(user, "demo_expires_at", None)
    return bool(expires_at and timezone.now() > expires_at)


def is_institution_active_for_user(user) -> bool:
    """Vérifie si le compte appartient à un établissement actif et non expiré (sauf Super Admin)."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not getattr(user, "is_active", False):
        return False
    if is_demo_account_expired(user):
        return False
    if is_platform_admin(user):
        return True
    institution = getattr(user, "institution", None)
    return bool(institution and institution.is_active)


def is_institution_admin(user) -> bool:
    """Retourne True si l'utilisateur est administrateur principal de son établissement (INST_ADMIN)."""
    if not is_institution_active_for_user(user):
        return False
    if is_platform_admin(user):
        return True
    role = getattr(user, "role", None)
    return bool(role and getattr(role, "code", None) == "INST_ADMIN")


def is_module_enabled_for_user(user, module_name: str | None) -> bool:
    """Vérifie si le module est activé par le Super Admin sur l'établissement de l'utilisateur."""
    if not module_name:
        return True
    if not is_institution_active_for_user(user):
        return False
    if is_platform_admin(user):
        return True

    field_name = MODULE_FIELD_MAP.get(module_name)
    if not field_name:
        return False
    return bool(getattr(user.institution, field_name, False))


def user_has_feature(user, feature_name: str, module_name: str | None = None) -> bool:
    """
    Règle unifiée :
    - Super Admin -> accès total.
    - Administrateur d'établissement (INST_ADMIN) -> accès à tout module autorisé par le Super Admin.
    - Autres rôles (Formateur, Magasinier...) -> module autorisé + permission cochée sur le rôle.
    """
    if not is_module_enabled_for_user(user, module_name):
        return False
    if is_platform_admin(user) or is_institution_admin(user):
        return True

    role = getattr(user, "role", None)
    if not role:
        return False
    return bool(getattr(role, feature_name, False))


def require_feature(user, feature_name: str, module_name: str | None = None):
    """Lève PermissionDenied si l'utilisateur n'a pas accès à la fonctionnalité."""
    if not user_has_feature(user, feature_name, module_name=module_name):
        raise PermissionDenied("Vous n'avez pas l'autorisation d'accéder à cette fonctionnalité.")


def scope_queryset_to_institution(queryset, user, field_name: str = "institution"):
    """Filtre un QuerySet sur l'établissement de l'utilisateur (sauf Super Admin)."""
    if is_platform_admin(user):
        return queryset
    if not is_institution_active_for_user(user):
        return queryset.none()
    return queryset.filter(**{field_name: user.institution})