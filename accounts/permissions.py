# décorateur @require_feature pour les vues fonctions et mixin FeatureRequiredMixin pour les vues classes.

from functools import wraps
from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from .services import user_has_feature


def require_feature(feature_name: str, module_name: str | None = None):
    """Décorateur pour vues basées sur une fonction."""
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not user_has_feature(request.user, feature_name, module_name=module_name):
                raise PermissionDenied("Accès refusé : module désactivé ou fonctionnalité non autorisée.")
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


class FeatureRequiredMixin(AccessMixin):
    """Mixin pour vues basées sur une classe (Class-Based Views)."""
    required_feature: str | None = None
    required_module: str | None = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not self.required_feature or not user_has_feature(
            request.user,
            self.required_feature,
            module_name=self.required_module,
        ):
            raise PermissionDenied("Accès refusé : module désactivé ou fonctionnalité non autorisée.")
        return super().dispatch(request, *args, **kwargs)