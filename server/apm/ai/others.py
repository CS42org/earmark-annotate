"""OpenAI, Gemini, and Ollama on this computer. Each one uses its own documented web address."""
import base64
import math
import os

from . import prices
from .. import config
from .base import Answer, Picture, Sound, Trouble, call, fit


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


class OpenAI:
    NAME, FIRST, FRAME = "OpenAI", "gpt-6.3-astra", "pixels"
    URL = os.environ.get("APM_OPENAI_URL", "https://api.openai.com")
    HEARS = ("gpt-6.3-astra",)

    @classmethod
    def models(cls, key: str, url: str = "") -> list[dict]:
        got = call(cls.NAME, "GET", cls.URL + "/v1/models", {"Authorization": f"Bearer {key}"}, timeout=30)
        have = {m.get("id") for m in got.get("data", [])}
        return [{"id": m, "name": m, "sees": True, "hears": m in cls.HEARS} for m in prices.OPENAI if m in have]

    @staticmethod
    def size(model: str, w: int, h: int) -> tuple[int, int]:
        return fit(w, h, 32, 2048, 2500)

    @classmethod
    def tokens(cls, model: str, w: int, h: int) -> int:
        a, b = cls.size(model, w, h)
        return math.ceil(math.ceil(a / 32) * math.ceil(b / 32) * 1.2)

    @classmethod
    def ask(cls, key: str, url: str, model: dict, system: str, parts: list, schema: dict) -> Answer:
        content = []
        for p in parts:
            if isinstance(p, Picture):
                content.append({"type": "input_image", "image_url": "data:image/jpeg;base64," + _b64(p.jpeg), "detail": "high"})
            elif isinstance(p, Sound):
                content.append({"type": "input_audio", "audio_url": "data:audio/wav;base64," + _b64(p.wav)})
            else:
                content.append({"type": "input_text", "text": p})
        r = call(cls.NAME, "POST", cls.URL + "/v1/responses", {"Authorization": f"Bearer {key}"}, {
            "model": model["id"], "instructions": system, "input": [{"role": "user", "content": content}], "max_output_tokens": 25_000, "store": False,
            "text": {"format": {"type": "json_schema", "name": "labels", "schema": schema, "strict": True}}})
        if r.get("status") == "incomplete":
            raise Trouble("OpenAI did not finish its answer.")
        said = [c for o in r.get("output", []) if o.get("type") == "message" for c in o.get("content", [])]
        if any(c.get("type") == "refusal" for c in said):
            raise Trouble("OpenAI chose not to answer about this file.")
        use = r.get("usage") or {}
        return Answer("".join(c.get("text", "") for c in said if c.get("type") == "output_text"), use.get("input_tokens", 0), use.get("output_tokens", 0))


class Gemini:
    NAME, FIRST, FRAME = "Gemini", "gemini-helium", "gemini"  # box_2d: top, left, bottom, right, from 0 to 1000
    URL = os.environ.get("APM_GEMINI_URL", "https://generativelanguage.googleapis.com")
    NOT = ("tts", "image", "live", "embedding", "transcri", "translate", "robotics", "computer")

    @classmethod
    def models(cls, key: str, url: str = "") -> list[dict]:
        got = call(cls.NAME, "GET", cls.URL + "/v1beta/models?pageSize=200", {"x-goog-api-key": key}, timeout=30)
        out = []
        for m in got.get("models", []):
            i = str(m.get("name", "")).removeprefix("models/")
            if i.startswith("gemini-") and "generateContent" in m.get("supportedGenerationMethods", []) and not any(n in i for n in cls.NOT):
                out.append({"id": i, "name": m.get("displayName") or i, "sees": True, "hears": True})
        return out

    @staticmethod
    def size(model: str, w: int, h: int) -> tuple[int, int]:
        return fit(w, h, 1, 1536, 1536 * 1536)

    @classmethod
    def tokens(cls, model: str, w: int, h: int) -> int:
        a, b = cls.size(model, w, h)
        if max(a, b) <= 384:
            return 258
        unit = max(1, math.floor(min(a, b) / 1.5))
        return math.ceil(a / unit) * math.ceil(b / unit) * 258

    @classmethod
    def ask(cls, key: str, url: str, model: dict, system: str, parts: list, schema: dict) -> Answer:
        content = [{"type": "text", "text": system}]
        for p in parts:
            if isinstance(p, Picture):
                content.append({"type": "image", "data": _b64(p.jpeg), "mime_type": "image/jpeg"})
            elif isinstance(p, Sound):
                content.append({"type": "audio", "data": _b64(p.wav), "mime_type": "audio/wav"})
            else:
                content.append({"type": "text", "text": p})
        r = call(cls.NAME, "POST", cls.URL + "/v1beta/interactions", {"x-goog-api-key": key, "Api-Revision": "2026-05-20"}, {
            "model": model["id"], "input": content, "store": False, "response_format": {"type": "text", "mime_type": "application/json", "schema": schema}})
        if r.get("status") != "completed":
            raise Trouble("Gemini did not finish its answer.")
        text = "".join(c.get("text", "") for s in r.get("steps", []) if s.get("type") == "model_output" for c in s.get("content", []) if c.get("type") == "text")
        use = r.get("usage") or {}
        i = use.get("total_input_tokens", 0)
        return Answer(text, i, max(use.get("total_tokens", 0) - i, use.get("total_output_tokens", 0)))


class Local:
    NAME, FIRST, FRAME = f"The model on {config.HERE}", "", "thousand"

    @classmethod
    def models(cls, key: str, url: str) -> list[dict]:
        try:
            names = [m["name"] for m in call("Ollama", "GET", url + "/api/tags", timeout=10, tries=1).get("models", [])]
        except Trouble:
            raise Trouble("Ollama is not answering at this address. Start Ollama, then try again.", True) from None
        out = []
        for n in names:
            can = call("Ollama", "POST", url + "/api/show", body={"model": n}, timeout=20, tries=1).get("capabilities") or []
            if "completion" in can:
                out.append({"id": n, "name": n, "sees": "vision" in can, "hears": False, "thinks": "thinking" in can})
        return sorted(out, key=lambda m: not m["sees"])

    @staticmethod
    def size(model: str, w: int, h: int) -> tuple[int, int]:
        return fit(w, h, 1, 1280, 1280 * 1280)

    @classmethod
    def tokens(cls, model: str, w: int, h: int) -> int:
        return 0

    @classmethod
    def ask(cls, key: str, url: str, model: dict, system: str, parts: list, schema: dict) -> Answer:
        r = call(cls.NAME, "POST", url + "/api/chat", body={
            "model": model["id"], "stream": False, "format": schema, "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 4000},
            **({"think": False} if model.get("thinks") else {}),
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": "\n".join(p for p in parts if isinstance(p, str)), "images": [_b64(p.jpeg) for p in parts if isinstance(p, Picture)]}]}, timeout=600, tries=1)
        if r.get("done_reason") == "length":
            raise Trouble(f"{cls.NAME} did not finish its answer.")
        return Answer((r.get("message") or {}).get("content", ""), r.get("prompt_eval_count", 0), r.get("eval_count", 0))
