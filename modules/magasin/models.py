from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from core.models import Institution


class Supplier(models.Model):
    """Représente un fournisseur rattaché à un établissement (isolation multi-tenant)."""

    # Isolation par établissement : chaque fournisseur appartient à une Institution donnée
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="magasin_suppliers",
        verbose_name=_("Établissement"),
    )
    name = models.CharField(max_length=160, verbose_name=_("Nom du fournisseur"))
    phone = models.CharField(max_length=30, blank=True, verbose_name=_("Téléphone"))
    email = models.EmailField(blank=True, verbose_name=_("E-mail"))
    # Matricule fiscal utile pour le suivi administratif / comptable en Tunisie
    tax_id = models.CharField(max_length=50, blank=True, verbose_name=_("Matricule fiscal"))
    address = models.CharField(max_length=255, blank=True, verbose_name=_("Adresse"))
    # Permet de désactiver un fournisseur sans supprimer son historique
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            # Deux fournisseurs d'établissements différents peuvent porter le même nom,
            # mais pas deux fournisseurs dans le même établissement.
            models.UniqueConstraint(
                fields=["institution", "name"],
                name="unique_supplier_name_per_institution",
            )
        ]
        verbose_name = _("Fournisseur")
        verbose_name_plural = _("Fournisseurs")

    def __str__(self):
        return self.name


class Article(models.Model):
    """Représente un article stocké dans le magasin d'un établissement."""

    class Unit(models.TextChoices):
        UNIT = "UNIT", _("Unité")
        BOX = "BOX", _("Boîte")
        PACK = "PACK", _("Paquet")
        RAM = "RAM", _("Rame")
        LITER = "LITER", _("Litre")
        KG = "KG", _("Kilogramme")

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="magasin_articles",
        verbose_name=_("Établissement"),
    )
    # SET_NULL évite de perdre l'article si le fournisseur référent est supprimé
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="articles",
        verbose_name=_("Fournisseur principal"),
    )
    sku = models.CharField(max_length=50, verbose_name=_("Référence / Code"))
    name = models.CharField(max_length=180, verbose_name=_("Désignation"))
    category = models.CharField(max_length=100, blank=True, verbose_name=_("Catégorie"))
    location = models.CharField(max_length=80, blank=True, verbose_name=_("Emplacement / Rayon"))
    unit = models.CharField(
        max_length=12,
        choices=Unit.choices,
        default=Unit.UNIT,
        verbose_name=_("Unité"),
    )
    # 3 décimales pour la précision monétaire en dinar tunisien (TND / millimes)
    unit_price_tnd = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        default=Decimal("0.000"),
        verbose_name=_("Prix unitaire (TND)"),
    )
    quantity_in_stock = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Quantité en stock"),
    )
    # Seuil en dessous duquel l'article passe en alerte « Stock bas »
    min_stock_threshold = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("5.00"),
        verbose_name=_("Seuil d'alerte"),
    )
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "sku"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "sku"],
                name="unique_article_sku_per_institution",
            )
        ]
        verbose_name = _("Article de magasin")
        verbose_name_plural = _("Articles de magasin")

    def __str__(self):
        return f"{self.sku} - {self.name}"

    @property
    def is_low_stock(self) -> bool:
        """Vrai si la quantité actuelle est inférieure ou égale au seuil d'alerte."""
        return self.quantity_in_stock <= self.min_stock_threshold

    @property
    def is_out_of_stock(self) -> bool:
        """Vrai si l'article est en rupture totale de stock."""
        return self.quantity_in_stock <= Decimal("0.00")

    @property
    def stock_value_tnd(self) -> Decimal:
        """Calcule la valeur du stock de l'article en TND arrondie au millième."""
        return (self.quantity_in_stock * self.unit_price_tnd).quantize(Decimal("0.001"))


class StockMovement(models.Model):
    """Trace chaque entrée, sortie ou ajustement d'inventaire sur un article."""

    class MovementType(models.TextChoices):
        IN = "IN", _("Entrée stock")
        OUT = "OUT", _("Sortie stock")
        ADJUST = "ADJUST", _("Ajustement inventaire")

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="stock_movements",
        verbose_name=_("Établissement"),
    )
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name="movements",
        verbose_name=_("Article"),
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movements",
        verbose_name=_("Fournisseur (si entrée)"),
    )
    movement_type = models.CharField(
        max_length=10,
        choices=MovementType.choices,
        verbose_name=_("Type de mouvement"),
    )
    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name=_("Quantité"),
    )
    # Conservation des soldes avant et après mouvement pour audit et traçabilité
    stock_before = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Stock avant"),
    )
    stock_after = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Stock après"),
    )
    # Numéro de bon de livraison (BL) ou de bon de sortie
    reference_doc = models.CharField(
        max_length=80,
        blank=True,
        verbose_name=_("N° Bon (BL / Bon de sortie)"),
    )
    # Service, classe ou personne ayant reçu l'article lors d'une sortie
    recipient = models.CharField(
        max_length=120,
        blank=True,
        verbose_name=_("Service / Bénéficiaire"),
    )
    note = models.CharField(max_length=255, blank=True, verbose_name=_("Motif / Observation"))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="magasin_movements",
        verbose_name=_("Auteur"),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Mouvement de stock")
        verbose_name_plural = _("Mouvements de stock")

    def __str__(self):
        return f"{self.get_movement_type_display()} · {self.article.sku} ({self.quantity})"

    def clean(self):
        """Vérifie que l'article et le fournisseur appartiennent bien au même établissement."""
        if self.article_id and self.institution_id and self.article.institution_id != self.institution_id:
            raise ValidationError(_("L'article sélectionné appartient à un autre établissement."))
        if self.supplier_id and self.institution_id and self.supplier.institution_id != self.institution_id:
            raise ValidationError(_("Le fournisseur sélectionné appartient à un autre établissement."))

    def save(self, *args, **kwargs):
        """Synchronise automatiquement l'établissement à partir de l'article si non renseigné."""
        if self.article_id and not self.institution_id:
            self.institution = self.article.institution
        super().save(*args, **kwargs)


class SupplyOrder(models.Model):
    """Représente un bon d'approvisionnement / commande fournisseur avant réception en stock."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", _("Brouillon")
        ORDERED = "ORDERED", _("Commandé")
        RECEIVED = "RECEIVED", _("Réceptionné")
        CANCELLED = "CANCELLED", _("Annulé")

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="supply_orders",
        verbose_name=_("Établissement"),
    )
    # PROTECT empêche la suppression d'un fournisseur référencé dans une commande
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="supply_orders",
        verbose_name=_("Fournisseur"),
    )
    article = models.ForeignKey(
        Article,
        on_delete=models.PROTECT,
        related_name="supply_orders",
        verbose_name=_("Article"),
    )
    reference = models.CharField(max_length=80, verbose_name=_("N° Bon de commande"))
    ordered_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name=_("Quantité commandée"),
    )
    unit_price_tnd = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        default=Decimal("0.000"),
        verbose_name=_("Prix unitaire (TND)"),
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ORDERED,
        verbose_name=_("Statut"),
    )
    expected_date = models.DateField(null=True, blank=True, verbose_name=_("Date prévue"))
    received_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Réceptionné le"))
    note = models.CharField(max_length=255, blank=True, verbose_name=_("Observation"))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_supply_orders",
        verbose_name=_("Créé par"),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Bon d'approvisionnement")
        verbose_name_plural = _("Bons d'approvisionnement")

    def __str__(self):
        return f"{self.reference} · {self.supplier.name} ({self.get_status_display()})"

    @property
    def total_amount_tnd(self) -> Decimal:
        """Montant total de la commande en TND."""
        return (self.ordered_quantity * self.unit_price_tnd).quantize(Decimal("0.001"))