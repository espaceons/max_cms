from functools import wraps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.services import is_platform_admin, user_has_feature
from .forms import DemoRequestForm, InstitutionForm
from .models import DemoRequest, Institution
from .services import create_demo_access, create_institution_with_defaults

User = get_user_model()


def _is_institution_admin(user) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    if is_platform_admin(user):
        return True
    role = getattr(user, "role", None)
    institution = getattr(user, "institution", None)
    return bool(institution and institution.is_active and role and getattr(role, "code", None) == "INST_ADMIN")


def _resolve_authenticated_home(user) -> str:
    """Choisit la destination d'accueil adaptée aux permissions de l'utilisateur."""
    if is_platform_admin(user) or _is_institution_admin(user):
        return "accounts:user_list"
    if user_has_feature(user, "can_manage_magasin", module_name="magasin"):
        return "magasin:list"
    return "accounts:role_list"


def landing_page_view(request):
    if request.user.is_authenticated:
        return redirect(_resolve_authenticated_home(request.user))

    features = [
        {
            "title": "Multi-Établissements & Super Admin",
            "description": "Créez des établissements isolés et activez ou désactivez leurs modules à la demande.",
        },
        {
            "title": "Comptes & Rôles sur Mesure",
            "description": "Chaque établissement gère ses propres utilisateurs, rôles et autorisations par fonctionnalité.",
        },
        {
            "title": "Scolarité, Finances & Bibliothèque",
            "description": "Suivez les inscriptions, les paiements en TND, les emprunts d'ouvrages et le personnel.",
        },
        {
            "title": "Impression & Magasin / Stock",
            "description": "Centralisez les demandes de tirage et le suivi des stocks de fournitures en un seul endroit.",
        },
    ]

    if request.method == "POST":
        demo_form = DemoRequestForm(request.POST)
        if demo_form.is_valid():
            demo_form.save()
            messages.success(
                request,
                "Votre demande a bien été enregistrée. Nous vous contacterons rapidement pour planifier une démonstration.",
            )
            return redirect("/#contact")
    else:
        demo_form = DemoRequestForm()

    return render(
        request,
        "core/landing.html",
        {
            "features": features,
            "demo_form": demo_form,
        },
    )


@require_POST
def demo_access_view(request):
    """Connecte le visiteur sur un compte de démonstration isolé (jamais superuser/super_admin)."""
    demo_username = getattr(settings, "DEMO_ACCOUNT_USERNAME", "demo_etablissement")
    demo_user = (
        User.objects.select_related("institution", "role")
        .filter(
            username=demo_username,
            is_active=True,
            is_superuser=False,
            is_super_admin=False,
            institution__is_active=True,
        )
        .first()
    )

    is_expired = bool(demo_user and hasattr(demo_user, "is_demo_expired") and demo_user.is_demo_expired())
    if not demo_user or is_expired:
        messages.warning(
            request,
            "L'espace de démonstration n'est pas encore actif. Envoyez une demande ci-dessous pour obtenir un accès.",
        )
        return redirect("/#contact")

    login(request, demo_user, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(
        request,
        f"Vous êtes connecté à l'espace démo de « {demo_user.institution.name} ».",
    )
    return redirect(_resolve_authenticated_home(demo_user))


def super_admin_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not (request.user.is_superuser or getattr(request.user, "is_super_admin", False)):
            raise PermissionDenied("Accès réservé au Super Admin de la plateforme.")
        return view_func(request, *args, **kwargs)
    return _wrapped


@super_admin_required
def institution_list_view(request):
    institutions = Institution.objects.annotate(
        users_count=Count("users", distinct=True),
        roles_count=Count("roles", distinct=True),
    ).order_by("name")
    return render(request, "core/institution_list.html", {"institutions": institutions})


@super_admin_required
def institution_create_view(request):
    if request.method == "POST":
        form = InstitutionForm(request.POST, is_create=True)
        if form.is_valid():
            institution = create_institution_with_defaults(
                form.cleaned_data,
                create_default_roles=form.cleaned_data.get("create_default_roles", True),
            )
            messages.success(request, f"Établissement « {institution.name} » créé.")
            return redirect("core:institution_list")
    else:
        form = InstitutionForm(is_create=True)

    return render(request, "core/institution_form.html", {"form": form, "is_create": True})


@super_admin_required
def institution_update_view(request, pk: int):
    institution = get_object_or_404(Institution, pk=pk)
    if request.method == "POST":
        form = InstitutionForm(request.POST, instance=institution, is_create=False)
        if form.is_valid():
            form.save()
            messages.success(request, f"Paramètres et modules de « {institution.name} » mis à jour.")
            return redirect("core:institution_list")
    else:
        form = InstitutionForm(instance=institution, is_create=False)

    return render(
        request,
        "core/institution_form.html",
        {"form": form, "institution": institution, "is_create": False},
    )


@require_POST
@super_admin_required
def institution_toggle_active_view(request, pk: int):
    institution = get_object_or_404(Institution, pk=pk)
    institution.is_active = not institution.is_active
    institution.save(update_fields=["is_active"])
    state_label = "activé" if institution.is_active else "suspendu"
    messages.info(request, f"Établissement « {institution.name} » {state_label}.")
    return redirect("core:institution_list")


@super_admin_required
def demo_request_list_view(request):
    status_filter = request.GET.get("status", "all")
    queryset = DemoRequest.objects.order_by("-created_at")

    if status_filter == "pending":
        queryset = queryset.filter(is_processed=False)
    elif status_filter == "processed":
        queryset = queryset.filter(is_processed=True)

    return render(
        request,
        "core/demo_request_list.html",
        {
            "demo_requests": queryset,
            "status_filter": status_filter,
            "pending_count": DemoRequest.objects.filter(is_processed=False).count(),
            "processed_count": DemoRequest.objects.filter(is_processed=True).count(),
        },
    )


@require_POST
@super_admin_required
def demo_request_toggle_processed_view(request, pk: int):
    demo_req = get_object_or_404(DemoRequest, pk=pk)
    demo_req.is_processed = not demo_req.is_processed
    demo_req.save(update_fields=["is_processed"])
    state_label = "marquée comme traitée" if demo_req.is_processed else "remise en attente"
    messages.info(request, f"Demande de « {demo_req.institution_name} » {state_label}.")
    return redirect("core:demo_request_list")


@require_POST
@super_admin_required
def demo_request_provision_view(request, pk: int):
    """Crée un établissement + compte démo à partir d'une demande et la marque traitée."""
    demo_req = get_object_or_404(DemoRequest, pk=pk)
    base_username = f"demo_{demo_req.pk}"
    raw_password = f"Demo{demo_req.pk}2026!"

    try:
        institution, demo_user = create_demo_access(
            institution_name=f"Démo - {demo_req.institution_name}",
            username=base_username,
            raw_password=raw_password,
            demo_days=14,
        )
    except IntegrityError:
        messages.error(
            request,
            f"Un compte démo avec l'identifiant « {base_username} » existe déjà pour cette demande.",
        )
        return redirect("core:demo_request_list")

    demo_req.is_processed = True
    demo_req.save(update_fields=["is_processed"])

    messages.success(
        request,
        f"Accès démo créé pour « {institution.name} » — identifiant : {demo_user.username} / mot de passe : {raw_password} (valable 14 jours).",
    )
    return redirect("core:demo_request_list")


@require_POST
@super_admin_required
def demo_request_delete_view(request, pk: int):
    demo_req = get_object_or_404(DemoRequest, pk=pk)
    label = f"{demo_req.full_name} ({demo_req.institution_name})"
    demo_req.delete()
    messages.warning(request, f"Demande de démo « {label} » supprimée.")
    return redirect("core:demo_request_list")