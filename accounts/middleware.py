from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse

from .services import is_demo_account_expired


class DemoExpirationMiddleware:
    """Déconnecte les comptes démo expirés et redirige vers la page de connexion."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False) and is_demo_account_expired(user):
            login_url = self._get_login_url()
            # Évite une boucle de redirection si l'utilisateur est déjà sur la page de connexion
            if request.path != login_url:
                logout(request)
                messages.warning(
                    request,
                    "Votre session de démonstration a expiré. Veuillez vous reconnecter ou demander un nouvel accès.",
                )
                return redirect(login_url)

        return self.get_response(request)

    @staticmethod
    def _get_login_url() -> str:
        try:
            return reverse("accounts:login")
        except NoReverseMatch:
            return "/accounts/login/"