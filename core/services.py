from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import Role
from core.models import Institution

User = get_user_model()

# Rôles créés automatiquement lors de l'initialisation d'un nouvel établissement
DEFAULT_INSTITUTION_ROLES = [
    {
        "name": "Administrateur Établissement",
        "code": "INST_ADMIN",
        "features": {
            "can_manage_students": True,
            "can_manage_finance": True,
            "can_manage_hr": True,
            "can_manage_library": True,
            "can_request_print": True,
            "can_process_print": True,
            "can_manage_magasin": True,
        },
    },
    {
        "name": "Secrétariat",
        "code": "SECRETARY",
        "features": {
            "can_manage_students": True,
            "can_manage_finance": True,
            "can_request_print": True,
            "can_manage_magasin": False,
        },
    },
    {
        "name": "Responsable Magasin",
        "code": "STORE_KEEPER",
        "features": {
            "can_manage_magasin": True,
        },
    },
    {
        "name": "Formateur",
        "code": "TEACHER",
        "features": {
            "can_request_print": True,
        },
    },
]


def _unique_slug(name: str) -> str:
    """Génère un slug unique pour un établissement afin d'éviter les collisions en base."""
    base = slugify(name) or "etablissement"
    candidate = base
    counter = 1

    # Incrémente un suffixe numérique tant que le slug existe déjà
    while Institution.objects.filter(slug=candidate).exists():
        counter += 1
        candidate = f"{base}-{counter}"

    return candidate


@transaction.atomic
def create_institution_with_defaults(data: dict, create_default_roles: bool = True) -> Institution:
    """
    Crée un établissement avec ses options de modules activés/désactivés,
    puis génère optionnellement les rôles standard rattachés à cet établissement.
    """
    institution = Institution(
        name=data["name"],
        slug=_unique_slug(data["name"]),
        is_active=data.get("is_active", True),
        enable_students=data.get("enable_students", True),
        enable_finance=data.get("enable_finance", True),
        enable_hr=data.get("enable_hr", False),
        enable_library=data.get("enable_library", False),
        enable_print_service=data.get("enable_print_service", False),
        enable_magasin=data.get("enable_magasin", False),
    )
    institution.save()

    # Crée les rôles par défaut uniquement pour cet établissement (isolation multi-tenant)
    if create_default_roles:
        for role_cfg in DEFAULT_INSTITUTION_ROLES:
            Role.objects.create(
                institution=institution,
                name=role_cfg["name"],
                code=role_cfg["code"],
                **role_cfg["features"],
            )

    return institution


@transaction.atomic
def create_institution_admin_user(
    *,
    institution: Institution,
    username: str,
    raw_password: str,
    email: str = "",
    first_name: str = "",
    last_name: str = "",
    is_demo: bool = False,
    demo_days: int | None = None,
) -> User:
    """
    Crée un compte administrateur d'établissement (ou un compte démo rattaché).
    Garantit que l'utilisateur reste isolé sur son établissement et n'obtient pas les droits Super Admin.
    """
    admin_role, _ = Role.objects.get_or_create(
        institution=institution,
        code="INST_ADMIN",
        defaults={
            "name": "Administrateur Établissement",
            "can_manage_students": True,
            "can_manage_finance": True,
            "can_manage_hr": True,
            "can_manage_library": True,
            "can_request_print": True,
            "can_process_print": True,
            "can_manage_magasin": True,
        },
    )

    # Calcule la date d'expiration uniquement si le compte est marqué comme compte démo
    expires_at = timezone.now() + timedelta(days=demo_days) if (is_demo and demo_days) else None

    return User.objects.create_user(
        username=username,
        password=raw_password,
        email=email,
        first_name=first_name,
        last_name=last_name,
        institution=institution,
        role=admin_role,
        is_demo=is_demo,
        demo_expires_at=expires_at,
        is_active=True,
        is_staff=False,
        is_superuser=False,
        is_super_admin=False,
    )


@transaction.atomic
def create_demo_access(
    *,
    institution_name: str = "Centre Pilote Démo",
    username: str = "demo_etablissement",
    raw_password: str = "Demo1234!",
    demo_days: int | None = None,
    modules: dict | None = None,
):
    """
    Provisionne un établissement de démonstration avec ses rôles par défaut
    et son compte administrateur démo associé.
    """
    demo_modules = modules or {
        "students": True,
        "finance": True,
        "hr": True,
        "library": True,
        "print_service": True,
        "magasin": True,
    }

    institution = create_institution_with_defaults(
        {
            "name": institution_name,
            "is_active": True,
            "enable_students": demo_modules.get("students", True),
            "enable_finance": demo_modules.get("finance", True),
            "enable_hr": demo_modules.get("hr", False),
            "enable_library": demo_modules.get("library", False),
            "enable_print_service": demo_modules.get("print_service", False),
            "enable_magasin": demo_modules.get("magasin", False),
        },
        create_default_roles=True,
    )

    demo_user = create_institution_admin_user(
        institution=institution,
        username=username,
        raw_password=raw_password,
        is_demo=True,
        demo_days=demo_days,
    )

    return institution, demo_user