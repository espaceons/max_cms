from django.db import models
from django.utils.text import slugify


class Institution(models.Model):
    name = models.CharField(max_length=200, verbose_name="Nom de l'établissement")
    slug = models.SlugField(unique=True, blank=True)
    is_active = models.BooleanField(default=True, verbose_name="Établissement actif")

    # Activation des modules par le Super Admin
    enable_students = models.BooleanField(default=True, verbose_name="Module Étudiants")
    enable_finance = models.BooleanField(default=True, verbose_name="Module Finances")
    enable_hr = models.BooleanField(default=False, verbose_name="Module Personnel")
    enable_library = models.BooleanField(default=False, verbose_name="Module Bibliothèque")
    enable_print_service = models.BooleanField(default=False, verbose_name="Module Impression")
    enable_magasin = models.BooleanField(default=False, verbose_name="Module Magasin / Stock")

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

class DemoRequest(models.Model):
    full_name = models.CharField(max_length=150, verbose_name="Nom complet")
    institution_name = models.CharField(max_length=200, verbose_name="Établissement / Centre")
    phone = models.CharField(max_length=30, verbose_name="Téléphone")
    email = models.EmailField(blank=True, verbose_name="Adresse e-mail")
    message = models.TextField(blank=True, verbose_name="Besoins ou message")
    created_at = models.DateTimeField(auto_now_add=True)
    is_processed = models.BooleanField(default=False, verbose_name="Traité")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Demande de démo"
        verbose_name_plural = "Demandes de démo"

    def __str__(self):
        return f"{self.full_name} - {self.institution_name}"