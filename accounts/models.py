from django.contrib.auth.models import AbstractUser
from django.db import models
from core.models import Institution


class Role(models.Model):
    institution = models.ForeignKey( Institution, on_delete=models.CASCADE, related_name="roles", )
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=40)

    can_manage_students = models.BooleanField(default=False)
    can_manage_finance = models.BooleanField(default=False)
    can_manage_hr = models.BooleanField(default=False)
    can_manage_library = models.BooleanField(default=False)
    can_request_print = models.BooleanField(default=False, verbose_name="Demander une impression")
    can_process_print = models.BooleanField(default=False, verbose_name="Traiter les impressions")
    can_manage_magasin = models.BooleanField(default=False, verbose_name="Gérer le magasin / stock")

    class Meta:
        unique_together = ("institution", "code")

    def __str__(self):
        return f"{self.institution.name} - {self.name}"


class User(AbstractUser):
    is_super_admin = models.BooleanField(default=False)
    is_demo = models.BooleanField(default=False, verbose_name="Compte de démonstration")
    demo_expires_at = models.DateTimeField(null=True, blank=True, verbose_name="Expiration démo")

    institution = models.ForeignKey( Institution,  on_delete=models.CASCADE,  null=True, blank=True, related_name="users", )
    role = models.ForeignKey( Role, on_delete=models.SET_NULL, null=True, blank=True, related_name="users", )

    def is_demo_expired(self) -> bool:
        from django.utils import timezone
        return bool(self.is_demo and self.demo_expires_at and timezone.now() > self.demo_expires_at)