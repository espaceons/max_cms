from django import forms
from django.contrib.auth.forms import UserCreationForm
from core.models import Institution
from .models import Role, User


class RoleForm(forms.ModelForm):
    class Meta:
        model = Role
        fields = [
            "institution",
            "name",
            "code",
            "can_manage_students",
            "can_manage_finance",
            "can_manage_hr",
            "can_manage_library",
            "can_request_print",
            "can_process_print",
            "can_manage_magasin",
        ]


class InstitutionUserCreateForm(UserCreationForm):
    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "institution",
            "role",
            "is_active",
        ]

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.fields["institution"].queryset = Institution.objects.order_by("name")
        self.fields["role"].queryset = Role.objects.none()

        is_platform_admin = bool(
            actor and (actor.is_superuser or getattr(actor, "is_super_admin", False))
        )

        # Si l'utilisateur connecté n'est pas Super Admin, on verrouille son établissement
        if actor and not is_platform_admin and getattr(actor, "institution", None):
            self.fields["institution"].queryset = Institution.objects.filter(pk=actor.institution_id)
            self.fields["institution"].initial = actor.institution
            self.fields["institution"].disabled = True
            self.fields["role"].queryset = Role.objects.filter(institution=actor.institution).order_by("name")
        else:
            selected_institution_id = (
                self.data.get("institution")
                or self.initial.get("institution_id")
                or (
                    self.initial.get("institution").pk
                    if hasattr(self.initial.get("institution"), "pk")
                    else self.initial.get("institution")
                )
            )
            if selected_institution_id:
                self.fields["role"].queryset = Role.objects.filter(
                    institution_id=selected_institution_id
                ).order_by("name")

    def clean_institution(self):
        # Lorsqu'un champ est disabled=True dans Django, sa valeur vient de l'initial/actor
        if self.fields["institution"].disabled and self.actor and getattr(self.actor, "institution", None):
            return self.actor.institution
        return self.cleaned_data.get("institution")

    def clean(self):
        cleaned_data = super().clean()
        institution = cleaned_data.get("institution")
        role = cleaned_data.get("role")
        if institution and role and role.institution_id != institution.id:
            self.add_error("role", "Ce rôle n'appartient pas à l'établissement sélectionné.")
        return cleaned_data


class PrincipalAdminCreateForm(UserCreationForm):
    demo_days = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=365,
        initial=14,
        label="Durée de la démo (en jours)",
        help_text="Utilisé uniquement si « Compte de démonstration » est coché.",
    )

    class Meta:
        model = User
        fields = [
            "institution",
            "username",
            "first_name",
            "last_name",
            "email",
            "is_demo",
            "demo_days",
            "is_active",
        ]
        labels = {
            "institution": "Établissement (école / centre de formation)",
            "is_demo": "Compte de démonstration",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["institution"].queryset = Institution.objects.order_by("name")