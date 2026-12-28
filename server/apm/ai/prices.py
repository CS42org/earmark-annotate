"""US dollars for a million tokens going in and coming out, from each service's own price page."""
from datetime import date

CHECKED = "27 December 2026"
CLAUDE = {
    "claude-opus-5-6": (4, 20), "claude-sonnet-5-6": (2, 10), "claude-haiku-5-5": (0.1, 0.5), "claude-fable-5-2": (8, 40), "claude-mythos-5-2": (8, 40),
    "claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-fable-5-1": (10, 50), "claude-mythos-5-1": (10, 50), "claude-fable-5": (10, 50), "claude-mythos-5": (10, 50),
    "claude-opus-5": (5, 25), "claude-opus-4-8": (5, 25), "claude-opus-4-7": (5, 25), "claude-opus-4-6": (5, 25), "claude-opus-4-5": (5, 25),
    "claude-sonnet-5": (2, 10), "claude-sonnet-4-6": (3, 15), "claude-sonnet-4-5": (3, 15), "claude-haiku-4-5": (1, 5),
}
OPENAI = {
    "gpt-6.3-astra": (8, 40), "gpt-6.2-astra": (8, 40), "gpt-6-astra": (10, 50), "gpt-6.2-sol": (2, 10), "gpt-6.1-sol": (2, 10), "gpt-6-sol": (2, 10), "gpt-6.1-terra": (1, 5), "gpt-6-luna": (0.1, 0.5),
    "gpt-5.6-sol": (5, 30), "gpt-5.6-terra": (2, 12), "gpt-5.6-luna": (0.2, 1.2), "gpt-5.5": (5, 30), "gpt-5.4": (2.5, 15), "gpt-5.4-mini": (0.75, 4.5), "gpt-5.4-nano": (0.2, 1.25),
    "gpt-5.2": (1.75, 14), "gpt-5.1": (1.25, 10), "gpt-4.1": (2, 8), "gpt-4.1-mini": (0.4, 1.6), "gpt-4o": (2.5, 10), "gpt-4o-mini": (0.15, 0.6),
}
GEMINI = {
    "gemini-4-carbon": (4, 20), "gemini-4-neon": (3, 15), "gemini-4-hydrogen": (1.5, 7.5), "gemini-helium": (1.5, 7.5), "gemini-3.5-flash-lite": (0.3, 2.5), "gemini-3.1-pro-preview": (2, 12),
    "gemini-3.1-flash-lite": (0.25, 1.5), "gemini-3-flash-preview": (0.5, 3), "gemini-2.5-flash-lite": (0.1, 0.4),
}
HALF = ("gemini-3.8-flash", "gemini-3.6-flash")  # half price until the end of 2026


def of(provider: str, model: str) -> tuple[float, float] | None:
    """None when the app does not know."""
    if provider == "local":
        return 0, 0
    if model in HALF:
        return (0.75, 3.75) if date.today() < date(2027, 1, 1) else (1.5, 7.5)
    table = {"claude": CLAUDE, "openai": OPENAI, "gemini": GEMINI}[provider]
    if model in table:
        return table[model]
    known = [m for m in table if model.startswith(m + "-20")]  # the same model with a date after its name
    return table[max(known, key=len)] if known else None


def cost(provider: str, model: str, tokens_in: float, tokens_out: float) -> float | None:
    p = of(provider, model)
    return None if p is None else (tokens_in * p[0] + tokens_out * p[1]) / 1e6
