from django import forms
from core.models import DemoRequest, Institution


class InstitutionForm(forms.ModelForm):
    create_default_roles = forms.BooleanField(
        required=False,
        initial=True,
        label="Créer automatiquement les rôles par défaut pour cet établissement",
    )

    class Meta:
        model = Institution
        fields = [
            "name",
            "is_active",
            "enable_students",
            "enable_finance",
            "enable_hr",
            "enable_library",
            "enable_print_service",
            "enable_magasin",
        ]
        labels = {
            "name": "Nom de l'établissement",
            "is_active": "Établissement actif",
            "enable_students": "Module Étudiants & Inscriptions",
            "enable_finance": "Module Finances & Paiements",
            "enable_hr": "Module Personnel / RH",
            "enable_library": "Module Bibliothèque",
            "enable_print_service": "Module Demandes d'impression",
            "enable_magasin": "Module Magasin / Stock",
        }

    def __init__(self, *args, is_create: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        if not is_create and "create_default_roles" in self.fields:
            del self.fields["create_default_roles"]


class DemoRequestForm(forms.ModelForm):
    class Meta:
        model = DemoRequest
        fields = ["full_name", "institution_name", "phone", "email", "message"]
        widgets = {
            "full_name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex. : Karim Ben Ali",
            }),
            "institution_name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Nom de l'école ou du centre de formation",
            }),
            "phone": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex. : +216 20 000 000",
            }),
            "email": forms.EmailInput(attrs={
                "class": "form-control",
                "placeholder": "contact@etablissement.tn",
            }),
            "message": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Modules souhaités, nombre d'étudiants, questions...",
            }),
        }