"""Exact + semantic response cache with safety guards.

Guards (a wrong cached answer is worse than no savings):
  * only short, context-free, single-turn prompts are cacheable
  * no time-sensitive or personal prompts, no PII
  * semantic hits must pass similarity and the approved capital-question paraphrase rule
  * cache is grouped by demo organization label
"""
import hashlib
import re

import numpy as np

import db
from config import CACHE_MAX_PROMPT_CHARS, SEMANTIC_THRESHOLD

TIME_SENSITIVE = r"\b(today|tonight|tomorrow|yesterday|now|current(ly)?|latest|recent|news|weather|price|stock|this (week|month|year)|20\d\d)\b"
PERSONAL = r"\b(my|mine|i|i.m|i am|our|we|us)\b"
PII = r"[\w.+-]+@[\w-]+\.\w+|\+?\d[\d\s().-]{7,}\d"


def key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def single_user_prompt(messages: list[dict]) -> bool:
    return len(messages) == 1 and messages[0].get("role") == "user"


def cacheable(prompt: str, messages: list[dict]) -> tuple[bool, str]:
    p = prompt.lower()
    if not single_user_prompt(messages):
        return False, "additional message context"
    if len(prompt) > CACHE_MAX_PROMPT_CHARS:
        return False, "long prompt (likely context-specific)"
    if re.search(TIME_SENSITIVE, p):
        return False, "time-sensitive question"
    if re.search(PERSONAL, p):
        return False, "personal context"
    if re.search(PII, prompt):
        return False, "contains personal data"
    return True, "eligible for local demo reuse"


def paraphrase_subject(text: str) -> str:
    # Only recognize polite wrappers for capital questions. Preserve all content
    # inside the subject, including punctuation, numbers and case.
    match = re.fullmatch(
        r"(?:What is the capital of |what is the capital of |Tell me the capital of |tell me the capital of )([^?\n]+)\??",
        text,
    )
    return match[1] if match else ""


def entities_compatible(a: str, b: str) -> bool:
    subject = paraphrase_subject(a)
    return bool(subject) and subject == paraphrase_subject(b)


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
    rejected = False
    for i in order[:3]:
        sim = float(sims[i])
        if sim < SEMANTIC_THRESHOLD:
            break
        if entities_compatible(prompt, rows[i]["prompt"]):
            return rows[i], sim, None
        rejected = True
    reason = "Similar candidates fell outside the approved paraphrase rules" if rejected else None
    return None, float(sims[order[0]]), reason


def store(namespace, prompt, answer, tier, ptok, ctok, vec):
    db.cache_put(namespace, key(prompt), prompt, answer, tier, ptok, ctok, vec)
