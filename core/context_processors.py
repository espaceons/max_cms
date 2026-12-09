from django.db.utils import OperationalError, ProgrammingError
from django.urls import NoReverseMatch, reverse
from accounts.services import is_institution_active_for_user, user_has_feature
from core.models import DemoRequest


def _resolve_url(url_name: str) -> str | None:
    try:
        return reverse(url_name)
    except NoReverseMatch:
        return None


def _add_item(items: list, *, key: str, label: str, url_name: str, current_path: str):
    url = _resolve_url(url_name)
    if not url:
        return
    items.append({
        "key": key,
        "label": label,
        "url": url,
        "is_active": current_path.startswith(url),
    })


def _get_pending_demo_count(is_super: bool) -> int:
    if not is_super:
        return 0
    try:
        return DemoRequest.objects.filter(is_processed=False).count()
    except (OperationalError, ProgrammingError):
        return 0


def cms_navigation(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "cms_nav_items": [],
            "cms_admin_items": [],
            "cms_module_items": [],
            "active_institution": None,
            "is_demo_user": False,
            "pending_demo_count": 0,
        }

    is_super = bool(user.is_superuser or getattr(user, "is_super_admin", False))
    institution = getattr(user, "institution", None)
    institution_ok = is_institution_active_for_user(user)
    current_path = request.path

    admin_items = []
    module_items = []

    # 1. Administration plateforme & établissement
    if is_super:
        _add_item(
            admin_items,
            key="institutions",
            label="Établissements",
            url_name="core:institution_list",
            current_path=current_path,
        )
        _add_item(
            admin_items,
            key="demo_requests",
            label="Demandes démo",
            url_name="core:demo_request_list",
            current_path=current_path,
        )

    role = getattr(user, "role", None)
    is_inst_admin = bool(institution_ok and role and role.code == "INST_ADMIN")
    if is_super or is_inst_admin:
        _add_item(
            admin_items,
            key="users",
            label="Comptes",
            url_name="accounts:user_list",
            current_path=current_path,
        )
        _add_item(
            admin_items,
            key="roles",
            label="Rôles & Droits",
            url_name="accounts:role_list",
            current_path=current_path,
        )

    # 2. Modules métiers (affichés si activés sur l'établissement + autorisés sur le rôle ou INST_ADMIN)
    modules_config = [
        ("students", "Étudiants", "students:list", "students", ("can_manage_students",)),
        ("finance", "Finances", "finance:list", "finance", ("can_manage_finance",)),
        ("hr", "Personnel / RH", "hr:list", "hr", ("can_manage_hr",)),
        ("library", "Bibliothèque", "library:list", "library", ("can_manage_library",)),
        (
            "print_service",
            "Impression",
            "impression:list",
            "print_service",
            ("can_request_print", "can_process_print"),
        ),
        ("magasin", "Magasin / Stock", "magasin:list", "magasin", ("can_manage_magasin",)),
    ]

    for key, label, url_name, module_name, feature_names in modules_config:
        if any(user_has_feature(user, feat, module_name=module_name) for feat in feature_names):
            _add_item(
                module_items,
                key=key,
                label=label,
                url_name=url_name,
                current_path=current_path,
            )

    return {
        "cms_nav_items": admin_items + module_items,
        "cms_admin_items": admin_items,
        "cms_module_items": module_items,
        "active_institution": institution if institution_ok else None,
        "is_demo_user": bool(getattr(user, "is_demo", False)),
        "pending_demo_count": _get_pending_demo_count(is_super),
    }