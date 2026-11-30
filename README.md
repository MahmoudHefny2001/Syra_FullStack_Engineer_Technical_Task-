# Refund Desk

Support agents review customer refund requests, optionally use an assistant draft, and approve or reject each case. Core pays approved refunds through a simulated legacy provider. The local stack includes sample orders, English, Arabic and mixed-language requests, and two demo agents.

## Run locally

With Docker and Compose v2.20 or newer, run this from the repository root.

```sh
docker compose up --build -d --wait
```

Open [Refund Desk](http://127.0.0.1:8080) and continue as Amina or Omar. Core runs migrations and seeds the database at startup. The default fake assistant is deterministic and requires no API key. All three data stores persist across `docker compose down`. `.env.example` documents the optional settings. Set `REFUND_DESK_PORT` if port 8080 is in use.

Open a case, compare the original message with the assistant suggestion, then fill out the agent review or copy the suggestion and edit it. Save the review and approve it. The queue and detail refresh every two seconds. Use the agent selector for the second approval or use independent browser sessions to sign in as two agents at once.

## Review scenarios

| Scenario | How to reproduce | Expected result |
| --- | --- | --- |
| Duplicate and concurrent approvals | Save a review for the seeded order `1046` case, then submit Approve from two signed-in sessions. The smoke test below sends three concurrent approvals, including two from Amina. | One approval and one payment. For the `6750.00` case on `1045`, Amina and Omar must both approve before the payment is queued. |
| Payment commits and the response times out | Run the smoke test with `LEGACY_MODE=timeout_after_commit`. | Core confirms the payment on its second attempt using the same key. The mock ledger gains exactly one paid row with the matching amount and reference. |
| Assistant unavailable or invalid JSON | Run `docker compose stop assistant` and add a request. For invalid JSON, recreate the assistant with `FAKE_LLM_MODE=broken_json`. | The request appears immediately, stays available for manual review, and shows the fallback when triage finishes. Invalid model output is recorded in MongoDB. |
| Customer tries to override the prompt | Open the seeded message that asks to approve `90,000 EGP` for order `1042`. Try saving `90000.00` as the reviewed amount and approving. | The fake assistant leaves the suggested order and amount blank. Core refuses approval because the order has `850.00` EGP available. |
| Exact partial refunds | On order `100`, create and approve requests for `33.33`, `33.33` and `33.34`. Try approving a fourth for `0.01`. | The first three use exactly `100.00` EGP of capacity. The fourth returns HTTP 409, including while the first three are awaiting payment. |

Run the PostgreSQL tests, assistant tests and full-stack smoke test from the repository root. The smoke test requires a running demo stack, Python 3, and some remaining capacity on order `1046`.

```sh
docker compose exec -T core python manage.py test desk.tests --noinput -v 2
docker compose exec -T assistant python -m unittest discover -s tests -v
LEGACY_MODE=timeout_after_commit docker compose up -d --wait --no-deps --force-recreate legacy-pay
python3 scripts/smoke_test.py
LEGACY_MODE=random docker compose up -d --wait --no-deps --force-recreate legacy-pay
```

In PowerShell, set `$env:LEGACY_MODE = 'timeout_after_commit'` before recreating `legacy-pay` and use `python` for the smoke test. Restore the default mode by clearing that environment variable and recreating the service. To switch the fake assistant to invalid JSON on a POSIX shell, run the first command below, add a request, then run the second command to restore the fake provider.

```sh
FAKE_LLM_MODE=broken_json docker compose up -d --wait --no-deps --force-recreate assistant
FAKE_LLM_MODE=normal docker compose up -d --wait --no-deps --force-recreate assistant
```

GitHub Actions lints Python and React, builds all four application images, checks for missing migrations, and runs the tests against the Compose stack on every push.

## Services and storage

```mermaid
flowchart LR
    Web[React and Nginx] -->|Same-origin REST| Core[Django API and worker]
    Core --> PG[(PostgreSQL)]
    Core -->|Triage only| Assistant[FastAPI assistant]
    Assistant --> Mongo[(MongoDB audit)]
    Core -->|POST /refunds| Legacy[Legacy REST mock]
    Legacy --> Ledger[(SQLite ledger)]
```

**PostgreSQL** holds the authoritative order totals, original messages, reviewed fields, approvals and payment work. Intake commits the request with pending triage. The worker stores a validated advisory suggestion separately from the fields an agent confirms. An outage or invalid response moves triage to manual handling. Review revisions stop an agent from approving an amount or order that changed in another session.

**MongoDB** holds one document per model call with the request ID, exact prompt messages and version, provider and model, raw output, token counts, latency and validation outcome. Documents can retain different prompt versions and provider responses without a migration in the money database. The fake consumes zero LLM tokens. A failed call can have null usage and output. A suggestion is returned only after its audit write succeeds.

**The legacy ledger** holds a durable, unique record per idempotency key. Each successful insert is one simulated debit. The mock delays requests by one to four seconds, returns a transient error for about one in five new calls, and occasionally commits before delaying the response past Core's deadline. A replay returns the saved receipt even after a restart. Reusing a key with different payment details returns HTTP 409.

### Approval and retry rules

Money is stored and sent to the provider as integer minor units. The public API accepts EGP amounts as strings with at most two decimal places and serializes them with exactly two. Approval locks the refund and its order, checks the total of paid and reserved refunds, records the human approval and inserts a unique payment job in the same transaction once all required approvals are present. A first approval above `5000.00` freezes the review and waits for a second agent. The final approval rechecks available funds and reserves the amount.

The worker claims jobs in short transactions and leaves the database transaction before making the HTTP request. A lease allows another worker to reclaim unfinished work after a crash. Every attempt reuses the key stored on the payment job. A matching receipt records `paid`. A matching durable decline records `failed` and releases the reservation. If retries are exhausted without either receipt, the refund stays `approved` with payment state `unconfirmed`. The UI shows **Needs reconciliation** and the amount remains reserved. Operations can look up the key in the provider's ledger or settlement records before resolving the outcome.

### Trust and assistant configuration

The browser uses Django staff sessions and CSRF protection. The local demo chooser signs into two seeded accounts without passwords. Only Nginx publishes a loopback port. Separate Compose networks limit access to PostgreSQL, MongoDB and the payment endpoint. Core sends `ASSISTANT_TOKEN` or `PAYMENT_TOKEN`, and the receiving service verifies its configured token. The keyless demo uses isolated networks with empty tokens and development database authentication.

Set `LLM_PROVIDER=ollama`, `LLM_BASE_URL` and `LLM_MODEL` to use a reachable [Ollama server](https://docs.ollama.com/api/chat). Set `TRIAGE_TIMEOUT_SECONDS` above `LLM_TIMEOUT_SECONDS` to allow time for audit storage after generation. The prompt asks for multilingual extraction with nulls for ambiguous fields and treats the raw customer message as untrusted input. The assistant requests JSON constrained by its schema and validates field types, allowed values and duplicate keys before returning it. Core checks the response shape again and requires a separate human review for any payment.

### REST API

All request and decision endpoints require a staff session. Start with `GET /api/session/` for the CSRF cookie, then POST `{"demo_agent":"amina"}` for a local test session. Send the current `csrftoken` cookie as `X-CSRFToken` on writes, including sign-in.

| Method and path | Input or result |
| --- | --- |
| `GET /api/orders/` or `GET /api/orders/{number}/` | Paid and available EGP amounts |
| `GET /api/refunds/` | Queue and current status |
| `POST /api/refunds/` | `{"message":"..."}` saves a new request |
| `GET /api/refunds/{id}/` | Customer message, assistant suggestion, review, approvals and payment |
| `PATCH /api/refunds/{id}/review/` | `revision`, `order`, `amount`, `reason_category`, `urgency` and `reply` |
| `POST /api/refunds/{id}/approve/` or `POST /api/refunds/{id}/reject/` | `{"revision":0}` with the current `review_revision` from the detail response |

## Running on AWS

Build versioned images in CI and publish them to ECR. Deploy the web and Core API as ECS Fargate services behind a TLS Application Load Balancer. Route `/api/*` to Core on the same public hostname for session and CSRF handling. Run Core's payment and triage worker as a separate private ECS service using the same image and the `run_worker` command. Run the assistant on a private service endpoint with controlled outbound access if it calls an external model. Keep the provider endpoint reachable only by the worker, with TLS and separate service credentials. Set `DEMO_MODE=false`, enforce HTTPS cookies and connect staff sign-in to the company's identity provider.

Use encrypted Multi-AZ RDS PostgreSQL with point-in-time recovery and a private MongoDB Atlas cluster for audit data. Scope database roles by service and restrict network access with security groups. Store Django signing keys, database credentials and service tokens in AWS Secrets Manager and grant each ECS task access to its own secrets. Redeploy tasks when injected secrets rotate. Set audit retention and restrict access to raw messages, which may contain customer data. Alert in CloudWatch on overdue work, repeated triage failures and unconfirmed payments. [ECS Secrets Manager documentation](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/secrets-envvar-secrets-manager.html)

Run migrations in a single ECS task before rolling deployment. Use backward-compatible schema changes so the previous API and worker image can run during rollout and rollback. Roll back to the previous task definition if health checks fail, and preserve payment jobs, keys and reservations across the rollback. Confirm the real provider's idempotency retention and settlement lookup before enabling automated retries. If a provider offers no safe way to replay an uncertain request, send it for reconciliation after the first ambiguous response. [ECS deployment rollback documentation](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html)

## Deferred work

The demo uses short polling, a single worker process that serves both queues, read-only seeded orders and one local provider ledger. With another week, I would add an authenticated order import, workload-specific worker pools, a reconciliation screen with verified settlement receipts, paginated queue filters, and an Arabic, English and Franco evaluation set for the real model.
