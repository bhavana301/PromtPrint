"""Zero-LLM execution: the greenest inference is the one you never run.

Some prompts don't need a language model at all. Arithmetic, percentages, unit conversions
and simple text transforms are answered here by deterministic code: exact, instant, $0,
and verified. Anything we are not certain about falls through to the normal pipeline.
"""
import ast
import math
import operator
import re

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def _safe_eval(expr: str) -> float:
    """Evaluate + - * / ** % ( ) on numbers only. Anything else raises."""
    def bounded(value):
        if not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e100:
            raise ValueError("numeric result outside supported range")
        return value

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return bounded(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            left, right = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return bounded(_OPS[type(n.op)](left, right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("unsupported expression")
    return ev(ast.parse(expr, mode="eval"))


def _fmt(x: float) -> str:
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    if isinstance(x, int):
        return f"{x:,}"
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


NUM = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"

# (from-unit aliases, to-unit aliases, function, pretty from, pretty to)
_UNITS = [
    (r"km|kilomet(?:er|re)s?", r"mi|miles?", lambda v: v * 0.621371, "km", "miles"),
    (r"mi|miles?", r"km|kilomet(?:er|re)s?", lambda v: v / 0.621371, "miles", "km"),
    (r"kg|kilograms?|kilos?", r"lbs?|pounds?", lambda v: v * 2.20462, "kg", "lb"),
    (r"lbs?|pounds?", r"kg|kilograms?|kilos?", lambda v: v / 2.20462, "lb", "kg"),
    (r"°?\s?c|celsius|degrees? c(?:elsius)?", r"°?\s?f|fahrenheit", lambda v: v * 9 / 5 + 32, "°C", "°F"),
    (r"°?\s?f|fahrenheit|degrees? f(?:ahrenheit)?", r"°?\s?c|celsius", lambda v: (v - 32) * 5 / 9, "°F", "°C"),
    (r"m|met(?:er|re)s?", r"ft|feet|foot", lambda v: v * 3.28084, "m", "ft"),
    (r"ft|feet|foot", r"m|met(?:er|re)s?", lambda v: v / 3.28084, "ft", "m"),
    (r"cm|centimet(?:er|re)s?", r"in|inch(?:es)?", lambda v: v / 2.54, "cm", "in"),
    (r"in|inch(?:es)?", r"cm|centimet(?:er|re)s?", lambda v: v * 2.54, "in", "cm"),
    (r"l|lit(?:er|re)s?", r"gal|gallons?", lambda v: v * 0.264172, "L", "US gal"),
    (r"gal|gallons?", r"l|lit(?:er|re)s?", lambda v: v / 0.264172, "US gal", "L"),
]


def _percent(p):
    m = re.fullmatch(rf"(?:what\s+is\s+|what's\s+|calculate\s+|compute\s+)?({NUM})\s*%\s*of\s*\$?({NUM})\??", p)
    if m:
        a, b = _num(m.group(1)), _num(m.group(2))
        val = a / 100 * b
        return _fmt(val), f"{_fmt(a)}% of {_fmt(b)}", f"{_fmt(a)} / 100 × {_fmt(b)} = {_fmt(val)}"
    return None


def _arith(p):
    m = re.match(r"^\s*(?:what\s+is|what's|calculate|compute|evaluate|solve)?\s*:?\s*([\d\s\.\,\+\-\*/x×÷\^\(\)%]+?)\s*(?:=\s*\?)?\s*\??\s*$", p)
    if not m:
        return None
    raw = m.group(1).strip()
    if not re.search(r"\d\s*[\+\-\*/x×÷\^%]\s*\(?\s*\d", raw):
        return None  # a bare number is not a calculation
    expr = (raw.replace(",", "").replace("×", "*").replace("x", "*").replace("÷", "/").replace("^", "**"))
    try:
        val = _safe_eval(expr)
    except Exception:
        return None
    return _fmt(val), raw, f"{raw} = {_fmt(val)}"


def _sqrt(p):
    m = re.fullmatch(rf"(?:what is (?:the )?)?(?:square\s+root\s+of|sqrt\s*\(?)\s*({NUM})\)?\??", p)
    if m:
        v = _num(m.group(1))
        if v < 0:
            return None
        r = math.sqrt(v)
        return _fmt(round(r, 6)), f"√{_fmt(v)}", f"√{_fmt(v)} = {_fmt(round(r, 6))}"
    return None


def _convert(p):
    for frm, to, fn, pf, pt in _UNITS:
        m = re.fullmatch(rf"(?:convert\s+)?({NUM})\s*(?:{frm})\s+(?:to|in|into)\s+(?:{to})\??", p)
        if m:
            v = _num(m.group(1))
            out = fn(v)
            return f"{_fmt(round(out, 2))} {pt}", f"{_fmt(v)} {pf} → {pt}", f"{_fmt(v)} {pf} = {_fmt(round(out, 4))} {pt}"
    return None


def _text(prompt):
    m = re.match(r"^\s*(?:convert|change|make|turn)?\s*(?:this|the\s+following|the\s+text)?\s*(?:text\s+)?(?:to|in|into)?\s*(upper\s*case|lower\s*case|title\s*case)\s*:\s*(.+)$",
                 prompt, re.I | re.S)
    if m:
        mode, body = m.group(1).lower().replace(" ", ""), m.group(2).strip().strip("\"'")
        out = body.upper() if mode == "uppercase" else body.lower() if mode == "lowercase" else body.title()
        return out, f"{mode} transform", f"applied str.{mode.replace('case', '')}()"
    m = re.match(r"^\s*count\s+(?:the\s+)?words\s+(?:in|of)\s*:?\s*(.+)$", prompt, re.I | re.S)
    if m:
        body = m.group(1).strip().strip("\"'")
        n = len(body.split())
        return f"{n} words", "word count", f"len(text.split()) = {n}"
    m = re.match(r"^\s*reverse\s+(?:the\s+)?(?:string|text|word)\s*:?\s*(.+)$", prompt, re.I | re.S)
    if m:
        body = m.group(1).strip().strip("\"'")
        return body[::-1], "string reverse", "text[::-1]"
    m = re.match(rf"^\s*sort\s+(?:these\s+)?numbers\s*(ascending|descending)?\s*:?\s*((?:{NUM}[\s,;]*)+)$", prompt, re.I)
    if m:
        nums = [_num(x) for x in re.findall(NUM, m.group(2))]
        nums.sort(reverse=(m.group(1) or "").lower() == "descending")
        return ", ".join(_fmt(x) for x in nums), "numeric sort", f"sorted({len(nums)} numbers)"
    return None


def solve(prompt: str):
    """Return dict(answer, kind, detail, check) or None if an LLM is genuinely needed."""
    if not prompt or len(prompt) > 300:
        return None
    p = prompt.strip().lower()
    for kind, fn, arg in (("percentage", _percent, p), ("unit conversion", _convert, p),
                          ("square root", _sqrt, p), ("arithmetic", _arith, p), ("text transform", _text, prompt)):
        try:
            out = fn(arg)
        except Exception:
            out = None
        if out:
            answer, what, check = out
            return {"answer": answer, "kind": kind, "detail": what, "check": check}
    return None
