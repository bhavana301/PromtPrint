"""Cheap, deterministic answer checks. A failed check escalates to the next model tier."""
import json
import re

UNSURE = r"\b(i'?m not sure|i am not sure|i cannot|i can't help|i don't know|unable to (answer|determine)|as an ai)\b"


def _extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m.group(1) if m else text
    m2 = re.search(r"[\[{].*[\]}]", body, re.S)
    return json.loads(m2.group(0)) if m2 else json.loads(body)


def check(prompt: str, category: str, resp: dict) -> tuple[bool, list[str]]:
    text = (resp.get("text") or "").strip()
    issues = []
    if not text:
        issues.append("empty answer")
    if resp.get("finish_reason") == "length":
        issues.append("answer was cut off")
    if re.search(UNSURE, text.lower()) and len(text) < 400:
        issues.append("model sounded unsure")
    if category == "json":
        try:
            _extract_json(text)
        except Exception:
            issues.append("asked for JSON, got invalid JSON")
    if category == "code" and not re.search(r"```|\bdef |\bfunction\b|\bclass |=>|SELECT ", text):
        issues.append("asked for code, got no code")
    if category == "math" and not re.search(r"\d", text):
        issues.append("math question, no number in answer")
    return (not issues), issues
