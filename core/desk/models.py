from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

from .money import MAX_MINOR, SECOND_APPROVAL_MINOR


class Reason(models.TextChoices):
    DAMAGED = "damaged", "Damaged item"
    MISSING = "missing", "Missing delivery or item"
    DUPLICATE = "duplicate_charge", "Duplicate charge"
    CHANGED_MIND = "changed_mind", "Changed mind"
    OTHER = "other", "Other"


class Urgency(models.TextChoices):
    LOW = "low", "Low"
    NORMAL = "normal", "Normal"
    HIGH = "high", "High"


class Order(models.Model):
    number = models.CharField(max_length=32, unique=True)
    paid_minor = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(paid_minor__gt=0, paid_minor__lte=MAX_MINOR),
                name="order_paid_in_supported_range",
            ),
        ]

    def remaining_minor(self):
        reserved = self.refunds.filter(
            status__in=[RefundRequest.Status.APPROVED, RefundRequest.Status.PAID],
        ).aggregate(total=Sum("amount_minor", default=0))["total"]
        return self.paid_minor - reserved


class RefundRequest(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        TRIAGED = "triaged", "Triaged"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"

    class Triage(models.TextChoices):
        PENDING = "pending", "Pending"
        READY = "ready", "Suggestion available"
        MANUAL = "manual", "Manual handling"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    message = models.TextField()
    status = models.CharField(max_length=12, choices=Status, default=Status.RECEIVED)
    triage_state = models.CharField(max_length=10, choices=Triage, default=Triage.PENDING)
    triage_lease_until = models.DateTimeField(null=True, blank=True)
    suggestion = models.JSONField(null=True, blank=True)

    order = models.ForeignKey(
        Order, null=True, blank=True, on_delete=models.PROTECT, related_name="refunds"
    )
    amount_minor = models.PositiveBigIntegerField(null=True, blank=True)
    reason_category = models.CharField(max_length=20, choices=Reason, blank=True)
    urgency = models.CharField(max_length=8, choices=Urgency, blank=True)
    reply = models.CharField(max_length=600, blank=True)
    review_revision = models.PositiveIntegerField(default=0)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rejections",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["order", "status"]),
            models.Index(fields=["triage_state", "triage_lease_until", "created_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_minor__isnull=True)
                | Q(amount_minor__gt=0, amount_minor__lte=MAX_MINOR),
                name="refund_amount_in_supported_range",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["approved", "paid", "failed"])
                | Q(order__isnull=False, amount_minor__isnull=False),
                name="payment_status_requires_review",
            ),
        ]

    @property
    def approvals_required(self):
        return 2 if (self.amount_minor or 0) > SECOND_APPROVAL_MINOR else 1


class Approval(models.Model):
    refund = models.ForeignKey(RefundRequest, on_delete=models.PROTECT, related_name="approvals")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["refund", "agent"], name="one_approval_per_agent"),
        ]


class Payment(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RETRYING = "retrying", "Awaiting provider confirmation"
        PAID = "paid", "Paid"
        DECLINED = "declined", "Declined"
        UNCONFIRMED = "unconfirmed", "Needs reconciliation"

    refund = models.OneToOneField(RefundRequest, on_delete=models.PROTECT, related_name="payment")
    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    state = models.CharField(max_length=12, choices=State, default=State.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    provider_reference = models.CharField(max_length=80, blank=True)
    last_error = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_attempt_at"])]
