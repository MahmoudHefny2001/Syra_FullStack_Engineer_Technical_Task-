from datetime import timedelta

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import RefundRequest
from .serializers import SuggestionInput


@transaction.atomic
def claim_triage():
    now = timezone.now()
    refund = (
        RefundRequest.objects.select_for_update(skip_locked=True)
        .filter(triage_state=RefundRequest.Triage.PENDING)
        .filter(Q(triage_lease_until__isnull=True) | Q(triage_lease_until__lte=now))
        .order_by("created_at", "pk")
        .first()
    )
    if refund is not None:
        refund.triage_lease_until = now + timedelta(seconds=settings.TRIAGE_TIMEOUT_SECONDS + 20)
        refund.save(update_fields=["triage_lease_until"])
    return refund


@transaction.atomic
def finish_triage(claim, suggestion):
    refund = RefundRequest.objects.select_for_update().get(pk=claim.pk)
    if refund.triage_lease_until != claim.triage_lease_until:
        return
    refund.triage_lease_until = None
    refund.triage_state = RefundRequest.Triage.MANUAL
    if suggestion is not None:
        refund.suggestion = suggestion
        refund.triage_state = RefundRequest.Triage.READY
        if refund.status == RefundRequest.Status.RECEIVED:
            refund.status = RefundRequest.Status.TRIAGED
    refund.save(
        update_fields=["triage_lease_until", "triage_state", "suggestion", "status", "updated_at"]
    )


def process_triage(client: httpx.Client):
    claim = claim_triage()
    if claim is None:
        return False
    suggestion = None
    try:
        response = client.post(
            settings.ASSISTANT_URL,
            json={"request_id": str(claim.pk), "message": claim.message},
            headers={"X-Service-Token": settings.ASSISTANT_TOKEN},
            timeout=settings.TRIAGE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        serializer = SuggestionInput(data=response.json())
        serializer.is_valid(raise_exception=True)
        suggestion = dict(serializer.validated_data)
    except (httpx.HTTPError, ValidationError, ValueError):
        # The original request stays reviewable when triage is unavailable or invalid.
        pass
    finish_triage(claim, suggestion)
    return True
