"""Exercise concurrent approvals and a committed-but-unacknowledged payment through Compose."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from threading import Barrier
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


class Agent:
    def __init__(self, base_url, username):
        self.base_url = base_url
        self.cookies = CookieJar()
        self.client = build_opener(HTTPCookieProcessor(self.cookies))
        self.send("/api/session/")
        self.send("/api/session/", "POST", {"demo_agent": username})

    def send(self, path, method="GET", body=None, expected=200):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            csrf = next(cookie.value for cookie in self.cookies if cookie.name == "csrftoken")
            headers.update(
                {"Content-Type": "application/json", "Origin": self.base_url, "X-CSRFToken": csrf}
            )
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            response = self.client.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            result = json.loads(response.read())
            if response.status != expected:
                raise AssertionError(f"{method} {path} returned {response.status}: {result}")
            return result


def paid_rows(order):
    query = """
import json, os, sqlite3, sys
db = sqlite3.connect(os.environ['LEGACY_LEDGER_PATH'])
print(json.dumps(db.execute('SELECT idempotency_key, amount_minor, reference FROM refunds '
                            'WHERE order_number = ? AND status = ?', (sys.argv[1], 'paid')).fetchall()))
"""
    rows = subprocess.check_output(
        ["docker", "compose", "exec", "-T", "legacy-pay", "python", "-c", query, order], text=True
    )
    return {tuple(row) for row in json.loads(rows)}


def wait_for_payment(agent, path):
    deadline = monotonic() + 30
    while monotonic() < deadline:
        case = agent.send(path)
        if case["status"] == "paid":
            return case
        sleep(0.3)
    raise AssertionError(f"Refund did not become paid: {case}")


def main():
    base_url = f"http://127.0.0.1:{os.getenv('REFUND_DESK_PORT', '8080')}"
    amina, amina_second_tab, omar = (Agent(base_url, name) for name in ("amina", "amina", "omar"))
    order = "1046"
    before = paid_rows(order)
    refund = amina.send(
        "/api/refunds/", "POST", {"message": "Charged twice on order #1046. Refund 1.17 EGP?"}, 201
    )
    path = f"/api/refunds/{refund['id']}/"
    reviewed = amina.send(
        path + "review/",
        "PATCH",
        {
            "revision": 0,
            "order": order,
            "amount": "1.17",
            "reason_category": "duplicate_charge",
            "urgency": "normal",
            "reply": "Thanks for contacting us.",
        },
    )
    barrier = Barrier(3, timeout=10)

    def approve(agent):
        barrier.wait()
        return agent.send(path + "approve/", "POST", {"revision": reviewed["review_revision"]})

    with ThreadPoolExecutor(max_workers=3) as pool:
        decisions = list(pool.map(approve, (amina, amina_second_tab, omar)))

    case = wait_for_payment(amina, path)
    payment = case["payment"]
    key = payment["idempotency_key"]
    assert all(item["payment"]["idempotency_key"] == key for item in decisions), decisions
    assert len(case["approvals"]) == 1, case
    assert payment["attempts"] == 2, "Run this test with LEGACY_MODE=timeout_after_commit"
    assert paid_rows(order) - before == {(key, 117, payment["provider_reference"])}, payment
    print(f"Three concurrent approvals, two attempts, one 1.17 EGP debit ({key}).")


if __name__ == "__main__":
    main()
