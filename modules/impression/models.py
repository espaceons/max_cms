from decimal import Decimal
from django.conf import settings
from django.db import models
from core.models import Institution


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

    def compute_cost_tnd(self) -> Decimal:
        if self.color_mode == self.ColorMode.COLOR:
            base_rate = (
                Decimal("0.300")
                if self.paper_format == self.PaperFormat.A4
                else Decimal("0.600")
            )
        else:
            base_rate = (
                Decimal("0.050")
                if self.paper_format == self.PaperFormat.A4
                else Decimal("0.100")
            )

        self.unit_page_price_tnd = base_rate
        total = (Decimal(self.total_pages) * base_rate).quantize(Decimal("0.001"))
        self.total_cost_tnd = total
        return total

    def save(self, *args, **kwargs):
        self.compute_cost_tnd()
        super().save(*args, **kwargs)