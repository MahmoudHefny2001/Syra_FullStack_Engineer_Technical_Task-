from django.db import transaction

from .models import Approval, Order, Payment, RefundRequest
from .money import format_amount


class ReviewConflict(Exception):
    pass


REVIEWABLE = {RefundRequest.Status.RECEIVED, RefundRequest.Status.TRIAGED}
PAYMENT_STATUSES = {
    RefundRequest.Status.APPROVED,
    RefundRequest.Status.PAID,
    RefundRequest.Status.FAILED,
}


def require_current_review(refund, revision):
    if refund.review_revision != revision:
        raise ReviewConflict("The review changed. Reload it before making a decision.")


@transaction.atomic
def save_review(refund_id, revision, data):
    refund = RefundRequest.objects.select_for_update().get(pk=refund_id)
    if refund.status not in REVIEWABLE or refund.approvals.exists():
        raise ReviewConflict("The review is locked after a decision has been recorded.")
    require_current_review(refund, revision)
    for field, value in data.items():
        setattr(refund, field, value)
    refund.review_revision += 1
    refund.status = RefundRequest.Status.TRIAGED
    refund.save()


@transaction.atomic
def approve(refund_id, agent, revision):
    refund = RefundRequest.objects.select_for_update().get(pk=refund_id)
    if refund.status in PAYMENT_STATUSES:
        return
    if refund.status not in REVIEWABLE:
        raise ReviewConflict("This request has already been rejected.")
    require_current_review(refund, revision)
    if not refund.order_id or not refund.amount_minor:
        raise ReviewConflict("Save an order and an amount before approving the request.")
    if refund.approvals.filter(agent=agent).exists():
        return

    # Approvals for different requests on the same order share this lock.
    order = Order.objects.select_for_update(no_key=True).get(pk=refund.order_id)
    remaining = order.remaining_minor()
    if refund.amount_minor > remaining:
        raise ReviewConflict(
            f"Order {order.number} has only {format_amount(remaining)} EGP available."
        )

    Approval.objects.create(refund=refund, agent=agent)
    if refund.approvals.count() == refund.approvals_required:
        Payment.objects.create(refund=refund)
        refund.status = RefundRequest.Status.APPROVED
    refund.save(update_fields=["status", "updated_at"])


@transaction.atomic
def reject(refund_id, agent, revision):
    refund = RefundRequest.objects.select_for_update().get(pk=refund_id)
    if refund.status == RefundRequest.Status.REJECTED:
        return
    if refund.status not in REVIEWABLE:
        raise ReviewConflict("This request already has a payment decision.")
    require_current_review(refund, revision)
    refund.rejected_by = agent
    refund.status = RefundRequest.Status.REJECTED
    refund.save(update_fields=["status", "rejected_by", "updated_at"])
