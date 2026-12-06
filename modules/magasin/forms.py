from decimal import Decimal
from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory
from accounts.services import is_platform_admin
from core.models import Institution
from .models import Article, StockMovement, Supplier, SupplyOrder, SupplyOrderLine


def _apply_bootstrap_classes(fields):
    """Applique automatiquement les classes Bootstrap adaptées à chaque type de widget."""
    for field in fields.values():
        if isinstance(field.widget, forms.CheckboxInput):
            field.widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(field.widget, forms.Select):
            field.widget.attrs.setdefault("class", "form-select")
        else:
            field.widget.attrs.setdefault("class", "form-control")


class SupplierForm(forms.ModelForm):
    """Formulaire de création et modification d'un fournisseur isolé par établissement."""

    class Meta:
        model = Supplier
        fields = [
            "institution",
            "name",
            "phone",
            "email",
            "tax_id",
            "address",
            "is_active",
        ]

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        platform_admin = is_platform_admin(actor)

        # Restreint et verrouille l'établissement pour les utilisateurs non Super Admin
        if "institution" in self.fields:
            if platform_admin:
                self.fields["institution"].queryset = Institution.objects.order_by("name")
            else:
                inst = getattr(actor, "institution", None)
                self.fields["institution"].queryset = (
                    Institution.objects.filter(pk=inst.pk) if inst else Institution.objects.none()
                )
                self.fields["institution"].initial = inst
                self.fields["institution"].disabled = True

        _apply_bootstrap_classes(self.fields)

    def clean_institution(self):
        """Préserve l'établissement de l'utilisateur lorsque le champ est désactivé."""
        if "institution" in self.fields and self.fields["institution"].disabled and self.actor:
            return getattr(self.actor, "institution", None)
        return self.cleaned_data.get("institution")


class ArticleForm(forms.ModelForm):
    """Formulaire de création et modification d'un article de stock."""

    class Meta:
        model = Article
        fields = [
            "institution",
            "supplier",
            "sku",
            "name",
            "category",
            "location",
            "unit",
            "unit_price_tnd",
            "quantity_in_stock",
            "min_stock_threshold",
            "is_active",
        ]

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        platform_admin = is_platform_admin(actor)

        if "institution" in self.fields:
            if platform_admin:
                self.fields["institution"].queryset = Institution.objects.order_by("name")
            else:
                inst = getattr(actor, "institution", None)
                self.fields["institution"].queryset = (
                    Institution.objects.filter(pk=inst.pk) if inst else Institution.objects.none()
                )
                self.fields["institution"].initial = inst
                self.fields["institution"].disabled = True

        # Filtre les fournisseurs actifs selon l'établissement concerné
        if "supplier" in self.fields:
            inst = getattr(self.instance, "institution", None) or (
                None if platform_admin else getattr(actor, "institution", None)
            )
            suppliers_qs = Supplier.objects.filter(is_active=True).order_by("name")
            if inst:
                suppliers_qs = suppliers_qs.filter(institution=inst)
            elif not platform_admin:
                suppliers_qs = Supplier.objects.none()
            self.fields["supplier"].queryset = suppliers_qs

        _apply_bootstrap_classes(self.fields)

    def clean_institution(self):
        if "institution" in self.fields and self.fields["institution"].disabled and self.actor:
            return getattr(self.actor, "institution", None)
        return self.cleaned_data.get("institution")

    def clean_quantity_in_stock(self):
        qty = self.cleaned_data.get("quantity_in_stock")
        if qty is not None and qty < Decimal("0.00"):
            raise forms.ValidationError("Le stock initial ne peut pas être négatif.")
        return qty

    def clean_min_stock_threshold(self):
        threshold = self.cleaned_data.get("min_stock_threshold")
        if threshold is not None and threshold < Decimal("0.00"):
            raise forms.ValidationError("Le seuil d'alerte ne peut pas être négatif.")
        return threshold


class StockMovementForm(forms.Form):
    """Formulaire d'enregistrement d'une entrée, sortie ou ajustement de stock."""

    article = forms.ModelChoiceField(
        queryset=Article.objects.none(),
        label="Article",
    )
    movement_type = forms.ChoiceField(
        choices=StockMovement.MovementType.choices,
        label="Type de mouvement",
    )
    quantity = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Quantité (ou nouveau stock si ajustement)",
    )
    supplier = forms.ModelChoiceField(
        queryset=Supplier.objects.none(),
        required=False,
        label="Fournisseur (entrée stock)",
    )
    reference_doc = forms.CharField(
        required=False,
        max_length=80,
        label="N° Bon (BL / Bon de sortie)",
    )
    recipient = forms.CharField(
        required=False,
        max_length=120,
        label="Service / Bénéficiaire",
    )
    note = forms.CharField(
        required=False,
        max_length=255,
        label="Motif / Observation",
    )

    def __init__(
        self,
        *args,
        articles_queryset=None,
        suppliers_queryset=None,
        initial_article=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if articles_queryset is not None:
            self.fields["article"].queryset = articles_queryset.filter(is_active=True).order_by("name", "sku")
        if suppliers_queryset is not None:
            self.fields["supplier"].queryset = suppliers_queryset.filter(is_active=True).order_by("name")

        # Pré-remplit l'article et son fournisseur principal si lancé depuis une ligne d'article
        if initial_article is not None:
            self.fields["article"].initial = initial_article
            if not self.fields["supplier"].initial and initial_article.supplier_id:
                self.fields["supplier"].initial = initial_article.supplier

        _apply_bootstrap_classes(self.fields)


class SupplyOrderForm(forms.ModelForm):
    """Formulaire d'en-tête d'un bon de commande fournisseur multi-lignes."""

    class Meta:
        model = SupplyOrder
        fields = [
            "institution",
            "supplier",
            "reference",
            "status",
            "expected_date",
            "note",
        ]
        widgets = {
            "expected_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, actor=None, suppliers_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        platform_admin = is_platform_admin(actor)

        if "institution" in self.fields:
            if platform_admin:
                self.fields["institution"].queryset = Institution.objects.order_by("name")
            else:
                inst = getattr(actor, "institution", None)
                self.fields["institution"].queryset = (
                    Institution.objects.filter(pk=inst.pk) if inst else Institution.objects.none()
                )
                self.fields["institution"].initial = inst
                self.fields["institution"].disabled = True

        inst = getattr(self.instance, "institution", None) or (
            None if platform_admin else getattr(actor, "institution", None)
        )

        if suppliers_queryset is not None:
            self.fields["supplier"].queryset = suppliers_queryset.filter(is_active=True).order_by("name")
        else:
            qs_sup = Supplier.objects.filter(is_active=True).order_by("name")
            if inst:
                qs_sup = qs_sup.filter(institution=inst)
            elif not platform_admin:
                qs_sup = Supplier.objects.none()
            self.fields["supplier"].queryset = qs_sup

        # La réception et les réceptions partielles passent par les services dédiés de stock
        if "status" in self.fields:
            self.fields["status"].choices = [
                (val, label)
                for val, label in SupplyOrder.Status.choices
                if val not in (SupplyOrder.Status.RECEIVED, SupplyOrder.Status.PARTIAL)
            ]
            if not self.instance.pk:
                self.fields["status"].initial = SupplyOrder.Status.ORDERED

        _apply_bootstrap_classes(self.fields)

    def clean_institution(self):
        if "institution" in self.fields and self.fields["institution"].disabled and self.actor:
            return getattr(self.actor, "institution", None)
        return self.cleaned_data.get("institution")


class BaseSupplyOrderLineFormSet(BaseInlineFormSet):
    """Filtre les articles actifs de l'établissement et contrôle la validité des lignes."""

    def __init__(self, *args, articles_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        for form in self.forms:
            if "article" in form.fields:
                qs = (
                    articles_queryset
                    if articles_queryset is not None
                    else Article.objects.all()
                )
                form.fields["article"].queryset = qs.filter(is_active=True).order_by("name", "sku")

            _apply_bootstrap_classes(form.fields)

    def clean(self):
        """Vérifie chaque ligne non supprimée et exige au moins une ligne valide."""
        super().clean()
        if any(self.errors):
            return

        active_lines_count = 0
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or not form.cleaned_data:
                continue
            if form.cleaned_data.get("DELETE"):
                continue

            article = form.cleaned_data.get("article")
            qty = form.cleaned_data.get("ordered_quantity")
            price = form.cleaned_data.get("unit_price_tnd")

            # Ignore les lignes vides supplémentaires
            if not article and (not qty or qty <= Decimal("0.00")):
                continue

            if not article:
                form.add_error("article", "Sélectionnez un article pour cette ligne.")
                continue
            if qty is None or qty <= Decimal("0.00"):
                form.add_error("ordered_quantity", "La quantité commandée doit être supérieure à zéro.")
                continue
            if price is not None and price < Decimal("0.000"):
                form.add_error("unit_price_tnd", "Le prix unitaire en TND ne peut pas être négatif.")
                continue

            active_lines_count += 1

        if active_lines_count == 0:
            raise forms.ValidationError("Ajoutez au moins une ligne d'article au bon de commande.")


# Formset inline pour saisir plusieurs articles (quantité et prix unitaire TND) sur un bon
SupplyOrderLineFormSet = inlineformset_factory(
    SupplyOrder,
    SupplyOrderLine,
    formset=BaseSupplyOrderLineFormSet,
    fields=["article", "ordered_quantity", "unit_price_tnd"],
    extra=3,
    can_delete=True,
)