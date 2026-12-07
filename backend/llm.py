"""Thin OpenAI wrapper with token accounting, plus a deterministic mock for keyless demos."""
import hashlib
import os
import math
import re
import time

import numpy as np

from config import API_KEY, EMBED_MODEL, MOCK, MODELS, REASONING_EFFORT

client = None
if not MOCK:
    from openai import OpenAI, BadRequestError
    client = OpenAI(api_key=API_KEY, timeout=20.0, max_retries=0)

_effort_supported: dict[str, bool] = {}


def _retry(fn, tries: int = int(os.getenv("RETRY_TRIES", "3"))):
    """Retry on rate limits / transient errors (free tiers return 429 often)."""
    delay = 2.0
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # openai.RateLimitError, APIConnectionError, 5xx
            name = type(e).__name__
            transient = name in ("RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError")
            if not transient or i == tries - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 60)


def chat(tier: str, messages: list[dict], effort: str | None = "default") -> dict:
    """Run one generation. Returns text + usage. `tier` is nano|mini|full."""
    model = MODELS[tier]
    t0 = time.time()
    if MOCK:
        return _mock_chat(tier, messages, t0)

    kwargs = {"model": model, "messages": messages}
    eff = REASONING_EFFORT.get(tier) if effort == "default" else effort
    if eff and _effort_supported.get(model, True):
        kwargs["reasoning_effort"] = eff
    try:
        r = _retry(lambda: client.chat.completions.create(**kwargs))
    except BadRequestError:
        if "reasoning_effort" not in kwargs:
            raise
        _effort_supported[model] = False  # older/newer model without this knob
        kwargs.pop("reasoning_effort")
        r = _retry(lambda: client.chat.completions.create(**kwargs))

    choice = r.choices[0]
    u = r.usage or type('U', (), {'prompt_tokens': 0, 'completion_tokens': 0})()
    return {
        "text": choice.message.content or "",
        "model": model,
        "tier": tier,
        "prompt_tokens": u.prompt_tokens,
        "completion_tokens": u.completion_tokens,
        "finish_reason": choice.finish_reason,
        "latency_ms": int((time.time() - t0) * 1000),
    }


def embed(text: str) -> tuple[np.ndarray, int]:
    """Return (unit vector, tokens used)."""
    if MOCK:
        return _mock_embed(text), max(1, len(text) // 4)
    r = _retry(lambda: client.embeddings.create(model=EMBED_MODEL, input=text))
    v = np.array(r.data[0].embedding, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9), (r.usage.prompt_tokens if r.usage else max(1, len(text) // 4))


# ----------------------------------------------------------------------------- mock mode
_STOP = set("a an the is are was what which who whom tell me please of in on for to and or my your our its it this that "
            "do does can could would should be city".split())
_CANNED = [
    (r"distributed rate limiter for an api gateway",
     "Use a **token bucket per API key**. Give each region a share of the global refill rate and "
     "serve requests from local buckets. Reject requests with HTTP 429 when a bucket runs dry.\n\n"
     "**Trade-off:** regional quotas keep latency low but can leave capacity idle. Periodically "
     "rebalance quotas using demand. For a strict global limit, issue short leases from a consistent "
     "coordinator and stop accepting traffic when a lease expires."),
    (r"former colleague for a referral",
     "Hi Alex,\n\nI’m applying for a data science role on your team. Would you feel comfortable "
     "referring me? I’d be happy to send my résumé and the job listing.\n\nThanks for considering it!"),
    (r"capital of germany", "Berlin."),
    (r"three mislabeled fruit boxes", "Draw from the box marked mixed. It must hold just one fruit. "
     "If you draw an apple, that box is apples. The box marked oranges must be mixed, "
     "leaving oranges for the box marked apples. Reverse the fruits if you draw an orange."),
    (r"capital of france|france'?s capital", "Paris."),
    (r"capital of japan|japan'?s capital", "Tokyo."),
    (r"accomodation|accommodation", "The correct spelling is **accommodation**."),
    (r"pride and prejudice", "Jane Austen wrote *Pride and Prejudice* (1813)."),
    (r"largest planet|biggest planet", "Jupiter is the largest planet in our solar system."),
    (r"17\s*\*\s*23|17 times 23", "17 × 23 = 391."),
    (r"symbol for gold", "Au."),
]


def _mock_chat(tier, messages, t0):
    prompt = messages[-1]["content"] if messages else ""
    low = prompt.lower()
    text = None
    for pat, ans in _CANNED:
        if re.search(pat, low):
            text = ans
            break
    if text is None:
        if re.search(r"\b(json)\b", low):
            text = '{"name": "Maria Lopez", "email": "maria@acme.com", "company": "Acme Corp"}'
        elif re.search(r"\b(python|function|code|class)\b", low):
            # mock nano "forgets" the code block -> demonstrates quality-aware escalation
            if tier == "nano":
                text = "You can loop over the string and compare characters."
            elif "is_palindrome" in low:
                text = ("```python\ndef is_palindrome(s):\n    clean = ''.join(c for c in s.casefold() if c.isalnum())"
                        "\n    return clean == clean[::-1]\n```")
            else:
                text = "```python\ndef solution(x):\n    return x\n```\nThis handles the edge cases."
        else:
            n = {"nano": 40, "mini": 120, "full": 260}[tier]
            text = (f"[mock {MODELS[tier]}] " + " ".join(["Here is a considered answer."] * (n // 5)))
    time.sleep({"nano": 0.15, "mini": 0.35, "full": 0.8}[tier])
    ptoks = max(5, int(len(prompt.split()) * 1.3))
    reasoning = {"nano": 0, "mini": 60, "full": 300}[tier]
    return {
        "text": text, "model": MODELS[tier], "tier": tier,
        "prompt_tokens": ptoks, "completion_tokens": int(len(text.split()) * 1.3) + reasoning,
        "finish_reason": "stop", "latency_ms": int((time.time() - t0) * 1000),
    }


def _mock_embed(text: str) -> np.ndarray:
    v = np.zeros(256, dtype=np.float32)
    for w in re.findall(r"[a-z0-9]+", text.lower().replace("'s", "")):
        if w in _STOP:
            continue
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % 256] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v
