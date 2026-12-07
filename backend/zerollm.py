"""Zero-LLM execution: the greenest inference is the one you never run.

Some prompts don't need a language model at all. Arithmetic, percentages, unit conversions
and simple text transforms are answered here by deterministic code without provider calls.
Unsupported requests fall through to the normal pipeline.
"""
import ast
import operator
import re
from decimal import Decimal, Underflow, localcontext

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def _safe_eval(expr: str) -> Decimal:
    """Evaluate + - * / ** % ( ) on numbers only. Anything else raises."""
    def bounded(value):
        if not value.is_finite() or abs(value) > Decimal("1e100"):
            raise ValueError("numeric result outside supported range")
        return value

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return bounded(_num(ast.get_source_segment(expr, n)))
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            left, right = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow):
                if abs(right) > 100:
                    raise ValueError("exponent too large")
                if not left and not right:
                    return Decimal(1)
            if isinstance(n.op, (ast.FloorDiv, ast.Mod)):
                # Decimal truncates toward zero. Keep the original Python floor semantics.
                quotient, remainder = divmod(left, right)
                if remainder and left.is_signed() != right.is_signed():
                    quotient -= 1
                    remainder += right
                return bounded(quotient if isinstance(n.op, ast.FloorDiv) else remainder)
            return bounded(_OPS[type(n.op)](left, right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("unsupported expression")
    tree = ast.parse(expr, mode="eval")
    if not any(isinstance(node, ast.BinOp) for node in ast.walk(tree)):
        raise ValueError("a bare number is not a calculation")
    return ev(tree)


def _fmt(value: Decimal) -> str:
    if not value:
        return "0"
    if value == value.to_integral_value():
        return f"{int(value):,}"
    # Round once, for display. Use scientific notation for very small values.
    with localcontext() as context:
        context.prec = max(16, value.adjusted() + 17)
        rounded = value.normalize()
    return format(rounded, "e" if rounded.adjusted() < -6 else ",f")


def _num(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


NUM = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"

# (from-unit aliases, to-unit aliases, function, pretty from, pretty to)
_UNITS = [
    (r"km|kilomet(?:er|re)s?", r"mi|miles?", lambda v: v / Decimal("1.609344"), "km", "miles"),
    (r"mi|miles?", r"km|kilomet(?:er|re)s?", lambda v: v * Decimal("1.609344"), "miles", "km"),
    (r"kg|kilograms?|kilos?", r"lbs?|pounds?", lambda v: v / Decimal("0.45359237"), "kg", "lb"),
    (r"lbs?|pounds?", r"kg|kilograms?|kilos?", lambda v: v * Decimal("0.45359237"), "lb", "kg"),
    (r"°?\s?c|celsius|degrees? c(?:elsius)?", r"°?\s?f|fahrenheit", lambda v: v * 9 / 5 + 32, "°C", "°F"),
    (r"°?\s?f|fahrenheit|degrees? f(?:ahrenheit)?", r"°?\s?c|celsius", lambda v: (v - 32) * 5 / 9, "°F", "°C"),
    (r"m|met(?:er|re)s?", r"ft|feet|foot", lambda v: v / Decimal("0.3048"), "m", "ft"),
    (r"ft|feet|foot", r"m|met(?:er|re)s?", lambda v: v * Decimal("0.3048"), "ft", "m"),
    (r"cm|centimet(?:er|re)s?", r"in|inch(?:es)?", lambda v: v / Decimal("2.54"), "cm", "in"),
    (r"in|inch(?:es)?", r"cm|centimet(?:er|re)s?", lambda v: v * Decimal("2.54"), "in", "cm"),
    (r"l|lit(?:er|re)s?", r"gal|gallons?", lambda v: v / Decimal("3.785411784"), "L", "US gal"),
    (r"gal|gallons?", r"l|lit(?:er|re)s?", lambda v: v * Decimal("3.785411784"), "US gal", "L"),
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
    if any("," in token and not re.fullmatch(NUM, token)
           for token in re.findall(r"[\d.,]+", raw)):
        return None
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
        result = _fmt(v.sqrt())
        return result, f"√{_fmt(v)}", f"√{_fmt(v)} = {result}"
    return None


def _convert(p):
    for frm, to, fn, pf, pt in _UNITS:
        m = re.fullmatch(rf"(?:convert\s+)?({NUM})\s*(?:{frm})\s+(?:to|in|into)\s+(?:{to})\??", p)
        if m:
            v = _num(m.group(1))
            result = f"{_fmt(fn(v))} {pt}"
            return result, f"{_fmt(v)} {pf} → {pt}", f"{_fmt(v)} {pf} = {result}"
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
    m = re.match(rf"^\s*sort\s+(?:these\s+)?numbers\s*(ascending|descending)?\s*:?\s*({NUM}(?:[\s,;]+{NUM})*)$", prompt, re.I)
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
            with localcontext() as context:
                # Leave working precision above the maximum prompt length.
                context.prec = 320
                context.traps[Underflow] = True
                out = fn(arg)
        except Exception:
            out = None
        if out:
            answer, what, check = out
            return {"answer": answer, "kind": kind, "detail": what, "check": check}
    return None
