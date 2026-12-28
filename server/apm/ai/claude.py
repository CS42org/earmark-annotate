"""Claude, through Anthropic's own library."""
import base64
import math
import os

import anthropic

from .base import Answer, Picture, Sound, Trouble, explain, fit

NAME = "Claude"
FIRST = "claude-opus-5-6"
FRAME = "pixels"  # Claude gives positions in pixels of the picture it was sent
URL = os.environ.get("APM_CLAUDE_URL", "https://api.anthropic.com")
OLDER = ("-4-6", "-4-5", "-4-1", "claude-3")  # these look at pictures in less detail


def _client(key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=key, base_url=URL, timeout=300, max_retries=2)


def _trouble(e: anthropic.APIError) -> Trouble:
    if isinstance(e, anthropic.APITimeoutError):
        return Trouble("Claude took too long to answer.")
    if isinstance(e, anthropic.APIConnectionError):
        return Trouble("Claude could not be reached.", True)
    if isinstance(e, anthropic.APIStatusError):
        inner = e.body.get("error") if isinstance(e.body, dict) else None
        return explain(NAME, e.status_code, str(inner.get("message", ""))[:300] if isinstance(inner, dict) else "")
    return Trouble("Claude gave an answer the app could not read.")


def models(key: str, url: str = "") -> list[dict]:
    try:
        with _client(key) as c:
            can = [(m, m.capabilities) for m in c.models.list() if m.lifecycle != "retired"]
        return [{"id": m.id, "name": m.display_name, "sees": True, "hears": False, "effort": k.effort.supported} for m, k in can if k and k.image_input.supported and k.structured_outputs.supported]
    except anthropic.APIError as e:
        raise _trouble(e) from None


def size(model: str, w: int, h: int) -> tuple[int, int]:
    return fit(w, h, 28, 1568, 1568) if any(o in model for o in OLDER) else fit(w, h, 28, 2576, 4784)


def tokens(model: str, w: int, h: int) -> int:
    a, b = size(model, w, h)
    return math.ceil(a / 28) * math.ceil(b / 28)


def ask(key: str, url: str, model: dict, system: str, parts: list, schema: dict) -> Answer:
    content = []
    for p in parts:
        if isinstance(p, Sound):
            raise Trouble("Claude cannot listen to recordings.", True)
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(p.jpeg).decode()}} if isinstance(p, Picture) else {"type": "text", "text": p})
    config: dict = {"format": {"type": "json_schema", "schema": schema}}
    if model.get("effort"):
        config["effort"] = "medium"
    try:
        # If a safety check stops the chosen model, "fallbacks" lets Anthropic answer with another Claude model.
        with _client(key) as c:
            r = c.beta.messages.create(model=model["id"], max_tokens=16_000, system=system, messages=[{"role": "user", "content": content}],
                                       output_config=config, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    except anthropic.APIError as e:
        raise _trouble(e) from None
    if r.stop_reason == "refusal":
        raise Trouble("Claude chose not to answer about this file.")
    if r.stop_reason != "end_turn":
        raise Trouble("Claude did not finish its answer.")
    text = next((b.text for b in reversed(r.content) if b.type == "text"), "")
    return Answer(text, r.usage.input_tokens, r.usage.output_tokens)
