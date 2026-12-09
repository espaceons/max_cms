from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import PrintRequestForm
from .models import PrintRequest
from .services import (
    can_process_print,
    can_request_print,
    create_print_request,
    get_print_requests_queryset,
    require_impression_access,
    update_print_request_status,
)


@login_required
def print_request_list_view(request):
    """Liste les demandes d'impression selon le rôle (toutes pour l'opérateur, ses propres demandes pour le demandeur)."""
    require_impression_access(request.user)
    qs = get_print_requests_queryset(request.user)

    status = request.GET.get("status", "").strip()
    if status in dict(PrintRequest.Status.choices):
        qs = qs.filter(status=status)

    query = request.GET.get("q", "").strip()
    if query:
        qs = qs.filter(
            Q(title__icontains=query)
            | Q(requester__username__icontains=query)
            | Q(requester__first_name__icontains=query)
            | Q(requester__last_name__icontains=query)
        )

    query_params = request.GET.copy()
    query_params.pop("page", None)

    paginator = Paginator(qs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "impression/print_request_list.html",
        {
            "requests_page": page_obj,
            "query_string": query_params.urlencode(),
            "query": query,
            "status_filter": status,
            "status_choices": PrintRequest.Status.choices,
            "can_request": can_request_print(request.user),
            "can_process": can_process_print(request.user),
        },
    )


@login_required
def print_request_create_view(request):
    """Permet à un utilisateur autorisé (ex. Formateur) de soumettre une demande d'impression."""
    if not can_request_print(request.user):
        raise PermissionDenied("Vous n'avez pas le droit de soumettre une demande d'impression.")

    if request.method == "POST":
        form = PrintRequestForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                obj = create_print_request(
                    user=request.user,
                    print_req=form.save(commit=False),
                )
                messages.success(
                    request,
                    f"Demande « {obj.title} » enregistrée ({obj.total_pages} pages · {obj.total_cost_tnd} TND).",
                )
                return redirect("impression:list")
            except (PermissionDenied, ValidationError) as exc:
                form.add_error(None, getattr(exc, "message", str(exc)))
    else:
        form = PrintRequestForm()

    return render(request, "impression/print_request_form.html", {"form": form})


@require_POST
@login_required
def print_request_action_view(request, pk: int):
    """Traite les actions sur une demande : démarrer, terminer, rejeter ou annuler."""
    require_impression_access(request.user)
    new_status = request.POST.get("status", "").strip()
    reason = request.POST.get("reason", "").strip()

    try:
        updated = update_print_request_status(
            user=request.user,
            request_id=pk,
            new_status=new_status,
            rejection_reason=reason,
        )
        messages.success(
            request,
            f"Statut de « {updated.title} » mis à jour : {updated.get_status_display()}.",
        )
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, getattr(exc, "message", str(exc)))

    return redirect("impression:list")