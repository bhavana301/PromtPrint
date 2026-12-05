"""Exact + semantic response cache with safety guards.

Guards (a wrong cached answer is worse than no savings):
  * only short, context-free, single-turn prompts are cacheable
  * no time-sensitive or personal prompts, no PII
  * semantic hits must pass cosine threshold AND share the same key entities/numbers
    (stops "capital of France" from answering "capital of Germany")
  * cache is namespaced per org/user, so private answers never cross tenants
"""
import hashlib
import re

import numpy as np

import db
from config import CACHE_MAX_PROMPT_CHARS, SEMANTIC_THRESHOLD

TIME_SENSITIVE = r"\b(today|tonight|tomorrow|yesterday|now|current(ly)?|latest|recent|news|weather|price|stock|this (week|month|year)|20\d\d)\b"
PERSONAL = r"\b(my|mine|i|i.m|i am|our|we|us)\b"
PII = r"[\w.+-]+@[\w-]+\.\w+|\+?\d[\d\s().-]{7,}\d"


def normalize(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"\s+", " ", t)


def key(text: str) -> str:
    return hashlib.sha256(normalize(text).encode()).hexdigest()


def cacheable(prompt: str, messages: list[dict]) -> tuple[bool, str]:
    user_turns = [m for m in messages if m.get("role") == "user"]
    p = prompt.lower()
    if len(user_turns) > 1:
        return False, "multi-turn conversation (context-dependent)"
    if len(prompt) > CACHE_MAX_PROMPT_CHARS:
        return False, "long prompt (likely context-specific)"
    if re.search(TIME_SENSITIVE, p):
        return False, "time-sensitive question"
    if re.search(PERSONAL, p):
        return False, "personal context"
    if re.search(PII, prompt):
        return False, "contains personal data"
    return True, "safe, context-independent"


def _entities(text: str) -> set[str]:
    ents = set()
    for sent in re.split(r"[.!?]\s+", text.strip()):
        words = sent.split()
        for w in words[1:]:  # skip sentence-initial capital
            w = re.sub(r"'s$|[^\w]", "", w)
            if w[:1].isupper():
                ents.add(w.lower())
    ents |= set(re.findall(r"\d+(?:\.\d+)?", text))
    return ents


def _strip(text: str) -> str:
    return re.sub(r"'s\b", "", text.lower())


def entities_compatible(a: str, b: str) -> bool:
    """Every entity/number mentioned in either prompt must appear in both."""
    la, lb = _strip(a), _strip(b)
    for e in _entities(a) | _entities(b):
        if not (re.search(rf"\b{re.escape(e)}\b", la) and re.search(rf"\b{re.escape(e)}\b", lb)):
            return False
    return True


def lookup_exact(namespace: str, prompt: str):
    return db.cache_exact(namespace, key(prompt))


def lookup_semantic(namespace: str, prompt: str, vec: np.ndarray):
    """Return (best_row, similarity, rejected_reason)."""
    rows = [r for r in db.cache_vectors(namespace) if r['vector'].shape == vec.shape]
    if not rows:
        return None, 0.0, None
    mat = np.stack([r["vector"] for r in rows])
    sims = mat @ vec
    order = np.argsort(-sims)
    for i in order[:3]:
        sim = float(sims[i])
        if sim < SEMANTIC_THRESHOLD:
            break
        if entities_compatible(prompt, rows[i]["prompt"]):
            return rows[i], sim, None
        return None, sim, f"similar to “{rows[i]['prompt']}” ({sim:.2f}) but different entities → not reused"
    return None, float(sims[order[0]]), None


def store(namespace, prompt, answer, tier, ptok, ctok, vec):
    db.cache_put(namespace, key(prompt), prompt, answer, tier, ptok, ctok, vec)
