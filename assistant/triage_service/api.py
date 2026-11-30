import os
from datetime import UTC, datetime
from secrets import compare_digest
from time import perf_counter_ns
from typing import Annotated

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from .prompt import PROMPT_VERSION, make_messages
from .providers import FakeProvider, OllamaProvider
from .schema import Suggestion, validate_answer


class Intake(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    request_id: Annotated[str, Field(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]
    message: Annotated[str, Field(min_length=1, max_length=4000)]


def create_app(provider, audit, token=""):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/triage", response_model=Suggestion)
    def triage(intake: Intake, x_service_token: str = Header("")):
        if token and not compare_digest(x_service_token.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Invalid service token")

        messages = make_messages(intake.message)
        started_at = datetime.now(UTC)
        start = perf_counter_ns()
        answer = None
        suggestion = None
        outcome = "provider_error"
        try:
            answer = provider.generate(messages)
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            pass
        latency_ms = (perf_counter_ns() - start) // 1_000_000

        if answer is not None:
            try:
                suggestion = validate_answer(answer.raw)
                outcome = "valid"
            except ValueError:
                outcome = "invalid_json_or_schema"

        input_tokens = answer.input_tokens if answer is not None else None
        output_tokens = answer.output_tokens if answer is not None else None
        total_tokens = (
            input_tokens + output_tokens
            if type(input_tokens) is int and type(output_tokens) is int
            else None
        )
        try:
            audit.insert_one(
                {
                    "request_id": intake.request_id,
                    "created_at": started_at,
                    "prompt_version": PROMPT_VERSION,
                    "prompt_messages": messages,
                    "provider": provider.name,
                    "model": provider.model,
                    "raw_output": answer.raw if answer is not None else None,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                    "latency_ms": latency_ms,
                    "outcome": outcome,
                }
            )
        except PyMongoError as error:
            raise HTTPException(
                status_code=503, detail="Triage audit storage is unavailable"
            ) from error

        if suggestion is None:
            raise HTTPException(status_code=502, detail="The provider produced no valid suggestion")
        return suggestion

    return app


def configured_provider():
    provider = os.getenv("LLM_PROVIDER", "fake")
    if provider == "fake":
        return FakeProvider(os.getenv("FAKE_LLM_MODE", "normal"))
    if provider == "ollama":
        return OllamaProvider(
            os.getenv("LLM_BASE_URL", "http://host.docker.internal:11434"),
            os.getenv("LLM_MODEL", "qwen2.5:7b"),
            float(os.getenv("LLM_TIMEOUT_SECONDS", "45")),
        )
    raise ValueError("Unknown LLM_PROVIDER")


mongo = MongoClient(
    os.getenv("MONGO_URL", "mongodb://mongo:27017"),
    connect=False,
    timeoutMS=1500,
    serverSelectionTimeoutMS=1200,
)
app = create_app(
    configured_provider(), mongo.refund_desk.attempts, os.getenv("ASSISTANT_TOKEN", "")
)
