import logging
import re
from dataclasses import dataclass
from datetime import timedelta

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Payment, RefundRequest

logger = logging.getLogger(__name__)
ACTIVE_STATES = (Payment.State.QUEUED, Payment.State.RETRYING)


@dataclass(frozen=True)
class ProviderResult:
    state: str
    reference: str = ""
    error: str = ""


@transaction.atomic
def claim_payment():
    now = timezone.now()
    payment = (
        Payment.objects.select_related("refund__order")
        .select_for_update(of=("self",), skip_locked=True)
        .filter(state__in=ACTIVE_STATES, next_attempt_at__lte=now)
        .order_by("next_attempt_at", "pk")
        .first()
    )
    if payment is None:
        return None
    if payment.attempts >= settings.PAYMENT_MAX_ATTEMPTS:
        mark_unconfirmed(payment, "attempt_lease_expired")
        return payment
    payment.attempts += 1
    payment.state = Payment.State.RETRYING
    payment.next_attempt_at = now + timedelta(seconds=settings.PAYMENT_TIMEOUT_SECONDS + 20)
    payment.save(update_fields=["state", "attempts", "next_attempt_at"])
    return payment


def mark_unconfirmed(payment, error):
    payment.state = Payment.State.UNCONFIRMED
    payment.last_error = error
    payment.next_attempt_at = None
    payment.save(update_fields=["state", "last_error", "next_attempt_at"])
    logger.warning(
        "Refund %s needs payment reconciliation (key %s)", payment.refund_id, payment.key
    )


def call_provider(client, payment):
    key = str(payment.key)
    payload = {
        "order_number": payment.refund.order.number,
        "amount_minor": payment.refund.amount_minor,
        "currency": "EGP",
    }
    try:
        response = client.post(
            settings.PAYMENT_URL,
            json=payload,
            headers={"Idempotency-Key": key, "X-Service-Token": settings.PAYMENT_TOKEN},
            timeout=settings.PAYMENT_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        receipt = response.json()
    except httpx.TimeoutException:
        return ProviderResult(Payment.State.RETRYING, error="provider_timeout")
    except httpx.HTTPStatusError as error:
        return ProviderResult(
            Payment.State.RETRYING, error=f"provider_http_{error.response.status_code}"
        )
    except (httpx.HTTPError, ValueError):
        return ProviderResult(Payment.State.RETRYING, error="provider_unavailable")

    if (
        isinstance(receipt, dict)
        and receipt.get("idempotency_key") == key
        and type(receipt.get("amount_minor")) is int
        and all(receipt.get(field) == value for field, value in payload.items())
    ):
        reference = receipt.get("reference")
        if (
            receipt.get("status") == "paid"
            and isinstance(reference, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", reference)
        ):
            return ProviderResult(Payment.State.PAID, reference=reference)
        if receipt.get("status") == "declined" and "reference" in receipt and reference is None:
            return ProviderResult(Payment.State.DECLINED, error="provider_declined")
    return ProviderResult(Payment.State.RETRYING, error="invalid_provider_receipt")


@transaction.atomic
def finish_payment(claim, result):
    payment = Payment.objects.select_for_update().get(pk=claim.pk)
    # A worker that lost its lease cannot overwrite a later attempt's result.
    if payment.state not in ACTIVE_STATES or payment.attempts != claim.attempts:
        return
    now = timezone.now()
    if result.state == Payment.State.RETRYING:
        if payment.attempts >= settings.PAYMENT_MAX_ATTEMPTS:
            mark_unconfirmed(payment, result.error)
            return
        payment.next_attempt_at = now + timedelta(seconds=2 ** min(payment.attempts - 1, 5))
    else:
        payment.next_attempt_at = None
        refund_status = (
            RefundRequest.Status.PAID
            if result.state == Payment.State.PAID
            else RefundRequest.Status.FAILED
        )
        RefundRequest.objects.filter(pk=payment.refund_id).update(
            status=refund_status, updated_at=now
        )
    payment.state = result.state
    payment.provider_reference = result.reference
    payment.last_error = result.error
    payment.save(update_fields=["state", "provider_reference", "last_error", "next_attempt_at"])


def process_payment(client: httpx.Client):
    payment = claim_payment()
    if payment is None:
        return False
    if payment.state in ACTIVE_STATES:
        finish_payment(payment, call_provider(client, payment))
    return True
