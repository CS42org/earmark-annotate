"""A stand-in for Claude, OpenAI, Gemini and Ollama, for tests only.

It checks each request against the services' documented formats, then answers from labels a test gave it with learn().
Nothing here is a real key, and nothing leaves this computer. Run it alone with: python fake_ai.py PORT
"""
import base64
import io
import json
import re
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from PIL import Image

KEYS = {"claude": "test-claude-key-0001", "openai": "test-openai-key-0002", "gemini": "test-gemini-key-0003"}
YES, NO = {"supported": True}, {"supported": False}


class Fake:
    def __init__(self, port: int = 0):
        self.pictures, self.sounds, self.seen, self.problems = [], {}, [], []
        self.fail: list[tuple[int, str]] = []  # answers to give before working again
        self.raw: str | None = None  # an answer to give word for word
        self.stop_reason, self.wait = "end_turn", 0.0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def _go(self, method):
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                status, out = outer.answer(method, self.path, {k.lower(): v for k, v in self.headers.items()}, body)
                b = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._go("GET")

            def do_POST(self):
                self._go("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # ---- what the pretend model knows
    @staticmethod
    def _small(im: Image.Image) -> np.ndarray:
        return np.asarray(im.convert("RGB").resize((24, 24), Image.Resampling.BOX), np.float32)

    def learn(self, picture: bytes, objects: list[dict]) -> None:
        """objects: [{label, x, y, w, h}] in the picture's own pixels."""
        im = Image.open(io.BytesIO(picture))
        self.pictures.append((self._small(im), im.size, objects))

    def hear(self, seconds: float, parts: list[dict]) -> None:
        self.sounds[round(seconds, 1)] = parts

    # ---- the four services
    def need(self, ok: bool, what: str) -> None:
        if not ok:
            self.problems.append(what)

    def strict(self, s: dict) -> None:
        """Every object must list all its fields and allow no others."""
        if s.get("type") == "object":
            self.need(s.get("additionalProperties") is False and s.get("required") == list(s["properties"]), "schema: an object is not strict")
            for x in s["properties"].values():
                self.strict(x)
        if s.get("type") == "array":
            self.strict(s["items"])
        self.need(not {"nullable", "minimum", "maximum", "maxItems", "minLength", "maxLength"} & set(s), "schema: a word that is not allowed")

    def answer(self, method: str, path: str, h: dict, body: dict | None):
        if path == "/learn":
            if body.get("picture"):
                self.learn(base64.b64decode(body["picture"]), body["objects"])
            if body.get("seconds"):
                self.hear(body["seconds"], body["parts"])
            self.wait = body.get("wait", self.wait)
            return 200, {}
        if path == "/seen":
            return 200, {"n": len(self.seen), "problems": self.problems}
        service, path = path[1:].split("/", 1) if not path.startswith("/api/") else ("local", path[1:])  # Ollama is at the top of its own address
        bearer = (h.get("authorization") or "").removeprefix("Bearer ")
        key = {"claude": h.get("x-api-key") or bearer, "openai": bearer, "gemini": h.get("x-goog-api-key")}.get(service)
        if service in KEYS and key != KEYS[service]:
            return 401, {"error": {"type": "authentication_error", "message": "invalid key"}}
        if self.fail:
            status, words = self.fail.pop(0)
            return status, {"error": {"type": "error", "message": words}}
        if method == "GET" or path == "api/show":
            return self.models(service, path, body)
        time.sleep(self.wait)
        self.seen.append((service, body))
        return getattr(self, service)(path, h, body)

    def models(self, service, path, body):
        if service == "claude":
            caps = lambda e: {"image_input": YES, "structured_outputs": YES, "effort": {**(YES if e else NO), "low": YES, "medium": YES, "high": YES, "max": YES}}  # noqa: E731
            rows = [("claude-opus-4-1", "Claude Opus 4.1", False), ("claude-opus-5-6", "Claude Opus 5.6", True), ("claude-sonnet-5-6", "Claude Sonnet 5.6", True), ("claude-haiku-4-5", "Claude Haiku 4.5", False)]
            return 200, {"data": [{"type": "model", "id": i, "display_name": n, "created_at": "2026-10-01T00:00:00Z", "lifecycle": "retired" if i == "claude-opus-4-1" else "active", "max_input_tokens": 1000000, "max_tokens": 128000, "capabilities": caps(e)} for i, n, e in rows], "has_more": False, "first_id": rows[0][0], "last_id": rows[-1][0]}
        if service == "openai":
            return 200, {"object": "list", "data": [{"id": i, "object": "model"} for i in ("gpt-6.3-astra", "gpt-5.6-terra", "text-embedding-3-large", "sora-2")]}
        if service == "gemini":
            return 200, {"models": [{"name": f"models/{i}", "displayName": n, "supportedGenerationMethods": m} for i, n, m in (("gemini-helium", "Gemini Helium", ["generateContent"]), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", ["generateContent"]), ("gemini-3.1-flash-tts", "TTS", ["generateContent"]), ("gemini-embedding-2", "Embedding", ["embedContent"]))]}
        if path == "api/tags":
            return 200, {"models": [{"name": "words-only:7b"}, {"name": "looker:9b"}]}
        return 200, {"capabilities": ["completion", "vision", "thinking"] if body["model"] == "looker:9b" else ["completion"]}

    def claude(self, path, h, b):
        self.need(path.startswith("v1/messages"), "claude: path")
        self.need("server-side-fallback-2026-07-01" in h.get("anthropic-beta", "") and b.get("fallbacks") == "default", "claude: fallbacks")
        self.need(not {"temperature", "top_p", "top_k", "thinking", "tool_choice"} & set(b), "claude: a setting that current models refuse")
        self.need(("effort" in b["output_config"]) == (b["model"] != "claude-haiku-4-5"), "claude: effort")
        fmt, content = b["output_config"]["format"], b["messages"][0]["content"]
        self.need(fmt["type"] == "json_schema" and len(b["messages"]) == 1 and b["max_tokens"] >= 1024, "claude: format")
        self.strict(fmt["schema"])
        pics = [c["source"] for c in content if c["type"] == "image"]
        self.need(all(p["type"] == "base64" and p["media_type"] == "image/jpeg" for p in pics) and (not pics or content[0]["type"] == "image"), "claude: picture")
        text = self.think(b["system"], [c["text"] for c in content if c["type"] == "text"], [p["data"] for p in pics], [], fmt["schema"], "pixels")
        return 200, {"id": "msg_1", "type": "message", "role": "assistant", "model": b["model"], "stop_reason": self.stop_reason, "stop_sequence": None, "content": [{"type": "text", "text": text}] if self.stop_reason != "refusal" else [], "usage": {"input_tokens": 1000, "output_tokens": 100}}

    def openai(self, path, h, b):
        self.need(path == "v1/responses" and b["store"] is False, "openai: path or store")
        fmt, content = b["text"]["format"], b["input"][0]["content"]
        self.need(fmt["type"] == "json_schema" and fmt["strict"] is True and bool(fmt["name"]), "openai: format")
        self.strict(fmt["schema"])
        pics = [c["image_url"] for c in content if c["type"] == "input_image"]
        heard = [c["audio_url"] for c in content if c["type"] == "input_audio"]
        self.need(all(p.startswith("data:image/jpeg;base64,") for p in pics) and all(p.startswith("data:audio/wav;base64,") for p in heard), "openai: media")
        text = self.think(b["instructions"], [c["text"] for c in content if c["type"] == "input_text"], [p.split(",", 1)[1] for p in pics], [p.split(",", 1)[1] for p in heard], fmt["schema"], "pixels")
        return 200, {"status": "incomplete" if self.stop_reason == "max_tokens" else "completed", "output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": [{"type": "output_text", "text": text}]}], "usage": {"input_tokens": 1000, "output_tokens": 100}}

    def gemini(self, path, h, b):
        self.need(path == "v1beta/interactions" and h.get("api-revision") == "2026-05-20" and b["store"] is False, "gemini: path, revision or store")
        fmt = b["response_format"]
        self.need(fmt["type"] == "text" and fmt["mime_type"] == "application/json", "gemini: format")
        texts = [c["text"] for c in b["input"] if c["type"] == "text"]
        self.need(all(c["mime_type"] in ("image/jpeg", "audio/wav") for c in b["input"] if c["type"] != "text"), "gemini: media")
        text = self.think(texts[0], texts[1:], [c["data"] for c in b["input"] if c["type"] == "image"], [c["data"] for c in b["input"] if c["type"] == "audio"], fmt["schema"], "gemini")
        return 200, {"id": "v1_x", "status": "incomplete" if self.stop_reason == "max_tokens" else "completed", "steps": [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": text}]}], "usage": {"total_input_tokens": 1000, "total_output_tokens": 60, "total_thought_tokens": 40, "total_tokens": 1100}}

    def local(self, path, h, b):
        self.need(path == "api/chat" and b["stream"] is False and b.get("think") is False, "local: path, stream or think")
        user = b["messages"][1]
        self.need(not any(p.startswith("data:") for p in user["images"]), "local: picture")
        text = self.think(b["messages"][0]["content"], [user["content"]], user["images"], [], b["format"], "thousand")
        return 200, {"message": {"role": "assistant", "content": text}, "done": True, "done_reason": "length" if self.stop_reason == "max_tokens" else "stop", "prompt_eval_count": 1000, "eval_count": 100}

    # ---- the pretend model
    def think(self, system: str, texts: list[str], pics: list[str], heard: list[str], schema: dict, frame: str) -> str:
        if self.raw is not None:
            return self.raw
        props = schema["properties"]
        if pics:
            im = Image.open(io.BytesIO(base64.b64decode(pics[0])))
            self.need(not im.getexif(), "the camera's notes were sent")
            if frame == "pixels":
                self.need(f"{im.width} pixels wide and {im.height} pixels high" in system, "the size in the question is wrong")
            me = self._small(im)
            known = min(self.pictures, key=lambda p: float(np.abs(p[0] - me).mean()), default=None)
            size = im.size if frame == "pixels" else (1000, 1000)
            real = [(o["label"], [o["x"] * size[0] / known[1][0], o["y"] * size[1] / known[1][1], (o["x"] + o["w"]) * size[0] / known[1][0], (o["y"] + o["h"]) * size[1] / known[1][1]]) for o in known[2]] if known else []
            put = (lambda b: {"box_2d": [round(b[1]), round(b[0]), round(b[3]), round(b[2])]}) if frame == "gemini" else (lambda b: {"box": dict(zip(("x1", "y1", "x2", "y2"), map(round, b)))})
            if "objects" in props:
                return json.dumps({"objects": [{"label": n, **put(b)} for n, b in real]})
            rows = [(int(m[1]), m[2], [float(v) for v in re.findall(r"-?\d+", m[3].replace("x1", "").replace("x2", "").replace("y1", "").replace("y2", ""))]) for m in re.finditer(r"^(\d+)\. (.+?), (?:box|outline inside this box): (.+)$", texts[0], re.M)]
            if frame == "gemini":
                rows = [(n, t, [b[1], b[0], b[3], b[2]]) for n, t, b in rows]
            return json.dumps({"problems": self._check(rows, real, put, _iou)})
        if heard:
            with wave.open(io.BytesIO(base64.b64decode(heard[0]))) as w:
                self.need((w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000), "the sound has the wrong form")
                secs = w.getnframes() / w.getframerate()
            parts = self.sounds.get(round(secs, 1), [])
            if "label" in props:
                want = parts[0]["label"] if parts else props["label"]["enum"][0]
                return json.dumps({"label": want} if "right" not in props else {"right": f": {want}" in texts[0], "label": want, "reason": f"It sounds like {want}."})
            put = lambda b: {"start": b[0], "end": b[1], "text": next((p.get("text", "") for p in parts if [p["a"], p["b"]] == b), "")}  # noqa: E731
            real = [(p["label"], [p["a"], p["b"]]) for p in parts]
            if "parts" in props:
                return json.dumps({"parts": [{"label": n, **put(b)} for n, b in real]})
            rows = [(int(m[1]), m[4], [float(m[2]), float(m[3])]) for m in re.finditer(r"^(\d+)\. \[([\d.]+) to ([\d.]+)\] ([^:\n]+)", texts[0], re.M)]
            return json.dumps({"problems": self._check(rows, real, put, _over)})
        out = []
        for m in re.finditer(r"^(\d+)\. \[.+?\] (.+?): (.+)$", texts[0], re.M):
            if "teh" in m[3]:
                out.append({"number": int(m[1]), "problem": "text", "label": m[2], "text": m[3].replace("teh", "the"), "reason": "“teh” should be “the”."})
        return json.dumps({"problems": out})

    @staticmethod
    def _check(rows, real, put, same) -> list[dict]:
        out, used = [], set()
        for n, name, b in rows:
            best = max(((same(b, r[1]), k) for k, r in enumerate(real) if k not in used), default=(0, -1))
            base = {"number": n, "label": name, **put(b), "reason": ""}
            if best[0] < 0.1:
                out.append(base | {"problem": "extra", "reason": "There is nothing like that here."})
                continue
            used.add(best[1])
            name2, b2 = real[best[1]]
            if name2 != name:
                out.append(base | {"problem": "rename", "label": name2, "reason": f"This is {name2}, not {name}."})
            elif best[0] < 0.95:
                out.append(base | {"problem": "move", **put(b2), "reason": "There is a wide gap around it. The suggested box follows its edges."})
        for k, (name, b) in enumerate(real):
            if k not in used:
                out.append({"number": 0, "problem": "missing", "label": name, **put(b), "reason": f"There is one more {name} that has no label."})
        return out


def _iou(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])  # noqa: E731
    return i / (area(a) + area(b) - i or 1)


def _over(a, b):
    return max(0, min(a[1], b[1]) - max(a[0], b[0])) / (max(a[1], b[1]) - min(a[0], b[0]) or 1)


if __name__ == "__main__":
    f = Fake(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(f.url, flush=True)
    threading.Event().wait()
