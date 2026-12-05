"""Explainable prompt router: cheap local rules first, optional tiny classifier only for ambiguous prompts.

Design rule: never call a big model to decide whether to call a big model.
"""
import re

from config import MOCK, USE_LLM_CLASSIFIER

TRIVIAL = [
    (r"\b(spell(ing)?|typo|misspel+ed|grammar|punctuation)\b", "spelling / grammar fix"),
    (r"\bcapital (city )?of\b|'s capital\b", "factual lookup"),
    (r"\b(synonym|antonym|plural of|define|definition of|meaning of)\b", "word-level lookup"),
    (r"\bwhat is \d+(\.\d+)?\s*[\+\-\*x×/]\s*\d+", "simple arithmetic"),
    (r"\b(convert|how many \w+ (are )?in an?)\b", "unit conversion"),
    (r"\b(who wrote|who is the author|chemical symbol|boiling point|largest planet|biggest planet)\b", "factual lookup"),
]
MODERATE = [
    (r"\b(email|e-mail|cover letter|thank[- ]you note|tweet|post|message)\b", "short writing task"),
    (r"\b(summari[sz]e|summary|tl;?dr|rewrite|paraphrase|rephrase|shorten)\b", "rewrite / summarize"),
    (r"\b(extract|json|parse|table|csv|classify)\b", "structured extraction"),
    (r"\b(explain|describe|outline|list)\b", "explanation"),
    (r"\b(python|javascript|function|sql|regex|script|code)\b", "coding task"),
    (r"\b(solve|percent|%|average speed|equation)\b", "multi-step arithmetic"),
]
COMPLEX = [
    (r"\b(design|architect(ure)?|system design)\b", "system design"),
    (r"\b(distributed|fault[- ]toleran\w*|consensus|replication|sharding|concurren\w*|race condition)\b", "distributed systems reasoning"),
    (r"\b(prove|proof|derive|theorem)\b", "formal reasoning"),
    (r"\b(trade-?offs?|pros and cons|compare and contrast)\b", "trade-off analysis"),
    (r"\b(optimi[sz]e|refactor|debug|root cause)\b", "debug / optimize"),
    (r"\b(strategy|roadmap|migration plan|migrate)\b", "multi-step planning"),
    (r"\b(step[- ]by[- ]step|zero[- ]downtime|monolith|microservices?)\b", "multi-stage engineering plan"),
    (r"\b(how many ways|probability|combinatoric\w*|expected value)\b", "combinatorics / probability"),
    (r"\b(lru|dynamic programming|graph algorithm|time complexity)\b", "algorithmic reasoning"),
]
HIGH_STAKES = r"\b(diagnos\w*|dosage|symptom\w*|medication|legal advice|lawsuit|contract clause|tax return|invest(ment)?)\b"


def detect_category(prompt: str) -> str:
    p = prompt.lower()
    if re.search(r"\bjson\b", p):
        return "json"
    if re.search(r"\b(python|javascript|function|class|sql|code|script)\b|```", p):
        return "code"
    if re.search(r"\d", p) and re.search(r"\b(solve|calculate|what is|how many|average|percent|sum)\b", p):
        return "math"
    return "general"


def route(prompt: str, messages: list[dict] | None = None, *, local_only: bool = False) -> dict:
    p = prompt.lower()
    score, reasons, fired = 0, [], 0
    approx_tokens = len(prompt) // 4

    for pat, why in TRIVIAL:
        if re.search(pat, p):
            score -= 2; fired += 1; reasons.append(f"− {why}")
            break
    seen = set()
    for pat, why in MODERATE:
        if re.search(pat, p) and why not in seen:
            score += 1; fired += 1; seen.add(why); reasons.append(f"+ {why}")
    for pat, why in COMPLEX:
        if re.search(pat, p) and why not in seen:
            score += 2; fired += 1; seen.add(why); reasons.append(f"++ {why}")

    if approx_tokens > 1500:
        score += 3; reasons.append(f"++ long context (~{approx_tokens} tokens)")
    elif approx_tokens > 350:
        score += 1; reasons.append(f"+ medium-length input (~{approx_tokens} tokens)")
    if "```" in prompt:
        score += 1; reasons.append("+ contains code")
    if prompt.count("?") >= 3:
        score += 1; reasons.append("+ several questions at once")
    if messages and len(messages) > 6:
        score += 1; reasons.append("+ long conversation history")

    tier = "nano" if score <= 0 else "mini" if score <= 2 else "full"
    classifier_used, classifier_usage = False, None

    if fired == 0 and approx_tokens <= 350:
        if not local_only and USE_LLM_CLASSIFIER and not MOCK:
            tier, classifier_usage = _classify(prompt)
            classifier_used = True
            reasons.append(f"? ambiguous → nano classifier said '{tier}'")
        else:
            tier = "mini"
            reasons.append("? no strong signal → safe default (mini)")

    if re.search(HIGH_STAKES, p) and tier == "nano":
        tier = "mini"
        reasons.append("! high-stakes domain → never nano")

    return {
        "tier": tier,
        "score": score,
        "reasons": reasons,
        "category": detect_category(prompt),
        "approx_tokens": approx_tokens,
        "classifier_used": classifier_used,
        "classifier_usage": classifier_usage,
    }


def _classify(prompt: str) -> tuple[str, dict]:
    """Tiny nano call for ambiguous prompts only. Its cost is reported as routing overhead."""
    from llm import chat
    r = chat("nano", [
        {"role": "system", "content": "Classify how much model capability the user request needs. "
                                      "Reply with exactly one word: simple, moderate, or complex."},
        {"role": "user", "content": prompt[:1500]},
    ], effort="minimal")
    w = r["text"].strip().lower()
    tier = "nano" if "simple" in w else "full" if "complex" in w else "mini"
    return tier, {"prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"]}
