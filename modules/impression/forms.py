from decimal import Decimal
from pathlib import Path
from django import forms
from .models import PrintPricing, PrintRequest

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx"}


class PrintRequestForm(forms.ModelForm):
    class Meta:
        model = PrintRequest
        fields = [
            "title",
            "document",
            "page_count",
            "copies",
            "paper_format",
            "color_mode",
            "duplex_mode",
            "needed_by",
            "note",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Ex. Évaluation Mathématiques - 5ème année",
                }
            ),
            "document": forms.ClearableFileInput(
                attrs={
                    "class": "form-control",
                    "accept": ".pdf,.doc,.docx",
                }
            ),
            "page_count": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": 1,
                }
            ),
            "copies": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": 1,
                }
            ),
            "paper_format": forms.Select(attrs={"class": "form-select"}),
            "color_mode": forms.Select(attrs={"class": "form-select"}),
            "duplex_mode": forms.Select(attrs={"class": "form-select"}),
            "needed_by": forms.DateInput(
                attrs={
                    "class": "form-control",
                    "type": "date",
                }
            ),
            "note": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 2,
                    "placeholder": "Agrafage, reliure, consignes particulières...",
                }
            ),
        }

    def clean_document(self):
        doc = self.cleaned_data.get("document")
        if doc:
            ext = Path(doc.name).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise forms.ValidationError(
                    "Format non pris en charge. Veuillez joindre un fichier PDF, DOC ou DOCX."
                )
        return doc

    def clean_page_count(self):
        pages = self.cleaned_data.get("page_count")
        if not pages or pages < 1:
            raise forms.ValidationError("Le nombre de pages doit être au moins égal à 1.")
        return pages

    def clean_copies(self):
        copies = self.cleaned_data.get("copies")
        if not copies or copies < 1:
            raise forms.ValidationError("Le nombre d'exemplaires doit être au moins égal à 1.")
        return copies

    def clean(self):
        cleaned = super().clean()
        doc = cleaned.get("document")

        if doc and Path(doc.name).suffix.lower() == ".pdf" and PdfReader is not None:
            try:
                reader = PdfReader(doc)
                detected = len(reader.pages)
                if detected > 0:
                    cleaned["page_count"] = detected
                if hasattr(doc, "seek"):
                    doc.seek(0)
            except Exception:
                # Si le PDF est protégé ou illisible, on conserve la saisie manuelle
                if hasattr(doc, "seek"):
                    doc.seek(0)

        return cleaned


class PrintPricingForm(forms.ModelForm):
    class Meta:
        model = PrintPricing
        fields = [
            "a4_bw_tnd",
            "a3_bw_tnd",
            "a4_color_tnd",
            "a3_color_tnd",
            "duplex_discount_pct",
        ]
        widgets = {
            "a4_bw_tnd": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "a3_bw_tnd": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "a4_color_tnd": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "a3_color_tnd": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "duplex_discount_pct": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}
            ),
        }

    def clean_duplex_discount_pct(self):
        value = self.cleaned_data.get("duplex_discount_pct")
        if value is not None and (value < Decimal("0.00") or value > Decimal("100.00")):
            raise forms.ValidationError("La remise recto / verso doit être comprise entre 0 % et 100 %.")
        return value