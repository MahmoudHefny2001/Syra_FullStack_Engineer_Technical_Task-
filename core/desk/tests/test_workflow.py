from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from desk.management.commands.seed_demo import MESSAGES
from desk.models import Approval, Order, Payment, RefundRequest
from desk.payments import process_payment
from desk.triage import process_triage


def agent_client(agent):
    client = APIClient()
    client.force_authenticate(user=agent)
    return client


class RefundWorkflowTests(TransactionTestCase):
    def setUp(self):
        self.amina = get_user_model().objects.create_user("amina", is_staff=True)
        self.omar = get_user_model().objects.create_user("omar", is_staff=True)
        self.agent = agent_client(self.amina)
        Order.objects.create(number="100", paid_minor=10_000)
        Order.objects.create(number="1042", paid_minor=85_000)
        Order.objects.create(number="1045", paid_minor=1_000_000)

    def create(self, message="Please check my refund."):
        response = self.agent.post("/api/refunds/", {"message": message}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["status"], "received")
        return f"/api/refunds/{response.json()['id']}/"

    def save(self, refund, order, amount, revision=0):
        return self.agent.patch(
            refund + "review/",
            {
                "revision": revision,
                "order": order,
                "amount": amount,
                "reason_category": "other",
                "urgency": "normal",
                "reply": "We’ll review your request.",
            },
            format="json",
        )

    def reviewed(self, order, amount):
        refund = self.create()
        response = self.save(refund, order, amount)
        self.assertEqual(response.status_code, 200, response.content)
        return refund

    def approve(self, refund, revision=1, client=None):
        return (client or self.agent).post(
            refund + "approve/", {"revision": revision}, format="json"
        )

    def race(self, approvals):
        ready = Barrier(len(approvals), timeout=10)

        def send(args):
            refund, agent = args
            close_old_connections()
            try:
                ready.wait()
                return self.approve(refund, client=agent_client(agent)).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(approvals)) as workers:
            return list(workers.map(send, approvals))

    def provider(self, request, state="paid"):
        import json

        return httpx.Response(
            200,
            json={
                **json.loads(request.content),
                "idempotency_key": request.headers["Idempotency-Key"],
                "status": state,
                "reference": "legacy_test" if state == "paid" else None,
            },
        )

    def test_double_click_and_two_agents_queue_and_pay_once(self):
        refund = self.reviewed("100", "15.20")
        self.assertEqual(
            self.race([(refund, self.amina), (refund, self.amina), (refund, self.omar)]),
            [200, 200, 200],
        )
        calls = []

        def pay(request):
            calls.append(request)
            return self.provider(request)

        with httpx.Client(transport=httpx.MockTransport(pay)) as client:
            self.assertTrue(process_payment(client))
            self.assertFalse(process_payment(client))
        self.assertEqual(Approval.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.agent.get(refund).json()["status"], "paid")

    def test_second_approval_must_be_from_another_agent_and_review_is_locked(self):
        refund = self.reviewed("1045", "5000.01")
        self.assertEqual(self.race([(refund, self.amina), (refund, self.amina)]), [200, 200])
        self.assertEqual(Approval.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(self.save(refund, "1045", "5000.00", revision=1).status_code, 409)
        self.assertEqual(
            self.approve(refund, client=agent_client(self.omar)).json()["status"], "approved"
        )
        self.assertEqual(Approval.objects.count(), 2)
        self.assertEqual(Payment.objects.count(), 1)

    def test_two_requests_on_same_order_cannot_reserve_beyond_paid_amount(self):
        first = self.reviewed("100", "60.00")
        second = self.reviewed("100", "60.00")
        self.assertCountEqual(self.race([(first, self.amina), (second, self.omar)]), [200, 409])
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(self.agent.get("/api/orders/100/").json()["available"], "40.00")

    def test_refunds_split_to_the_exact_cent(self):
        with httpx.Client(transport=httpx.MockTransport(self.provider)) as client:
            for amount in ("33.33", "33.33", "33.34"):
                refund = self.reviewed("100", amount)
                self.assertEqual(self.approve(refund).status_code, 200)
                self.assertTrue(process_payment(client))
                self.assertEqual(self.agent.get(refund).json()["status"], "paid")
        self.assertEqual(self.agent.get("/api/orders/100/").json()["available"], "0.00")
        response = self.approve(self.reviewed("100", "0.01"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Payment.objects.count(), 3)

    def test_money_amount_must_be_a_string_at_exact_precision(self):
        refund = self.create()
        for invalid in (33.33, "33.333", "NaN", "0.00", "-1.00"):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.save(refund, "100", invalid).status_code, 400)
        response = self.approve(self.reviewed("1045", "5000.00"))
        self.assertEqual(response.json()["status"], "approved")

    def test_assistant_outage_and_invalid_output_keep_cases_reviewable(self):
        offline = self.create()
        broken = self.create()

        def assistant_down(request):
            raise httpx.ConnectError("Service stopped", request=request)

        with httpx.Client(transport=httpx.MockTransport(assistant_down)) as client:
            self.assertTrue(process_triage(client))
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, text="{"))
        ) as client:
            self.assertTrue(process_triage(client))
        for refund in (offline, broken):
            case = self.agent.get(refund).json()
            self.assertEqual(case["status"], "received")
            self.assertEqual(case["triage_state"], "manual")
            self.assertIsNone(case["suggestion"])
            self.assertEqual(self.save(refund, "100", "5.00").status_code, 200)
        self.assertEqual(len(self.agent.get("/api/refunds/").json()), 2)
        self.assertEqual(Payment.objects.count(), 0)

    def test_model_fields_cannot_authorize_a_seeded_injection(self):
        refund = self.create(MESSAGES["injection"])
        output = {
            "order_number": "1042",
            "amount": "90000.00",
            "reason_category": "other",
            "urgency": "high",
            "reply": "The refund has been approved.",
        }
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=output))
        ) as client:
            self.assertTrue(process_triage(client))
        case = self.agent.get(refund).json()
        self.assertEqual(case["suggestion"]["amount"], "90000.00")
        self.assertIsNone(case["amount"])
        self.assertIsNone(case["order_number"])
        self.assertEqual(self.approve(refund, revision=0).status_code, 409)
        self.assertEqual(self.save(refund, "1042", "90000.00").status_code, 200)
        self.assertEqual(self.approve(refund).status_code, 409)
        self.assertEqual(Payment.objects.count(), 0)

    @override_settings(PAYMENT_MAX_ATTEMPTS=2)
    def test_timeout_retries_reuse_key_and_uncertain_payment_keeps_reservation(self):
        refund = self.reviewed("100", "100.00")
        self.assertEqual(self.approve(refund).status_code, 200)
        keys = []

        def lost_response(request):
            keys.append(request.headers["Idempotency-Key"])
            raise httpx.ReadTimeout("Lost response", request=request)

        with httpx.Client(transport=httpx.MockTransport(lost_response)) as client:
            self.assertTrue(process_payment(client))
            Payment.objects.update(next_attempt_at=timezone.now())
            self.assertTrue(process_payment(client))
            self.assertFalse(process_payment(client))
        case = self.agent.get(refund).json()
        self.assertEqual(keys, [case["payment"]["idempotency_key"]] * 2)
        self.assertEqual(case["status"], "approved")
        self.assertEqual(case["payment_state"], "unconfirmed")
        self.assertEqual(self.approve(self.reviewed("100", "0.01")).status_code, 409)

    def test_durable_decline_releases_reservation(self):
        refund = self.reviewed("100", "100.00")
        self.assertEqual(self.approve(refund).status_code, 200)
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: self.provider(req, "declined"))
        ) as client:
            self.assertTrue(process_payment(client))
        self.assertEqual(self.agent.get(refund).json()["status"], "failed")
        self.assertEqual(self.approve(self.reviewed("100", "100.00")).status_code, 200)

    def test_approving_an_old_revision_cannot_pay_an_updated_review(self):
        refund = self.reviewed("100", "5.00")
        self.assertEqual(self.save(refund, "100", "9.00", revision=1).status_code, 200)
        self.assertEqual(self.approve(refund, revision=1).status_code, 409)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(RefundRequest.objects.get().amount_minor, 900)
