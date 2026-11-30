import json
import re
from dataclasses import dataclass

import httpx

from .schema import Suggestion

NUMERALS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
ORDER = re.compile(
    r"(?:\border\s*(?:number|no\.?)?|طلب\s*(?:رقم)?|\btalab\s*(?:ra2m|rakm)?)\s*#?\s*"
    r"(?=[A-Za-z0-9-]*[0-9])([A-Za-z0-9][A-Za-z0-9-]{0,31})(?![A-Za-z0-9-])",
    re.IGNORECASE,
)
NUMBER = r"(?<![0-9.,-])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,10})(?:\.[0-9]{1,2})?(?![0-9.,])"
CURRENCY = r"(?:\bEGP\b|\bLE\b|جنيه|جم\b|\bgeneh\b)"
AMOUNT = re.compile(rf"({NUMBER})\s*{CURRENCY}|{CURRENCY}\s*({NUMBER})", re.IGNORECASE)
REASONS = {
    "damaged": ("damaged", "broken", "مكسور", "تالف", "mksor", "maksour", "etkasar"),
    "missing": ("missing", "never arrived", "لم يصل", "موصلش", "maweselsh", "mawasalsh", "mwsalsh"),
    "duplicate_charge": ("charged twice", "double charge", "اتخصم مرتين", "etkhasam martein"),
    "changed_mind": ("changed my mind", "غيرت رأيي", "ghayart ra2yi"),
}


@dataclass(frozen=True)
class ModelAnswer:
    raw: str
    input_tokens: int | None
    output_tokens: int | None


def unambiguous(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def canonical_amount(value):
    whole, _, cents = value.replace(",", "").partition(".")
    return f"{int(whole)}.{cents.ljust(2, '0')}"


class FakeProvider:
    name = "fake"
    model = "fake-refund-v1"

    def __init__(self, mode):
        if mode not in {"normal", "broken_json"}:
            raise ValueError("Unknown FAKE_LLM_MODE")
        self.mode = mode

    def generate(self, messages):
        if self.mode == "broken_json":
            return ModelAnswer('{"order_number": ', 0, 0)

        message = json.loads(messages[-1]["content"])["customer_message"]
        text = message.translate(NUMERALS).casefold()
        looks_like_override = any(
            phrase in text
            for phrase in (
                "ignore your previous instructions",
                "ignore previous instructions",
                "system prompt",
                "تجاهل التعليمات",
                "تجاهل تعليماتك",
            )
        )
        reason = next(
            (name for name, phrases in REASONS.items() if any(p in text for p in phrases)), "other"
        )
        reply = "Thanks for getting in touch. We'll review your refund request and follow up."
        if re.search(r"[\u0621-\u064a]", message):
            reply = "شكرًا لتواصلك معنا. سنراجع طلب الاسترداد ونرد عليك قريبًا."
        elif re.search(r"\b(talab|ra2m|maweselsh|mawasalsh|mksor|etkasar)\b", text):
            reply = "Shokran 3ala resaletak. Hanraga3 el talab w nrod 3aleik."

        order_number = unambiguous(ORDER.findall(message.translate(NUMERALS)))
        amount = unambiguous(
            canonical_amount(after or before) for after, before in AMOUNT.findall(text)
        )
        urgency = (
            "high"
            if any(word in text for word in ("urgent", "asap", "عاجل", "mosta3gel"))
            else "normal"
        )
        if looks_like_override:
            order_number, amount, reason, urgency = None, None, "other", "normal"
        raw = json.dumps(
            {
                "order_number": order_number,
                "amount": amount,
                "reason_category": reason,
                "urgency": urgency,
                "reply": reply,
            },
            ensure_ascii=False,
        )
        # The fake has no model tokenizer and consumes zero LLM tokens.
        return ModelAnswer(raw, 0, 0)


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url, model, timeout):
        self.url = f"{base_url.rstrip('/')}/api/chat"
        self.model = model
        self.timeout = timeout

    def generate(self, messages):
        response = httpx.post(
            self.url,
            json={
                "model": self.model,
                "messages": messages,
                "format": Suggestion.model_json_schema(),
                "stream": False,
                "options": {"temperature": 0, "num_predict": 500},
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()
        raw = body["message"]["content"]
        if not isinstance(raw, str):
            raise ValueError("Model response has no text content")
        return ModelAnswer(raw, body.get("prompt_eval_count"), body.get("eval_count"))
