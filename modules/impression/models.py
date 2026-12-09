from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.db import models
from core.models import Institution


class PrintPricing(models.Model):
    """Paramètres tarifaires d'impression (en TND) par établissement."""

    institution = models.OneToOneField(
        Institution,
        on_delete=models.CASCADE,
        related_name="print_pricing",
        verbose_name="Établissement",
    )
    a4_bw_tnd = models.DecimalField(
        "A4 Noir & Blanc (TND / page)",
        max_digits=8,
        decimal_places=3,
        default=Decimal("0.050"),
    )
    a3_bw_tnd = models.DecimalField(
        "A3 Noir & Blanc (TND / page)",
        max_digits=8,
        decimal_places=3,
        default=Decimal("0.100"),
    )
    a4_color_tnd = models.DecimalField(
        "A4 Couleur (TND / page)",
        max_digits=8,
        decimal_places=3,
        default=Decimal("0.300"),
    )
    a3_color_tnd = models.DecimalField(
        "A3 Couleur (TND / page)",
        max_digits=8,
        decimal_places=3,
        default=Decimal("0.600"),
    )
    duplex_discount_pct = models.DecimalField(
        "Remise Recto / Verso (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Tarif d'impression"
        verbose_name_plural = "Tarifs d'impression"

    def __str__(self):
        return f"Tarifs impression - {self.institution}"


class PrintRequest(models.Model):
    class ColorMode(models.TextChoices):
        BW = "BW", "Noir & Blanc"
        COLOR = "COLOR", "Couleur"

    class DuplexMode(models.TextChoices):
        SINGLE = "SINGLE", "Recto simple"
        DOUBLE = "DOUBLE", "Recto / Verso"

    class PaperFormat(models.TextChoices):
        A4 = "A4", "A4"
        A3 = "A3", "A3"

    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        IN_PROGRESS = "IN_PROGRESS", "En cours de tirage"
        COMPLETED = "COMPLETED", "Prêt / Terminé"
        REJECTED = "REJECTED", "Rejeté"
        CANCELLED = "CANCELLED", "Annulé"

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="print_requests",
    )
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="submitted_print_requests",
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="processed_print_requests",
    )

    title = models.CharField("Intitulé du support", max_length=200)
    document = models.FileField("Fichier (PDF / Doc)", upload_to="impression/%Y/%m/")
    page_count = models.PositiveIntegerField("Nombre de pages", default=1)
    copies = models.PositiveIntegerField("Nombre d'exemplaires", default=1)

    paper_format = models.CharField(
        "Format", max_length=10, choices=PaperFormat.choices, default=PaperFormat.A4
    )
    color_mode = models.CharField(
        "Impression", max_length=10, choices=ColorMode.choices, default=ColorMode.BW
    )
    duplex_mode = models.CharField(
        "Mode", max_length=10, choices=DuplexMode.choices, default=DuplexMode.DOUBLE
    )

    unit_page_price_tnd = models.DecimalField(
        "Tarif / page (TND)", max_digits=8, decimal_places=3, default=Decimal("0.050")
    )
    total_cost_tnd = models.DecimalField(
        "Coût estimé (TND)", max_digits=10, decimal_places=3, default=Decimal("0.000")
    )

    needed_by = models.DateField("Date souhaitée", null=True, blank=True)
    note = models.TextField("Consignes (reliure, agrafage, etc.)", blank=True)
    rejection_reason = models.CharField("Motif de rejet", max_length=255, blank=True)

    status = models.CharField(
        "Statut", max_length=20, choices=Status.choices, default=Status.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Demande d'impression"
        verbose_name_plural = "Demandes d'impression"

    def __str__(self):
        return f"{self.title} ({self.copies} ex. - {self.get_status_display()})"

    @property
    def total_pages(self) -> int:
        return (self.page_count or 0) * (self.copies or 0)

    def _get_pricing(self):
        """Récupère les tarifs enregistrés pour l'établissement, ou les valeurs par défaut."""
        inst = self.institution or getattr(self.requester, "institution", None)
        if inst:
            pricing = PrintPricing.objects.filter(institution=inst).first()
            if pricing:
                return pricing
        return PrintPricing(
            a4_bw_tnd=Decimal("0.050"),
            a3_bw_tnd=Decimal("0.100"),
            a4_color_tnd=Decimal("0.300"),
            a3_color_tnd=Decimal("0.600"),
            duplex_discount_pct=Decimal("0.00"),
        )

    def compute_cost_tnd(self) -> Decimal:
        pricing = self._get_pricing()

        if self.color_mode == self.ColorMode.COLOR:
            base_rate = (
                pricing.a4_color_tnd
                if self.paper_format == self.PaperFormat.A4
                else pricing.a3_color_tnd
            )
        else:
            base_rate = (
                pricing.a4_bw_tnd
                if self.paper_format == self.PaperFormat.A4
                else pricing.a3_bw_tnd
            )

        unit_price = Decimal(base_rate)
        total = Decimal(self.total_pages) * unit_price

        if self.duplex_mode == self.DuplexMode.DOUBLE and pricing.duplex_discount_pct:
            factor = (Decimal("100.00") - Decimal(pricing.duplex_discount_pct)) / Decimal("100.00")
            total = total * factor

        quant = Decimal("0.001")
        self.unit_page_price_tnd = unit_price.quantize(quant, rounding=ROUND_HALF_UP)
        self.total_cost_tnd = total.quantize(quant, rounding=ROUND_HALF_UP)
        return self.total_cost_tnd

    def save(self, *args, **kwargs):
        if not self.institution_id and self.requester_id:
            self.institution = getattr(self.requester, "institution", None)
        self.compute_cost_tnd()
        super().save(*args, **kwargs)