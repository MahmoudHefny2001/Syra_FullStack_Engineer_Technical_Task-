import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Suggestion(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    order_number: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,31}$")] | None
    amount: Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,9})\.[0-9]{2}$")] | None
    reason_category: Literal["damaged", "missing", "duplicate_charge", "changed_mind", "other"]
    urgency: Literal["low", "normal", "high"]
    reply: Annotated[str, Field(min_length=1, max_length=600)]

    @field_validator("amount")
    @classmethod
    def positive_amount(cls, value):
        if value == "0.00":
            raise ValueError("amount must be positive")
        return value

    @field_validator("reply")
    @classmethod
    def reply_text(cls, value):
        if not value.strip() or any(
            char == "\x00" or 0xD800 <= ord(char) <= 0xDFFF for char in value
        ):
            raise ValueError("reply must be readable text")
        return value


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("duplicate JSON field")
        fields[key] = value
    return fields


def validate_answer(raw):
    return Suggestion.model_validate(json.loads(raw, object_pairs_hook=unique_fields))
