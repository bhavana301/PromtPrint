"""Optional shadow scoring. Never changes the actual route or calls a provider."""
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from calibrated_policy import VERSION, features, recommend
from config import MOCK, MODELS, PRICING, REASONING_EFFORT, TIERS
from router import HIGH_STAKES


@lru_cache(maxsize=4)
def _load(path, mtime, size):
    raw = Path(path).read_bytes()
    if len(raw)>1_000_000:
        raise ValueError("Policy artifact too large")
    p = json.loads(raw)
    if p["version"] != VERSION:
        raise ValueError("Incompatible artifact")
    return p, hashlib.sha256(raw).hexdigest()[:12]


def fingerprint():
    return {"mock": MOCK, "models": MODELS, "effort": REASONING_EFFORT,
            "prices": {t: list(PRICING[MODELS[t]]) for t in TIERS},
            "provider_endpoint": os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")}


def shadow(prompt, messages, route, cap):
    path = os.getenv("PROMPTPRINT_SHADOW_POLICY", "")
    if not path:
        return None
    if len(messages)!=1 or messages[0]["role"]!="user" or re.search(HIGH_STAKES,prompt.lower()) or route["classifier_used"] or cap!="full":
        return {"status":"ineligible"}
    try:
        stat=Path(path).stat()
        if stat.st_size>1_000_000:
            raise ValueError("Policy artifact too large")
        p, digest = _load(path,stat.st_mtime_ns,stat.st_size)
        if p["source"]=="synthetic":
            if not MOCK:
                return {"status":"incompatible"}
        elif p["fingerprint"]!=fingerprint() or p["source"]!=("provider_mock" if MOCK else "provider_live"):
            return {"status":"incompatible"}
        objective = p.get("routing_objective", {})
        result = recommend(p,features(prompt,route),cap,
                           latency_weight=objective.get("latency_weight", 0.),
                           energy_weight=objective.get("energy_weight", 0.),
                           max_p95_ms=objective.get("max_p95_ms"))
        return {"status":"recommendation" if result else "abstain","policy_id":digest,
                "source":p["source"],"actual_start":route["tier"],"recommendation":result}
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return {"status":"unavailable"}
