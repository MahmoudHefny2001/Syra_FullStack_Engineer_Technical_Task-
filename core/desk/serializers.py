from rest_framework import serializers

from .models import Approval, Order, Payment, Reason, RefundRequest, Urgency
from .money import format_amount, parse_amount


class TextInput(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("Expected a string.")
        return super().to_internal_value(data)


class AmountInput(TextInput):
    def to_internal_value(self, data):
        text = super().to_internal_value(data)
        try:
            return parse_amount(text)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from error


class IntakeInput(serializers.Serializer):
    message = TextInput(max_length=4000, trim_whitespace=False)

    def validate_message(self, value):
        if not value.strip():
            raise serializers.ValidationError("Enter a customer message.")
        return value


class DecisionInput(serializers.Serializer):
    revision = serializers.IntegerField(min_value=0)


class ReviewInput(DecisionInput):
    order = serializers.SlugRelatedField(slug_field="number", queryset=Order.objects.all())
    amount = AmountInput(source="amount_minor", trim_whitespace=False)
    reason_category = serializers.ChoiceField(choices=Reason)
    urgency = serializers.ChoiceField(choices=Urgency)
    reply = TextInput(max_length=600, allow_blank=True)


class SuggestionInput(serializers.Serializer):
    order_number = serializers.RegexField(
        r"\A[A-Za-z0-9][A-Za-z0-9-]{0,31}\Z", allow_null=True, trim_whitespace=False
    )
    amount = serializers.RegexField(
        r"\A(0|[1-9][0-9]{0,9})\.[0-9]{2}\Z", allow_null=True, trim_whitespace=False
    )
    reason_category = serializers.ChoiceField(choices=Reason)
    urgency = serializers.ChoiceField(choices=Urgency)
    reply = TextInput(max_length=600)

    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) != set(self.fields):
            raise serializers.ValidationError("Unexpected suggestion schema.")
        if any(value is not None and not isinstance(value, str) for value in data.values()):
            raise serializers.ValidationError("Unexpected suggestion field type.")
        if data["amount"] == "0.00":
            raise serializers.ValidationError("A suggested amount must be positive.")
        return super().to_internal_value(data)


class OrderOutput(serializers.ModelSerializer):
    paid = serializers.SerializerMethodField()
    available = serializers.SerializerMethodField()
    currency = serializers.ReadOnlyField(default="EGP")

    class Meta:
        model = Order
        fields = ["number", "paid", "available", "currency"]

    def get_paid(self, order):
        return format_amount(order.paid_minor)

    def get_available(self, order):
        return format_amount(order.remaining_minor())


class QueueOutput(serializers.ModelSerializer):
    preview = serializers.SerializerMethodField()
    order_number = serializers.CharField(source="order.number", default=None)
    amount = serializers.SerializerMethodField()
    payment_state = serializers.CharField(source="payment.state", default=None)
    approval_count = serializers.IntegerField()
    approvals_required = serializers.IntegerField()

    class Meta:
        model = RefundRequest
        fields = [
            "id",
            "status",
            "triage_state",
            "preview",
            "order_number",
            "amount",
            "created_at",
            "payment_state",
            "approval_count",
            "approvals_required",
        ]

    def get_preview(self, refund):
        return refund.message[:160]

    def get_amount(self, refund):
        return format_amount(refund.amount_minor)


class ApprovalOutput(serializers.ModelSerializer):
    agent = serializers.CharField(source="agent.username")
    name = serializers.CharField(source="agent.get_short_name")

    class Meta:
        model = Approval
        fields = ["agent", "name", "created_at"]


class PaymentOutput(serializers.ModelSerializer):
    idempotency_key = serializers.UUIDField(source="key")

    class Meta:
        model = Payment
        fields = ["state", "attempts", "provider_reference", "idempotency_key"]


class RefundOutput(QueueOutput):
    approval_count = serializers.SerializerMethodField()
    approvals = ApprovalOutput(many=True)
    rejected_by = serializers.CharField(source="rejected_by.username", default=None)
    payment = PaymentOutput(allow_null=True)

    class Meta(QueueOutput.Meta):
        fields = QueueOutput.Meta.fields + [
            "message",
            "suggestion",
            "review_revision",
            "reason_category",
            "urgency",
            "reply",
            "approvals",
            "rejected_by",
            "payment",
            "updated_at",
        ]

    def get_approval_count(self, refund):
        return len(refund.approvals.all())
