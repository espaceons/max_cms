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
    """En-tête d'un bon de commande fournisseur pouvant regrouper plusieurs articles."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", _("Brouillon")
        ORDERED = "ORDERED", _("Commandé")
        PARTIAL = "PARTIAL", _("Réception partielle")
        RECEIVED = "RECEIVED", _("Réceptionné")
        CANCELLED = "CANCELLED", _("Annulé")

    # Isolation multi-tenant par établissement
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="supply_orders",
        verbose_name=_("Établissement"),
    )
    # PROTECT évite de supprimer un fournisseur lié à des commandes historiques
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="supply_orders",
        verbose_name=_("Fournisseur"),
    )
    reference = models.CharField(max_length=80, verbose_name=_("N° Bon de commande"))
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
        constraints = [
            # Évite deux bons portant la même référence au sein d'un même établissement
            models.UniqueConstraint(
                fields=["institution", "reference"],
                name="unique_supply_order_ref_per_institution",
            )
        ]
        verbose_name = _("Bon de commande")
        verbose_name_plural = _("Bons de commande")

    def __str__(self):
        return f"{self.reference} · {self.supplier.name} ({self.get_status_display()})"

    @property
    def lines_count(self) -> int:
        """Retourne le nombre de lignes d'articles rattachées à ce bon."""
        return self.lines.count()

    @property
    def total_amount_tnd(self) -> Decimal:
        """Calcule le montant total en TND (3 décimales) sur l'ensemble des lignes."""
        total = sum((line.line_total_tnd for line in self.lines.all()), Decimal("0.000"))
        return total.quantize(Decimal("0.001"))

    def clean(self):
        """Vérifie que le fournisseur appartient bien au même établissement que le bon."""
        if self.supplier_id and self.institution_id and self.supplier.institution_id != self.institution_id:
            raise ValidationError(_("Le fournisseur sélectionné appartient à un autre établissement."))


class SupplyOrderLine(models.Model):
    """Ligne d'article rattachée à un bon de commande multi-lignes."""

    # CASCADE : la suppression d'un bon de commande supprime ses lignes associées
    order = models.ForeignKey(
        SupplyOrder,
        on_delete=models.CASCADE,
        related_name="lines",
        verbose_name=_("Bon de commande"),
    )
    # PROTECT : empêche la suppression d'un article référencé dans une commande
    article = models.ForeignKey(
        Article,
        on_delete=models.PROTECT,
        related_name="supply_order_lines",
        verbose_name=_("Article"),
    )
    ordered_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name=_("Quantité commandée"),
    )
    received_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Quantité reçue"),
    )
    # 3 décimales pour le prix unitaire en dinar tunisien (TND)
    unit_price_tnd = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        default=Decimal("0.000"),
        verbose_name=_("Prix unitaire (TND)"),
    )

    class Meta:
        ordering = ["id"]
        verbose_name = _("Ligne de bon de commande")
        verbose_name_plural = _("Lignes de bon de commande")

    def __str__(self):
        return f"{self.article.sku} × {self.ordered_quantity}"

    @property
    def remaining_quantity(self) -> Decimal:
        """Quantité restante à réceptionner sur cette ligne."""
        rem = (self.ordered_quantity or Decimal("0.00")) - (
            self.received_quantity or Decimal("0.00")
        )
        return max(rem, Decimal("0.00")).quantize(Decimal("0.01"))

    @property
    def line_total_tnd(self) -> Decimal:
        """Montant total de la ligne en TND arrondi au millième."""
        return (self.ordered_quantity * self.unit_price_tnd).quantize(Decimal("0.001"))

    def clean(self):
        """Vérifie la quantité positive, le prix non négatif et la cohérence d'établissement."""
        if self.ordered_quantity is not None and self.ordered_quantity <= Decimal("0.00"):
            raise ValidationError(_("La quantité commandée doit être supérieure à zéro."))
        if self.unit_price_tnd is not None and self.unit_price_tnd < Decimal("0.000"):
            raise ValidationError(_("Le prix unitaire en TND ne peut pas être négatif."))
        if self.received_quantity is not None and self.received_quantity < Decimal("0.00"):
            raise ValidationError(_("La quantité reçue ne peut pas être négative."))
        if self.order_id and self.article_id and self.order.institution_id != self.article.institution_id:
            raise ValidationError(_("L'article sélectionné n'appartient pas au même établissement que le bon."))