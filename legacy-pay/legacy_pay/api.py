import os
import random
from contextlib import asynccontextmanager
from secrets import compare_digest
from time import sleep
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .ledger import Ledger


class RefundInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    order_number: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,31}$")]
    amount_minor: Annotated[int, Field(gt=0, le=999_999_999_999)]
    currency: Literal["EGP"]


def receipt_for(request, receipt):
    if any(receipt[key] != value for key, value in request.model_dump().items()):
        raise HTTPException(
            status_code=409, detail="Idempotency key already used for a different refund"
        )
    return receipt


def create_app(ledger_path, mode, drop_seconds, token):
    if mode not in {"random", "paid", "timeout_after_commit", "unavailable", "declined"}:
        raise ValueError("Unknown LEGACY_MODE")
    ledger = Ledger(ledger_path)

    @asynccontextmanager
    async def lifespan(app):
        ledger.initialize()
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/refunds")
    def create_refund(
        request: RefundInput,
        idempotency_key: Annotated[UUID, Header()],
        x_service_token: str = Header(""),
    ):
        if token and not compare_digest(x_service_token.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Invalid service token")

        sleep(random.uniform(1, 4))
        key = str(idempotency_key)
        previous = ledger.find(key)
        if previous is not None:
            return receipt_for(request, previous)

        roll = random.random() if mode == "random" else 1
        if mode == "unavailable" or roll < 0.20:
            raise HTTPException(status_code=503, detail="Payment service temporarily unavailable")

        status = "declined" if mode == "declined" else "paid"
        receipt, created = ledger.record(key, request, status)
        if created and (mode == "timeout_after_commit" or roll < 0.35):
            # The receipt is durable before the original caller's deadline expires.
            sleep(drop_seconds)
            raise HTTPException(status_code=504, detail="Response deadline exceeded")
        return receipt_for(request, receipt)

    return app


app = create_app(
    os.getenv("LEGACY_LEDGER_PATH", "legacy.sqlite3"),
    os.getenv("LEGACY_MODE", "random"),
    float(os.getenv("LEGACY_DROP_SECONDS", "8")),
    os.getenv("PAYMENT_TOKEN", ""),
)
