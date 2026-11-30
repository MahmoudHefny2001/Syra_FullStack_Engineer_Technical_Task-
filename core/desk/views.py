import json

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db.models import Count, Prefetch
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import reviews
from .demo import DEMO_AGENTS
from .models import Approval, Order, RefundRequest
from .serializers import (
    DecisionInput,
    IntakeInput,
    OrderOutput,
    QueueOutput,
    RefundOutput,
    ReviewInput,
)


def health(request):
    return JsonResponse({"status": "ok"})


def agent_data(user):
    return {"username": user.get_username(), "name": user.get_short_name() or user.get_username()}


@never_cache
@ensure_csrf_cookie
@require_http_methods(["GET", "POST", "DELETE"])
def session(request):
    if request.method == "GET":
        user = request.user
        return JsonResponse(
            {
                "agent": agent_data(user) if user.is_authenticated and user.is_staff else None,
                "demo_agents": [
                    {"username": username, "name": name} for username, name in DEMO_AGENTS.items()
                ]
                if settings.DEMO_MODE
                else [],
            }
        )
    if request.method == "DELETE":
        logout(request)
        return HttpResponse(status=204)

    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse({"detail": "Expected a JSON object."}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"detail": "Expected a JSON object."}, status=400)

    demo_agent = body.get("demo_agent")
    user = None
    if settings.DEMO_MODE and isinstance(demo_agent, str) and demo_agent in DEMO_AGENTS:
        user = (
            get_user_model()
            .objects.filter(username=demo_agent, is_staff=True, is_active=True)
            .first()
        )
    elif isinstance(body.get("username"), str) and isinstance(body.get("password"), str):
        user = authenticate(request, username=body["username"], password=body["password"])
    if user is None or not user.is_staff:
        return JsonResponse({"detail": "Sign-in failed."}, status=401)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return JsonResponse({"agent": agent_data(user)})


@api_view(["GET"])
def orders(request):
    return Response(OrderOutput(Order.objects.order_by("number"), many=True).data)


@api_view(["GET"])
def order_detail(request, number):
    return Response(OrderOutput(get_object_or_404(Order, number=number)).data)


def refund_detail_data(refund_id):
    queryset = RefundRequest.objects.select_related(
        "order", "payment", "rejected_by"
    ).prefetch_related(Prefetch("approvals", Approval.objects.select_related("agent")))
    return RefundOutput(get_object_or_404(queryset, pk=refund_id)).data


@api_view(["GET", "POST"])
def refunds(request):
    if request.method == "POST":
        serializer = IntakeInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        refund = RefundRequest.objects.create(**serializer.validated_data)
        return Response(refund_detail_data(refund.pk), status=201)

    queryset = (
        RefundRequest.objects.select_related("order", "payment")
        .annotate(approval_count=Count("approvals"))
        .order_by("-created_at", "-pk")
    )
    return Response(QueueOutput(queryset, many=True).data)


@api_view(["GET"])
def refund_detail(request, refund_id):
    return Response(refund_detail_data(refund_id))


@api_view(["PATCH"])
def review(request, refund_id):
    serializer = ReviewInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data.copy()
    revision = data.pop("revision")
    return apply_decision(refund_id, reviews.save_review, revision, data)


@api_view(["POST"])
def approve(request, refund_id):
    serializer = DecisionInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    return apply_decision(
        refund_id, reviews.approve, request.user, serializer.validated_data["revision"]
    )


@api_view(["POST"])
def reject(request, refund_id):
    serializer = DecisionInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    return apply_decision(
        refund_id, reviews.reject, request.user, serializer.validated_data["revision"]
    )


def apply_decision(refund_id, action, *args):
    try:
        action(refund_id, *args)
    except RefundRequest.DoesNotExist:
        return Response({"detail": "Refund request not found."}, status=404)
    except reviews.ReviewConflict as error:
        return Response({"detail": str(error)}, status=409)
    return Response(refund_detail_data(refund_id))
