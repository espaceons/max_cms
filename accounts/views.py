from datetime import timedelta
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.services import user_has_feature
from .forms import InstitutionUserCreateForm, PrincipalAdminCreateForm, RoleForm
from .models import Role

User = get_user_model()


def _is_platform_admin(user) -> bool:
    return bool(user.is_authenticated and (user.is_superuser or getattr(user, "is_super_admin", False)))


def _is_demo_expired(user) -> bool:
    return bool(getattr(user, "is_demo", False) and hasattr(user, "is_demo_expired") and user.is_demo_expired())


def _is_institution_admin(user) -> bool:
    if not user.is_authenticated or _is_demo_expired(user):
        return False
    if _is_platform_admin(user):
        return True
    role = getattr(user, "role", None)
    return bool(user.institution and user.institution.is_active and role and role.code == "INST_ADMIN")


def _require_account_manager(user):
    if user.is_authenticated and _is_demo_expired(user):
        raise PermissionDenied("Ce compte de démonstration a expiré.")
    if not (_is_platform_admin(user) or _is_institution_admin(user)):
        raise PermissionDenied("Vous n'avez pas l'autorisation de gérer les comptes ou les rôles.")


class CMSLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        user = form.get_user()
        if _is_demo_expired(user):
            messages.error(
                self.request,
                "Ce compte de démonstration a expiré. Contactez-nous pour ouvrir ou renouveler un accès.",
            )
            return self.form_invalid(form)
        return super().form_valid(form)

    def get_success_url(self):
        redirect_url = self.get_redirect_url()
        if redirect_url:
            return redirect_url

        user = self.request.user
        if _is_platform_admin(user) or _is_institution_admin(user):
            return reverse_lazy("accounts:user_list")
        if user_has_feature(user, "can_manage_magasin", module_name="magasin"):
            return reverse_lazy("magasin:list")
        return reverse_lazy("accounts:role_list")


@require_POST
@login_required
def cms_logout_view(request):
    logout(request)
    messages.info(request, "Vous êtes déconnecté.")
    return redirect("accounts:login")


@login_required
def user_list_view(request):
    if _is_demo_expired(request.user):
        logout(request)
        messages.error(request, "Votre session de démonstration a expiré.")
        return redirect("accounts:login")

    _require_account_manager(request.user)

    if _is_platform_admin(request.user):
        users = User.objects.select_related("institution", "role").order_by("institution__name", "username")
    else:
        users = (
            User.objects.filter(institution=request.user.institution)
            .select_related("institution", "role")
            .order_by("username")
        )

    return render(request, "accounts/user_list.html", {"users": users})


@login_required
def user_create_view(request):
    _require_account_manager(request.user)

    initial = {}
    if not _is_platform_admin(request.user):
        initial["institution"] = request.user.institution

    if request.method == "POST":
        form = InstitutionUserCreateForm(request.POST, actor=request.user, initial=initial)
        if form.is_valid():
            new_user = form.save(commit=False)
            if not _is_platform_admin(request.user):
                new_user.institution = request.user.institution
            new_user.save()
            messages.success(request, f"Compte « {new_user.username} » créé avec succès.")
            return redirect("accounts:user_list")
    else:
        form = InstitutionUserCreateForm(actor=request.user, initial=initial)

    return render(request, "accounts/user_form.html", {"form": form})


@login_required
def principal_admin_create_view(request):
    if not _is_platform_admin(request.user):
        raise PermissionDenied("Accès réservé au Super Admin.")

    if request.method == "POST":
        form = PrincipalAdminCreateForm(request.POST)
        if form.is_valid():
            institution = form.cleaned_data["institution"]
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
            new_user = form.save(commit=False)
            new_user.role = admin_role
            new_user.is_super_admin = False
            new_user.is_superuser = False
            new_user.is_staff = False
            if new_user.is_demo:
                days = form.cleaned_data.get("demo_days") or 14
                new_user.demo_expires_at = timezone.now() + timedelta(days=days)
            else:
                new_user.demo_expires_at = None
            new_user.save()

            account_type = "compte démo" if new_user.is_demo else "administrateur principal"
            messages.success(
                request,
                f"Le {account_type} « {new_user.username} » a été créé pour « {institution.name} ».",
            )
            return redirect("accounts:user_list")
    else:
        form = PrincipalAdminCreateForm()

    return render(request, "accounts/principal_admin_form.html", {"form": form})


@login_required
def role_list_view(request):
    _require_account_manager(request.user)

    if _is_platform_admin(request.user):
        roles = Role.objects.select_related("institution").order_by("institution__name", "name")
    else:
        roles = Role.objects.filter(institution=request.user.institution).order_by("name")

    return render(request, "accounts/role_list.html", {"roles": roles})


@login_required
def role_create_view(request):
    _require_account_manager(request.user)

    if request.method == "POST":
        form = RoleForm(request.POST)
        if form.is_valid():
            role = form.save(commit=False)
            if not _is_platform_admin(request.user):
                role.institution = request.user.institution
            elif not role.institution_id:
                form.add_error("institution", "Veuillez sélectionner un établissement.")
                return render(request, "accounts/role_form.html", {"form": form})
            role.save()
            messages.success(request, f"Rôle « {role.name} » enregistré.")
            return redirect("accounts:role_list")
    else:
        form = RoleForm()
        if not _is_platform_admin(request.user) and "institution" in form.fields:
            form.fields["institution"].queryset = type(request.user.institution).objects.filter(
                pk=request.user.institution_id
            )
            form.fields["institution"].initial = request.user.institution

    return render(request, "accounts/role_form.html", {"form": form})


@login_required
def role_update_view(request, pk: int):
    _require_account_manager(request.user)

    if _is_platform_admin(request.user):
        role = get_object_or_404(Role, pk=pk)
    else:
        role = get_object_or_404(Role, pk=pk, institution=request.user.institution)

    if request.method == "POST":
        form = RoleForm(request.POST, instance=role)
        if form.is_valid():
            form.save()
            messages.success(request, f"Rôle « {role.name} » mis à jour.")
            return redirect("accounts:role_list")
    else:
        form = RoleForm(instance=role)

    return render(request, "accounts/role_form.html", {"form": form, "role": role})